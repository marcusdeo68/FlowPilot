"""Connecting and disconnecting Gmail on PostgreSQL with a fake Google (0111). No network."""

import base64
import logging
import re
from html import unescape
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import delete_gmail_data, purge_expired
from flowpilot_api.gmail_connections import (
    GmailConnectionService,
    GmailSettings,
    delete_for_subject,
)
from flowpilot_api.google_client import (
    GMAIL_READONLY,
    GOOGLE_ISSUER,
    FakeGoogleClient,
    GoogleRejected,
    GoogleUnavailable,
)
from flowpilot_api.token_crypto import TokenKeys
from flowpilot_api.workspace_api import create_workspace_app
from flowpilot_api.write_limits import WriteLimiter, WriteLimitUnavailable, WriteRateLimited
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_login_flow import assert_sign_in_csp

pytestmark = pytest.mark.postgres

ORIGIN = "http://127.0.0.1"
CLIENT_ID = "123-synthetic.apps.googleusercontent.com"
SECRET = "synthetic-client-secret-value"
KEY = base64.urlsafe_b64encode(b"\x07" * 32).decode().rstrip("=")
SETTINGS = GmailSettings(True, CLIENT_ID, SECRET, TokenKeys.parse(f"k1:{KEY}"))
CODE = "4/0Asynthetic-authorization-code"
BASE = "/api/v2/connections/gmail"


@pytest.fixture
def env(setup, token_tools):
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    fake = FakeGoogleClient()
    app = create_workspace_app(
        engine=engine,
        verifier=verifier,
        browser_origin=ORIGIN,
        gmail=lambda e: GmailConnectionService(e, SETTINGS, origin=ORIGIN, client=fake),
    )
    return SimpleNamespace(
        app=app,
        engine=engine,
        sign=sign,
        fake=fake,
        users=users,
        workspace=workspace,
        issuer=config.issuer,
    )


def browser(env, subject="member", scope=None):
    client = TestClient(env.app, base_url=ORIGIN)
    overrides = {"scope": scope} if scope else None
    issued = client.post(
        "/api/v2/session",
        headers={
            "Authorization": f"Bearer {env.sign(subject, overrides=overrides)}",
            "Origin": ORIGIN,
        },
    )
    assert issued.status_code == 201, issued.text
    return client, {"Origin": ORIGIN, "X-CSRF-Token": issued.json()["csrf_token"]}


def start(client, headers, version=3):
    response = client.post(BASE + "/start", json={"disclosure_version": version}, headers=headers)
    assert response.status_code == 200, response.text
    query = parse_qs(urlsplit(response.json()["authorization_url"]).query)
    return {key: values[0] for key, values in query.items()}, response


def callback(client, state, **extra):
    query = {"state": state, "code": CODE, "scope": GMAIL_READONLY, "iss": GOOGLE_ISSUER} | extra
    query = {k: v for k, v in query.items() if v is not None}
    return client.get(BASE + "/callback?" + urlencode(query))


def hidden(page):
    return {
        unescape(name): unescape(value)
        for name, value in re.findall(r'name="([^"]*)" value="([^"]*)"', page.text)
    }


def complete(client, fields, origin=ORIGIN):
    headers = {} if origin is None else {"Origin": origin}
    return client.post(BASE + "/complete", data=fields, headers=headers, follow_redirects=False)


def connect(client, headers, **extra):
    params, _ = start(client, headers)
    page = callback(client, params["state"], **extra)
    assert page.status_code == 200, page.text
    return complete(client, hidden(page))


def set_pending(client, value):
    client.cookies.delete("flowpilot_gmail")
    client.cookies.set("flowpilot_gmail", value, domain="127.0.0.1", path=BASE)


def rows(env, sql, **params):
    with env.engine.connect() as connection:
        return connection.execute(text(sql), params).mappings().all()


def events(env):
    return [
        r["operation"]
        for r in rows(env, "SELECT operation FROM provider_connection_events ORDER BY occurred_at")
    ]


