"""Replacing the token encryption key on PostgreSQL, with two providers (0115)."""

import base64
from types import SimpleNamespace

import pytest
import test_gmail_connections as gc
import test_provider_connections as pc
from flowpilot_api import provider_connections, reseal_tokens
from flowpilot_api.provider_connections import ProviderSettings, ProviderUnavailable
from flowpilot_api.token_crypto import Sealed, TokenKeys, token_aad
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

pytestmark = pytest.mark.postgres

two = pc.two
OLD = gc.SETTINGS.keys.keys[0]
NEW = ("k2", b"n" * 32)
SEALED = ("key_id", "token_nonce", "token_ciphertext")
OLD_NEW, NEW_OLD, ONLY_NEW = (TokenKeys(k) for k in ((OLD, NEW), (NEW, OLD), (NEW,)))


@pytest.fixture
def connected(two):
    pc.connect(two.gmail)
    pc.connect(two.other)
    return two


def opened(two, keys):
    return {
        name: keys.unseal(
            Sealed(*(row[k] for k in SEALED)), token_aad(row["id"], row["user_id"], name)
        )
        for name, row in pc.stored(two).items()
    }


def reseal(two, keys=NEW_OLD):
    return provider_connections.reseal_tokens(two.engine, keys)


def with_keys(two, keys):
    """Both services as a release configured with these keys would run them."""
    settings = ProviderSettings(True, "synthetic-client", "synthetic-secret", keys)
    gmail = type(gc.SETTINGS)(True, gc.SETTINGS.client_id, gc.SETTINGS.client_secret, keys)
    return SimpleNamespace(
        gmail=type(two.gmail)(two.engine, gmail, origin=gc.ORIGIN, client=two.google),
        other=pc.OtherService(two.engine, settings, origin=gc.ORIGIN, client=two.other_client),
    )


def command(two, monkeypatch, capsys, raw=None, argv=()):
    if raw is None:
        raw = ",".join(
            f"{i}:{base64.urlsafe_b64encode(k).decode().rstrip('=')}" for i, k in NEW_OLD.keys
        )
    monkeypatch.setenv("FLOWPILOT_TOKEN_KEYS", raw)
    monkeypatch.setattr(reseal_tokens, "create_database_engine", lambda: gc._Undisposed(two.engine))
    code = reseal_tokens.main(list(argv))
    out = capsys.readouterr()
    for secret in ("1//synthetic", "other-token", *raw.replace(",", ":").split(":")[1::2]):
        assert secret not in out.out + out.err
    return code, out.out, out.err


def events(two):
    with two.engine.connect() as c:
        return c.execute(text("SELECT * FROM provider_connection_events ORDER BY id")).all()


def test_every_providers_token_moves_to_the_first_key_and_nothing_else_changes(connected):
    two = connected
    before, tokens, log = pc.stored(two), opened(two, OLD_NEW), events(two)
    report = reseal(two)
    assert (report.resealed, report.current, report.unreadable) == (2, 0, 0)
    assert report.removable(NEW_OLD) == (OLD[0],)
    after = pc.stored(two)
    assert opened(two, ONLY_NEW) == tokens and len(set(tokens.values())) == 2
    for name, row in after.items():
        assert {k for k in row if row[k] != before[name][k]} == set(SEALED)
    assert events(two) == log

    again = reseal(two)
    assert (again.resealed, again.current) == (0, 2)
    assert pc.stored(two) == after  # A second run writes nothing.


def test_an_expired_connection_has_no_token_to_move(connected):
    two = connected
    held = pc.claim(two, two.gmail)
    assert two.gmail.mark_expired(held.id, held.user_id, held.version)
    report = reseal(two)
    assert (report.resealed, report.unreadable) == (1, 0)
    assert report.removable(NEW_OLD) == (OLD[0],)


def test_stopping_partway_loses_nothing_and_a_rerun_finishes(connected, monkeypatch):
    two = connected
    tokens = opened(two, OLD_NEW)
    real, calls = provider_connections._reseal, []

    def fail_second(*args):
        calls.append(args)
        if len(calls) == 2:
            raise OperationalError("synthetic", {}, Exception("connection lost"))
        return real(*args)

    with monkeypatch.context() as m:
        m.setattr(provider_connections, "_reseal", fail_second)
        with pytest.raises(OperationalError):
            reseal(two)
    assert {row["key_id"] for row in pc.stored(two).values()} == {OLD[0], NEW[0]}
    assert opened(two, OLD_NEW) == opened(two, NEW_OLD) == tokens
    report = reseal(two)
    assert (report.resealed, report.current) == (1, 1)
    assert opened(two, ONLY_NEW) == tokens


