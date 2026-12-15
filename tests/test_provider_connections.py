"""Two providers share the connection tables without touching each other (0116).

Gmail is the first. The second is synthetic: it identifies accounts by name only, and
the database checks that still allow only Gmail are dropped in this test's own schema.
"""

import secrets
from types import SimpleNamespace

import pytest
import test_gmail_connections as gc
from alembic import command
from flowpilot_api.gmail_connections import GMAIL, GmailConnectionService, delete_for_subject
from flowpilot_api.google_client import FakeGoogleClient
from flowpilot_api.provider_connections import (
    Account,
    ConnectionChanged,
    ConnectionExpired,
    ConnectionService,
    Granted,
    ImportTooSoon,
    InvalidConnectTransaction,
    NotConnected,
    ProviderSettings,
    ProviderSpec,
    delete_connections,
    export_rows,
    purge_connection_records,
    revoke_deleted,
)
from flowpilot_api.provider_routes import callback_fields
from flowpilot_api.token_crypto import TokenUnreadable, token_aad
from flowpilot_api.work_service import Principal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

OTHER = ProviderSpec(
    name="synthetic",
    label="Synthetic",
    company="Synthetic Co",
    scope="read",
    authorize_url="https://provider.example/authorize",
    authorize_params=(("user_scope", "read"),),
    issuer=None,
    scope_needed="Synthetic needs the read scope.",
    disclosure_version=1,
    disclosure="Synthetic disclosure.",
)
MEMBER = Principal("test", "member")
SESSION = secrets.token_urlsafe(32)


class OtherClient:
    def __init__(self):
        self.issued, self.revoked = 0, []

    def revoke(self, token):
        self.revoked.append(token)
        return True


class OtherService(ConnectionService[OtherClient]):
    spec = OTHER

    def _http_client(self, settings):
        raise AssertionError("Tests pass a client")

    def _grant(self, client, code, verifier):
        client.issued += 1
        return Granted(f"other-token-{client.issued}", Account(name="Synthetic Team"))


@pytest.fixture
def two(setup):
    work, _, _, users = setup
    engine = work.engine
    with engine.begin() as c:
        for table, name in (
            ("provider_connections", "provider_connections_provider_check"),
            ("provider_connections", "provider_connections_scopes_check"),
            ("provider_connection_events", "provider_connection_events_provider_check"),
            ("gmail_connect_transactions", "gmail_connect_provider_check"),
        ):
            c.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT {name}"))
    google, other = FakeGoogleClient(), OtherClient()
    settings = ProviderSettings(True, "synthetic-client", "synthetic-secret", gc.SETTINGS.keys)
    return SimpleNamespace(
        engine=engine,
        user=users["member"],
        google=google,
        other_client=other,
        gmail=GmailConnectionService(engine, gc.SETTINGS, origin=gc.ORIGIN, client=google),
        other=OtherService(engine, settings, origin=gc.ORIGIN, client=other),
    )


def begin(service):
    pending = service.start(MEMBER, SESSION, service.spec.disclosure_version)
    state = gc.parse_qs(gc.urlsplit(pending.authorization_url).query)["state"][0]
    return state, pending.verifier


def connect(service):
    state, verifier = begin(service)
    service.consume(MEMBER, SESSION, state, verifier)
    return service.finish(MEMBER, "synthetic-code", verifier)


def claim(two, service):
    with two.engine.begin() as c:
        return service.claim_import(c, two.user)


def stored(two):
    with two.engine.connect() as c:
        return {
            row["provider"]: dict(row)
            for row in c.execute(text("SELECT * FROM provider_connections")).mappings()
        }


def test_a_callback_issuer_must_be_the_providers_own():
    state = "s" * 43
    query = f"state={state}&code=abc"
    assert callback_fields(query, None) == {"state": state, "code": "abc"}
    assert callback_fields(query + "&iss=https://a.example", "https://a.example")["code"] == "abc"
    for issuer in (None, "https://b.example"):
        with pytest.raises(InvalidConnectTransaction):
            callback_fields(query + "&iss=https://a.example", issuer)