def test_connect_stores_only_a_sealed_token_then_disconnect_revokes(env, caplog):
    caplog.set_level(logging.DEBUG)
    client, headers = browser(env)
    status = client.get(BASE, headers=headers).json()
    assert status["available"] is True and status["connected"] is False
    assert "never changes, sends or deletes" in status["disclosure"]

    params, started = start(client, headers)
    assert params == {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": ORIGIN + BASE + "/callback",
        "scope": GMAIL_READONLY,
        "access_type": "offline",
        "prompt": "consent",
        "state": params["state"],
        "code_challenge": params["code_challenge"],
        "code_challenge_method": "S256",
    }
    cookie = started.headers["set-cookie"]
    assert "flowpilot_gmail=" in cookie and "HttpOnly" in cookie
    assert "SameSite=lax" in cookie and f"Path={BASE}" in cookie and "Max-Age=600" in cookie
    verifier = client.cookies.get("flowpilot_gmail")
    assert verifier not in started.text and params["state"] not in str(
        rows(env, "SELECT * FROM gmail_connect_transactions")
    )

    page = callback(client, params["state"], authuser="0", prompt="consent", hd="example.com")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["referrer-policy"] == "strict-origin"
    assert_sign_in_csp(page, "'self'")
    assert hidden(page) == {"state": params["state"], "code": CODE}
    assert "example.com" not in page.text and "authuser" not in page.text
    assert rows(env, "SELECT * FROM provider_connections") == []  # The GET changed nothing.

    done = complete(client, hidden(page))
    assert done.status_code == 303 and done.headers["location"] == "/api/v2/workspace"
    assert 'flowpilot_gmail=""' in done.headers["set-cookie"]
    ((code, sent_verifier, redirect),) = env.fake.exchanges
    assert (code, sent_verifier, redirect) == (CODE, verifier, ORIGIN + BASE + "/callback")

    (row,) = rows(env, "SELECT * FROM provider_connections")
    assert row["status"] == "active" and row["key_id"] == "k1"
    assert row["account_email"] == "gmail-test@example.com"
    assert row["user_id"] == env.users["member"]
    refresh = env.fake.refresh_token + "-1"
    for value in row.values():
        assert refresh not in str(value)
        assert not (isinstance(value, bytes | memoryview) and refresh.encode() in bytes(value))
    status = client.get(BASE, headers=headers).json()
    assert status["connected"] is True and status["account_email"] == "gmail-test@example.com"
    assert "key_id" not in status and "token_ciphertext" not in status

    # The same form again: the pending record was used.
    assert complete(client, hidden(page)).status_code == 400

    gone = client.post(BASE + "/disconnect", headers=headers)
    assert gone.json() == {"disconnected": True, "revoked": True}
    assert env.fake.revoked == [refresh]
    assert rows(env, "SELECT * FROM provider_connections") == []
    assert events(env) == ["connected", "disconnected", "revoked"]
    assert client.post(BASE + "/disconnect", headers=headers).json() == {
        "disconnected": False,
        "revoked": False,
    }
    # The test client logs its own request URLs; the application must log none of these.
    logged = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    for secret in (refresh, CODE, verifier, params["state"], SECRET, KEY):
        assert secret not in logged


def test_off_by_default_every_route_is_absent(setup, token_tools):
    service, *_ = setup
    _, verifier, sign = token_tools
    app = create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=ORIGIN)
    client = TestClient(app, base_url=ORIGIN)
    auth = {"Authorization": f"Bearer {sign('member')}"}
    assert client.get(BASE, headers=auth).status_code == 404
    assert client.post(BASE + "/start", json={"disclosure_version": 3}, headers=auth).status_code
    assert client.get(BASE + "/callback?state=x").status_code == 404
    assert client.post(BASE + "/complete", data={}, headers={"Origin": ORIGIN}).status_code == 404