def test_a_token_no_configured_key_opens_is_kept_and_blocks_removal(connected):
    two = connected
    before = pc.stored(two)
    for keys in (
        ONLY_NEW,  # The old key is missing.
        TokenKeys((NEW, (OLD[0], b"x" * 32))),  # Its ID now names other bytes.
        TokenKeys(((OLD[0], b"x" * 32),)),  # The same mistake on the first key.
    ):
        report = reseal(two, keys)
        assert (report.resealed, report.current, report.unreadable) == (0, 0, 2)
        assert report.removable(keys) is None
        assert pc.stored(two) == before
    with two.engine.begin() as c:
        c.execute(
            text("""UPDATE provider_connections
            SET token_ciphertext=set_byte(token_ciphertext, 0, get_byte(token_ciphertext, 0) # 1)
            WHERE provider='gmail'""")
        )
    report = reseal(two)
    assert (report.resealed, report.unreadable) == (1, 1)
    assert report.removable(NEW_OLD) is None


@pytest.mark.parametrize("name", ["gmail", "other"])  # By address, and by name only.
def test_an_import_running_across_a_reseal_still_stores_and_can_expire(connected, name):
    two = connected
    service = getattr(two, name)
    held = pc.claim(two, service)
    token = service.unseal(held)
    with two.engine.begin() as storing:
        service.require_unchanged(storing, held)
        # Re-sealing doesn't wait for an import that is storing its results.
        assert reseal(two).resealed == 2
    assert service.unseal(held) == token  # The copy it read still opens.
    with two.engine.begin() as c:
        service.require_unchanged(c, held)
    assert service.mark_expired(held.id, held.user_id, held.version)


def test_disconnecting_after_a_reseal_still_revokes(connected):
    two = connected
    tokens = opened(two, OLD_NEW)
    reseal(two)
    services = with_keys(two, NEW_OLD)
    assert services.gmail.disconnect(pc.MEMBER) == {"disconnected": True, "revoked": True}
    assert services.other.disconnect(pc.MEMBER) == {"disconnected": True, "revoked": True}
    assert two.google.revoked == [tokens["gmail"]]
    assert two.other_client.revoked == [tokens["synthetic"]]
    assert reseal(two).in_use == frozenset()


def test_a_row_deleted_after_the_scan_is_skipped(connected, monkeypatch):
    two = connected
    real = provider_connections._reseal

    def disconnect_first(engine, connection_id, keys):
        with engine.begin() as c:
            c.execute(text("DELETE FROM provider_connections WHERE id=:id"), {"id": connection_id})
        return real(engine, connection_id, keys)

    monkeypatch.setattr(provider_connections, "_reseal", disconnect_first)
    report = reseal(two)
    assert (report.resealed, report.current, report.unreadable) == (0, 0, 0)
    assert pc.stored(two) == {}


def test_a_held_row_times_out_and_the_command_says_to_run_again(connected, monkeypatch, capsys):
    two = connected
    tokens = opened(two, OLD_NEW)
    with two.engine.begin() as holder:
        holder.execute(text("SELECT 1 FROM provider_connections FOR UPDATE"))
        code, _, err = command(two, monkeypatch, capsys)
    assert code == 1 and "keep every key and run this again" in err
    assert opened(two, OLD_NEW) == tokens


def test_a_token_sealed_by_the_previous_release_meanwhile_asks_for_another_run(
    two, monkeypatch, capsys
):
    pc.connect(two.gmail)
    real = provider_connections._reseal

    def connect_meanwhile(*args):
        pc.connect(two.other)  # This release still seals with the old key.
        return real(*args)

    with monkeypatch.context() as m:
        m.setattr(provider_connections, "_reseal", connect_meanwhile)
        code, _, err = command(two, monkeypatch=m, capsys=capsys)
    assert code == 1 and "Run this again" in err
    code, out, _ = command(two, monkeypatch, capsys)
    assert code == 0 and f"You can remove: {OLD[0]}." in out


def test_why_the_new_key_is_deployed_second_before_it_is_first(two):
    """Releases with both keys read each other's tokens; one with only the old can't."""
    for sealing, reading in ((OLD_NEW, NEW_OLD), (NEW_OLD, OLD_NEW)):
        pc.connect(with_keys(two, sealing).other)
        held = pc.claim(two, two.other)
        assert with_keys(two, reading).other.unseal(held).startswith("other-token-")
        two.other.disconnect(pc.MEMBER)
    pc.connect(with_keys(two, NEW_OLD).other)
    with pytest.raises(ProviderUnavailable):
        two.other.unseal(pc.claim(two, two.other))


def test_the_command_reports_counts_and_key_ids_only(connected, monkeypatch, capsys):
    two = connected
    code, out, err = command(two, monkeypatch, capsys)
    assert (code, err) == (0, "")
    assert out == (
        "Re-sealed 2 token(s) with key k2; 0 already used it.\n"
        f"Every stored token opens with key k2.\nYou can remove: {OLD[0]}.\n"
    )
    only_new = "k2:" + "bm5u" * 10 + "bm4"
    code, out, _ = command(two, monkeypatch, capsys, raw=only_new)
    assert code == 0 and "No other key is configured." in out
    code, _, err = command(two, monkeypatch, capsys, raw="k3:" + "A" * 43)
    assert code == 1 and "2 token(s) could not be opened" in err
    for raw, argv in (("", ()), ("k2:short", ()), (only_new, ("--force",))):
        assert command(two, monkeypatch, capsys, raw=raw, argv=argv)[0] == 2