@pytest.mark.postgres
def test_pending_starts_of_two_providers_are_independent(two):
    gmail_state, gmail_verifier = begin(two.gmail)
    other_state, other_verifier = begin(two.other)
    # One provider's callback cannot finish the other's start, and does not use it up.
    with pytest.raises(InvalidConnectTransaction):
        two.other.consume(MEMBER, SESSION, gmail_state, gmail_verifier)
    two.gmail.consume(MEMBER, SESSION, gmail_state, gmail_verifier)
    two.other.consume(MEMBER, SESSION, other_state, other_verifier)
    # A second start of the same provider still replaces the first.
    old_state, old_verifier = begin(two.other)
    begin(two.other)
    with pytest.raises(InvalidConnectTransaction):
        two.other.consume(MEMBER, SESSION, old_state, old_verifier)


@pytest.mark.postgres
def test_the_provider_alone_separates_otherwise_identical_starts(two):
    """Same client and redirect: only the provider column tells the starts apart."""
    two.other.settings = two.gmail.settings
    two.other.redirect = two.gmail.redirect
    state, verifier = begin(two.gmail)
    with pytest.raises(InvalidConnectTransaction):
        two.other.consume(MEMBER, SESSION, state, verifier)


@pytest.mark.postgres
def test_connections_disconnect_and_expire_separately(two):
    assert connect(two.gmail) == Account(email=two.google.email)
    assert connect(two.other) == Account(name="Synthetic Team")
    assert two.gmail.status(MEMBER)["account_email"] == two.google.email
    assert two.other.status(MEMBER)["account_name"] == "Synthetic Team"

    # A token sealed for one provider cannot be opened as the other's.
    row = stored(two)["synthetic"]
    with pytest.raises(TokenUnreadable):
        gc.SETTINGS.keys.unseal(
            claim(two, two.other).sealed, token_aad(row["id"], two.user, "gmail")
        )

    held = claim(two, two.gmail)  # The other provider's cooldown does not apply.
    with pytest.raises(ImportTooSoon):
        claim(two, two.gmail)
    assert two.gmail.mark_expired(held.id, held.user_id, held.version)
    with pytest.raises(ConnectionExpired):
        claim(two, two.gmail)
    assert stored(two)["synthetic"]["status"] == "active"

    assert two.other.disconnect(MEMBER) == {"disconnected": True, "revoked": True}
    assert two.other_client.revoked == ["other-token-1"] and two.google.revoked == []
    with pytest.raises(NotConnected):
        claim(two, two.other)
    assert set(stored(two)) == {"gmail"}


@pytest.mark.postgres
def test_export_shows_one_provider_at_a_time(two):
    connect(two.gmail)
    connect(two.other)
    with two.engine.connect() as c:
        gmail = export_rows(c, two.user, "gmail")
        other = export_rows(c, two.user, "synthetic")
    assert [r["provider"] for r in gmail["connections"] + gmail["events"]] == ["gmail"] * 2
    assert [r["provider"] for r in other["connections"] + other["events"]] == ["synthetic"] * 2
    assert other["connections"][0]["account_name"] == "Synthetic Team"
    assert "token" not in str(gmail) + str(other)


@pytest.mark.postgres
def test_operator_deletion_leaves_the_other_provider_alone(two):
    connect(two.gmail)
    connect(two.other)
    deleted = delete_for_subject(
        two.engine, "test", "member", keys=gc.SETTINGS.keys, client=two.google
    )
    assert (deleted.connections, deleted.pending, deleted.events, deleted.revoked) == (
        1,
        1,
        1,
        True,
    )
    assert two.other_client.revoked == [] and set(stored(two)) == {"synthetic"}

    connect(two.gmail)
    with two.engine.begin() as c:
        rest = delete_connections(c, "test", "member", "synthetic")
    assert (len(rest.rows), rest.pending, rest.events) == (1, 1, 1)
    assert "other-token" not in repr(rest) and "ciphertext" not in repr(rest)
    assert not revoke_deleted(rest, "synthetic", None, two.other_client)
    assert revoke_deleted(rest, "synthetic", gc.SETTINGS.keys, two.other_client)
    assert two.other_client.revoked == ["other-token-1"] and set(stored(two)) == {"gmail"}