def test_settings_fail_at_startup_when_enabled_incompletely(setup, token_tools, monkeypatch):
    service, *_ = setup
    _, verifier, _ = token_tools
    monkeypatch.setenv("FLOWPILOT_GMAIL", "1")
    for name, value in (
        ("FLOWPILOT_GOOGLE_CLIENT_ID", CLIENT_ID),
        ("FLOWPILOT_GOOGLE_CLIENT_SECRET", SECRET),
        ("FLOWPILOT_TOKEN_KEYS", f"k1:{KEY}"),
    ):
        with pytest.raises(ValueError) as caught:
            create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=ORIGIN)
        assert SECRET not in str(caught.value) and KEY not in str(caught.value)
        monkeypatch.setenv(name, value)
    create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=ORIGIN)
    # Connecting needs a browser origin for its fixed redirect.
    with pytest.raises(ValueError):
        create_workspace_app(engine=service.engine, verifier=verifier)
    monkeypatch.setenv("FLOWPILOT_GMAIL", "yes")
    with pytest.raises(ValueError):
        GmailSettings.from_environment()
    monkeypatch.setenv("FLOWPILOT_GMAIL", "1")
    monkeypatch.setenv("FLOWPILOT_GOOGLE_CLIENT_ID", "not-a-google-client")
    with pytest.raises(ValueError):
        GmailSettings.from_environment()
    assert SECRET not in repr(GmailSettings(True, CLIENT_ID, SECRET, TokenKeys.parse(f"k1:{KEY}")))


def test_only_a_signed_in_writing_browser_session_can_start(env):
    bearer = TestClient(env.app, base_url=ORIGIN)
    auth = {"Authorization": f"Bearer {env.sign('member')}"}
    assert bearer.get(BASE, headers=auth).status_code == 200
    started = bearer.post(BASE + "/start", json={"disclosure_version": 3}, headers=auth)
    assert started.status_code == 401
    assert bearer.post(BASE + "/disconnect", headers=auth).status_code == 401

    reader, headers = browser(env, scope="flowpilot:read")
    assert reader.get(BASE, headers=headers).status_code == 200
    assert (
        reader.post(BASE + "/start", json={"disclosure_version": 3}, headers=headers).status_code
        == 403
    )

    client, headers = browser(env)
    no_csrf = {"Origin": ORIGIN}
    assert (
        client.post(BASE + "/start", json={"disclosure_version": 3}, headers=no_csrf).status_code
        == 403
    )
    assert client.get(BASE).status_code == 401  # A cookie read without the tab's token.
    stale = client.post(BASE + "/start", json={"disclosure_version": 2}, headers=headers)
    assert stale.status_code == 409
    for body in ({}, {"disclosure_version": "1"}, {"disclosure_version": 1, "extra": True}):
        assert client.post(BASE + "/start", json=body, headers=headers).status_code == 422
    assert rows(env, "SELECT * FROM gmail_connect_transactions") == []


def test_completion_is_bound_to_origin_session_account_and_time(env):
    client, headers = browser(env)
    params, _ = start(client, headers)
    fields = hidden(callback(client, params["state"]))
    assert complete(client, fields, origin="https://evil.example").status_code == 403
    assert complete(client, fields, origin=None).status_code == 403

    # The same account in another browser session cannot finish this start.
    other_tab, _ = browser(env)
    set_pending(other_tab, client.cookies.get("flowpilot_gmail"))
    assert complete(other_tab, fields).status_code == 400
    # Nor can another account that somehow holds the verifier.
    owner, _ = browser(env, "owner")
    set_pending(owner, client.cookies.get("flowpilot_gmail"))
    assert complete(owner, fields).status_code == 400
    # A verifier that does not match the state.
    params, _ = start(client, headers)
    fields = hidden(callback(client, params["state"]))
    set_pending(client, "x" * 43)
    assert complete(client, fields).status_code == 400

    # Expired: ten minutes passed.
    params, _ = start(client, headers)
    fields = hidden(callback(client, params["state"]))
    with env.engine.begin() as connection:
        connection.execute(
            text("""UPDATE gmail_connect_transactions SET created_at=created_at - interval '1 hour',
            expires_at=clock_timestamp() - interval '1 second' WHERE consumed_at IS NULL""")
        )
    assert complete(client, fields).status_code == 400

    # A newer start replaces an older one.
    first, _ = start(client, headers)
    first_fields = hidden(callback(client, first["state"]))
    first_verifier = client.cookies.get("flowpilot_gmail")
    start(client, headers)
    set_pending(client, first_verifier)
    assert complete(client, first_fields).status_code == 400

    # Signed out between start and finish.
    params, _ = start(client, headers)
    fields = hidden(callback(client, params["state"]))
    client.delete("/api/v2/session", headers=headers)
    signed_out = complete(client, fields)
    assert signed_out.status_code == 401 and "Sign in to FlowPilot" in signed_out.text
    assert_sign_in_csp(signed_out, "'self'")
    assert env.fake.exchanges == []
    assert rows(env, "SELECT * FROM provider_connections") == []


@pytest.mark.parametrize(
    "query",
    [
        {"code": None},
        {"error": "access_denied"},  # Both code and error.
        {"iss": "https://evil.example"},
        {"state": "short"},
        {"code": "line\nbreak"},
    ],
)
def test_callback_rejects_malformed_answers_without_changing_anything(env, query):
    client, headers = browser(env)
    params, _ = start(client, headers)
    page = callback(client, query.pop("state", params["state"]), **query)
    assert page.status_code == 400 and "expired or was already used" in page.text
    assert_sign_in_csp(page, "'self'")
    assert "<form" not in page.text


def test_callback_needs_exactly_one_pending_cookie(env):
    client, headers = browser(env)
    params, _ = start(client, headers)
    verifier = client.cookies.get("flowpilot_gmail")
    query = BASE + "/callback?" + urlencode({"state": params["state"], "code": CODE})
    bare = TestClient(env.app, base_url=ORIGIN)
    assert bare.get(query).status_code == 400
    doubled = bare.get(
        query, headers={"Cookie": f"flowpilot_gmail={verifier}; flowpilot_gmail={verifier}"}
    )
    assert doubled.status_code == 400
    other_host = TestClient(env.app, base_url="http://localhost")
    assert (
        other_host.get(query, headers={"Cookie": f"flowpilot_gmail={verifier}"}).status_code == 400
    )


def test_a_denied_consent_consumes_the_start_and_stores_nothing(env):
    client, headers = browser(env)
    params, _ = start(client, headers)
    page = client.get(
        BASE + "/callback?" + urlencode({"state": params["state"], "error": "access_denied"})
    )
    assert hidden(page) == {"state": params["state"], "error": "provider_error"}
    denied = complete(client, hidden(page))
    assert denied.status_code == 200 and "Google did not grant access" in denied.text
    assert_sign_in_csp(denied, "'self'")
    assert env.fake.exchanges == []
    assert rows(env, "SELECT * FROM gmail_connect_transactions WHERE consumed_at IS NULL") == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"scopes": frozenset()}, "needs permission to read your email"),
        ({"scopes": frozenset({GMAIL_READONLY, "https://mail.google.com/"})}, "needs permission"),
        ({"refresh_token": None}, "could not be used"),
        ({"token_type": "mac"}, "could not be used"),
        ({"exchange_error": GoogleRejected("status_400")}, "could not be used"),
    ],
)
def test_unusable_grants_store_nothing(env, change, message):
    for name, value in change.items():
        setattr(env.fake, name, value)
    client, headers = browser(env)
    refused = connect(client, headers)
    assert refused.status_code == 400 and message in refused.text
    assert rows(env, "SELECT * FROM provider_connections") == []
    # A refused grant is not revoked: Google keeps one grant per account and project.
    assert env.fake.revoked == []