@pytest.mark.postgres
def test_purging_one_provider_keeps_the_others_old_records(two):
    connect(two.gmail)
    connect(two.other)
    begin(two.other)
    with two.engine.begin() as c:
        c.execute(
            text("""UPDATE gmail_connect_transactions SET created_at=now() - interval '2 days',
            expires_at=now() - interval '1 day'""")
        )
        c.execute(text("ALTER TABLE provider_connection_events DISABLE TRIGGER USER"))
        c.execute(
            text("UPDATE provider_connection_events SET occurred_at=now() - interval '366 days'")
        )
        c.execute(text("ALTER TABLE provider_connection_events ENABLE TRIGGER USER"))
    with pytest.raises(ValueError):
        purge_connection_records(two.engine, "gmail", batch=0)
    assert purge_connection_records(two.engine, "gmail") == (1, 1)
    # One row per batch still removes everything.
    assert purge_connection_records(two.engine, "synthetic", batch=1) == (2, 1)
    assert set(stored(two)) == {"gmail", "synthetic"}


@pytest.mark.postgres
def test_a_reconnect_is_a_change_only_when_the_account_may_differ(two):
    for service, changed in ((two.gmail, False), (two.other, True)):
        connect(service)
        held = claim(two, service)
        with two.engine.begin() as c:
            service.require_unchanged(c, held)
        connect(service)
        with two.engine.begin() as c:
            if changed:
                with pytest.raises(ConnectionChanged):
                    service.require_unchanged(c, held)
            else:
                service.require_unchanged(c, held)
        service.disconnect(MEMBER)
        with two.engine.begin() as c, pytest.raises(ConnectionChanged):
            service.require_unchanged(c, held)


@pytest.mark.postgres
def test_every_connection_names_its_account_and_gmail_needs_an_address(two):
    connect(two.gmail)
    connect(two.other)
    for provider, change in (
        ("gmail", "account_email=NULL, account_name='Someone'"),
        ("synthetic", "account_name=NULL"),
        ("synthetic", "account_name=''"),
    ):
        with pytest.raises(IntegrityError), two.engine.begin() as c:
            c.execute(
                text(f"UPDATE provider_connections SET {change} WHERE provider=:p"),
                {"p": provider},
            )


@pytest.mark.postgres
def test_only_gmail_is_allowed_until_a_provider_is_added(setup):
    engine = setup[0].engine
    for table in (
        "provider_connections",
        "provider_connection_events",
        "gmail_connect_transactions",
    ):
        with engine.connect() as c:
            checks = " ".join(
                c.execute(
                    text("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
                    WHERE conrelid=CAST(:t AS regclass) AND contype='c'"""),
                    {"t": table},
                ).scalars()
            )
        assert "'gmail'" in checks and "synthetic" not in checks
    assert GMAIL.path == gc.BASE and GMAIL.cookie == "flowpilot_gmail"


@pytest.mark.postgres
def test_downgrade_refuses_another_providers_rows_and_keeps_gmail(two, pg):
    _, config = pg
    connect(two.gmail)
    connect(two.other)
    with pytest.raises(DBAPIError, match="Cannot downgrade"), two.engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0027_gmail_imports")
    with two.engine.begin() as c:
        delete_connections(c, "test", "member", "synthetic")
    with two.engine.begin() as c:
        # The dropped checks are part of the upgrade, so put back the one it removes.
        c.execute(
            text("""ALTER TABLE gmail_connect_transactions
            ADD CONSTRAINT gmail_connect_provider_check CHECK (provider = 'gmail')""")
        )
        config.attributes["connection"] = c
        command.downgrade(config, "0027_gmail_imports")
        assert c.execute(text("SELECT account_email FROM provider_connections")).scalar_one()
        command.upgrade(config, "head")
        assert c.execute(text("SELECT provider FROM gmail_connect_transactions LIMIT 1")).scalar()