def test_google_outage_is_a_retryable_page(env):
    env.fake.exchange_error = GoogleUnavailable("timeout")
    client, headers = browser(env)
    down = connect(client, headers)
    assert down.status_code == 503 and "temporarily unavailable" in down.text
    assert rows(env, "SELECT * FROM provider_connections") == []


def test_reconnect_replaces_the_token_without_revoking_the_new_grant(env):
    client, headers = browser(env)
    assert connect(client, headers).status_code == 303
    (first,) = rows(env, "SELECT * FROM provider_connections")
    # Google can rename an account, so a new address may still be the same grant:
    # FlowPilot never revokes on reconnect, whatever the address.
    for version, email in ((2, "renamed@example.com"), (3, "other@example.com")):
        env.fake.email = email
        assert connect(client, headers).status_code == 303
        (current,) = rows(env, "SELECT * FROM provider_connections")
        assert current["id"] == first["id"] and current["version"] == version
        assert current["account_email"] == email
        assert bytes(current["token_ciphertext"]) != bytes(first["token_ciphertext"])
    assert env.fake.revoked == []
    assert events(env) == ["connected", "reconnected", "reconnected"]
    client.post(BASE + "/disconnect", headers=headers)
    assert env.fake.revoked == [env.fake.refresh_token + "-3"]


@pytest.mark.parametrize(
    ("error", "status"),
    [(WriteRateLimited(30), 429), (WriteLimitUnavailable(), 503)],
)
def test_a_refused_write_finishes_as_a_page_and_clears_the_cookie(env, monkeypatch, error, status):
    client, headers = browser(env)
    params, _ = start(client, headers)
    fields = hidden(callback(client, params["state"]))

    def refuse(self, principal):
        raise error

    monkeypatch.setattr(WriteLimiter, "admit", refuse)
    refused = complete(client, fields)
    assert refused.status_code == status
    assert refused.headers["content-type"].startswith("text/html")
    assert refused.headers.get("retry-after") == ("30" if status == 429 else None)
    assert 'flowpilot_gmail=""' in refused.headers["set-cookie"]
    assert env.fake.exchanges == []
    assert rows(env, "SELECT * FROM provider_connections") == []


def test_failed_revocation_still_disconnects_and_says_so(env):
    env.fake.revoke_result = False
    client, headers = browser(env)
    connect(client, headers)
    assert client.post(BASE + "/disconnect", headers=headers).json() == {
        "disconnected": True,
        "revoked": False,
    }
    assert rows(env, "SELECT * FROM provider_connections") == []
    assert events(env) == ["connected", "disconnected", "revoke_failed"]


def test_connections_are_private_to_their_account(env):
    member, member_headers = browser(env)
    connect(member, member_headers)
    owner, owner_headers = browser(env, "owner")
    assert owner.get(BASE, headers=owner_headers).json()["connected"] is False
    assert owner.post(BASE + "/disconnect", headers=owner_headers).json()["disconnected"] is False
    assert len(rows(env, "SELECT * FROM provider_connections")) == 1
    # The member's workspace export carries the connection; the owner's does not.
    path = f"/api/v2/workspaces/{env.workspace}/export"
    mine = member.get(path, headers=member_headers).json()["gmail"]
    assert [c["account_email"] for c in mine["connections"]] == ["gmail-test@example.com"]
    assert [e["operation"] for e in mine["events"]] == ["connected"]
    exported = str(mine)
    assert "token" not in exported.replace("scopes", "") and "k1" not in exported
    assert owner.get(path, headers=owner_headers).json()["gmail"] == {
        "connections": [],
        "events": [],
        "imported_messages": [],
    }


def test_events_reject_edits(env):
    client, headers = browser(env)
    connect(client, headers)
    with pytest.raises(DBAPIError), env.engine.begin() as connection:
        connection.execute(text("UPDATE provider_connection_events SET operation='expired'"))
    with pytest.raises(DBAPIError), env.engine.begin() as connection:
        connection.execute(text("TRUNCATE provider_connection_events"))


def test_operator_deletion_and_retention(env, monkeypatch, capsys):
    client, headers = browser(env)
    connect(client, headers)
    start(client, headers)
    deleted = delete_for_subject(
        env.engine, env.issuer, "member", keys=SETTINGS.keys, client=env.fake
    )
    assert (deleted.connections, deleted.pending, deleted.events, deleted.revoked) == (
        1,
        2,
        1,
        True,
    )
    assert deleted.imported == 0
    assert env.fake.revoked == [env.fake.refresh_token + "-1"]
    for table in (
        "provider_connections",
        "gmail_connect_transactions",
        "provider_connection_events",
    ):
        assert rows(env, f"SELECT * FROM {table}") == []

    # Retention: day-old pending starts and year-old events go; newer ones stay.
    owner, owner_headers = browser(env, "owner")
    connect(owner, owner_headers)
    start(owner, owner_headers)
    with env.engine.begin() as connection:
        connection.execute(
            text("""UPDATE gmail_connect_transactions SET created_at=now() - interval '2 days',
            expires_at=now() - interval '2 days' + interval '10 minutes'
            WHERE consumed_at IS NOT NULL""")
        )
        connection.execute(text("ALTER TABLE provider_connection_events DISABLE TRIGGER USER"))
        connection.execute(
            text("UPDATE provider_connection_events SET occurred_at=now() - interval '366 days'")
        )
        connection.execute(text("ALTER TABLE provider_connection_events ENABLE TRIGGER USER"))

    monkeypatch.setattr(purge_expired, "create_database_engine", lambda: _Undisposed(env.engine))
    assert purge_expired.main([]) == 0
    out = capsys.readouterr().out
    assert "Deleted 1 pending Gmail connection(s) and 1 Gmail connection event(s)." in out
    assert len(rows(env, "SELECT * FROM gmail_connect_transactions")) == 1
    assert len(rows(env, "SELECT * FROM provider_connections")) == 1

    monkeypatch.setattr(
        delete_gmail_data, "create_database_engine", lambda: _Undisposed(env.engine)
    )
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", env.issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", env.issuer + "/jwks")
    assert delete_gmail_data.main(["--subject", "owner"]) == 0
    captured = capsys.readouterr()
    assert captured.out == (
        "Deleted 1 Gmail connection(s), 1 pending connection(s), 0 connection event(s) and"
        " 0 imported-email record(s).\n"
        "Deleted 0 imported email(s) that no task uses and kept 0.\n"
        "Gmail is turned off here, so Google was not asked to revoke the access. The person can"
        " remove FlowPilot in their Google Account.\n"
    )
    assert "owner" not in captured.out + captured.err
    assert rows(env, "SELECT * FROM provider_connections") == []


class _Undisposed:
    """The shared test engine, with ``dispose`` made harmless for the commands."""

    def __init__(self, engine):
        self._engine = engine

    def __getattr__(self, name):
        return getattr(self._engine, name)

    def dispose(self):
        pass


def test_delete_command_rejects_bad_subjects_and_never_prints_them(monkeypatch, capsys):
    assert delete_gmail_data.main(["--subject", "bad subject\n"]) == 2
    assert "bad subject" not in capsys.readouterr().err


def test_migration_downgrade_refuses_while_connections_exist(env, pg):
    _, config = pg
    client, headers = browser(env)
    connect(client, headers)
    with (
        pytest.raises(DBAPIError, match="Cannot downgrade"),
        env.engine.begin() as connection,
    ):
        config.attributes["connection"] = connection
        command.downgrade(config, "0025_source_deletion")
    delete_for_subject(env.engine, env.issuer, "member")
    with env.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0025_source_deletion")
        assert (
            connection.execute(text("SELECT to_regclass('provider_connections')")).scalar() is None
        )
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT to_regclass('provider_connections')")).scalar()
