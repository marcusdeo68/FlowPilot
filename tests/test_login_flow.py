"""Login configuration, bounded transport, and signed PostgreSQL HTTP flows."""

import base64
import hashlib
import html
import json
import re
import secrets
import socket
import threading
import time
from email.message import Message
from http.client import HTTPConnection, RemoteDisconnected
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from flowpilot_api import login, login_transactions
from flowpilot_api.browser_sessions import COOKIE_NAME
from flowpilot_api.identity import IdentityUnavailable
from flowpilot_api.login import (
    LOGIN_PATH,
    PENDING_COOKIE,
    SIGNED_OUT_PATH,
    LoginConfig,
    TokenExchange,
)
from flowpilot_api.sign_in_page import STYLE
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import create_engine, text

ORIGIN = "http://127.0.0.1"
CONFIG = LoginConfig(
    "synthetic-client", "https://identity.example/authorize", "https://identity.example/token"
)


def assert_sign_in_csp(page, form_action):
    # The one style is the fixed text, so nothing from a request or provider can be in it.
    assert re.findall(r"<style[^>]*>([^<]*)", page.text) == [STYLE]
    assert " style=" not in page.text
    digest = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
    assert page.headers["content-security-policy"] == (
        f"default-src 'none'; form-action {form_action}; "
        f"base-uri 'none'; frame-ancestors 'none'; style-src 'sha256-{digest}'"
    )


def test_login_configuration_opt_in_and_binding(token_tools, monkeypatch):
    _, verifier, _ = token_tools
    names = ("CLIENT_ID", "AUTHORIZATION_URL", "TOKEN_URL")
    for name in names:
        monkeypatch.delenv("FLOWPILOT_LOGIN_" + name, raising=False)
    assert LoginConfig.from_environment() is None
    engine = create_engine("sqlite://")
    try:
        with TestClient(
            create_workspace_app(engine=engine, verifier=verifier), base_url=ORIGIN
        ) as client:
            assert client.get(LOGIN_PATH).status_code == 404
        monkeypatch.setenv("FLOWPILOT_LOGIN_CLIENT_ID", "synthetic-client")
        with pytest.raises(ValueError):
            LoginConfig.from_environment()
        monkeypatch.setenv("FLOWPILOT_LOGIN_AUTHORIZATION_URL", CONFIG.authorization_url)
        monkeypatch.setenv("FLOWPILOT_LOGIN_TOKEN_URL", CONFIG.token_url)
        assert LoginConfig.from_environment() == CONFIG
        with pytest.raises(ValueError):
            create_workspace_app(engine=engine, verifier=verifier)
        with pytest.raises(ValueError):
            create_workspace_app(
                engine=engine,
                verifier=verifier,
                browser_origin=ORIGIN,
                login_config=LoginConfig(
                    "synthetic-client", "https://other.example/authorize", CONFIG.token_url
                ),
            )
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://identity.example/token",
        "https://user@identity.example/token",
        "https://identity.example/token?secret=x",
        "https://identity.example/token#fragment",
        "https://identity.example/token\n",
        "https://identity.example\\evil/token",
        "https://identity.example:bad/token",
        "https://identity.example:65536/token",
        "https://identity.example:0/token",
    ],
)
def test_login_rejects_unsafe_endpoints(endpoint):
    with pytest.raises(ValueError):
        LoginConfig("synthetic-client", endpoint, CONFIG.token_url)
    with pytest.raises(ValueError):
        LoginConfig("synthetic-client", CONFIG.authorization_url, endpoint)
    with pytest.raises(ValueError):
        LoginConfig("synthetic-client", CONFIG.authorization_url, CONFIG.token_url, endpoint)


@pytest.mark.parametrize("client_id", ["", " ", "bad client", "bad\tclient", "x" * 301])
def test_login_rejects_invalid_client_ids(client_id):
    with pytest.raises(ValueError):
        LoginConfig(client_id, CONFIG.authorization_url, CONFIG.token_url)


class TokenResponse:
    def __init__(self, raw, *, status=200, content_type="application/json"):
        self.raw, self.status, self.read_sizes = raw, status, []
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read1(self, size):
        self.read_sizes.append(size)
        chunk, self.raw = self.raw[:size], self.raw[size:]
        return chunk


def stub_transport(monkeypatch, response=None, error=None):
    calls = []

    class FakeSocket:
        def settimeout(self, timeout):
            assert 0 < timeout <= 5

        def shutdown(self, mode):
            pass

        def fileno(self):
            return 1

    class Connection:
        def __init__(self, host, port, *, timeout):
            assert host == "identity.example" and port is None and timeout == 5
            self.sock = FakeSocket()

        def connect(self):
            calls.append("connect")
            if error:
                raise error

        def request(self, method, path, *, body, headers):
            calls.append((method, path, body, headers))

        def getresponse(self):
            return response

        def close(self):
            calls.append("close")

    monkeypatch.setattr(login, "HTTPSConnection", Connection)
    return calls


@pytest.mark.parametrize("same_tick", [False, True])
def test_code_transport_uses_bounded_post_no_proxy_redirect_or_retry(monkeypatch, same_tick):
    if same_tick:
        # Adding five at this tick crosses a floating-point precision boundary.
        monkeypatch.setattr(login, "time", SimpleNamespace(monotonic=lambda: 251.004))
    response = TokenResponse(b'{"access_token":"signed-token","token_type":"bearer"}')
    calls = stub_transport(monkeypatch, response)
    monkeypatch.setenv("HTTPS_PROXY", "http://untrusted-proxy.invalid:1")
    callback = ORIGIN + LOGIN_PATH + "/callback"
    assert TokenExchange(CONFIG, callback)("synthetic code&=", "verifier") == "signed-token"
    method, path, body, headers = calls[1]
    assert calls[0] == "connect" and calls[-1] == "close" and len(calls) == 3
    assert method == "POST" and path == "/token"
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert headers["Accept"] == "application/json"
    assert parse_qs(body.decode("ascii")) == {
        "grant_type": ["authorization_code"],
        "client_id": [CONFIG.client_id],
        "code": ["synthetic code&="],
        "code_verifier": ["verifier"],
        "redirect_uri": [callback],
    }
    assert response.read_sizes == [4096, 4096]


@pytest.mark.parametrize(
    "raw,status,content_type",
    [
        (b"{}", 302, "application/json"),
        (b"{}", 200, "text/html"),
        (b"x" * 32769, 200, "application/json"),
        (b"\xff", 200, "application/json"),
        (b"[1]", 200, "application/json"),
        (b"null", 200, "application/json"),
        (b'{"access_token":"a","access_token":"b","token_type":"Bearer"}', 200, "application/json"),
        (b'{"access_token":"a","token_type":"Basic"}', 200, "application/json"),
        (b'{"access_token":"a","token_type":"Bearer","error":"denied"}', 200, "application/json"),
        (b'{"access_token":null,"token_type":"Bearer"}', 200, "application/json"),
        (b'{"access_token":"","token_type":"Bearer"}', 200, "application/json"),
        (
            json.dumps({"access_token": "x" * 16385, "token_type": "Bearer"}).encode(),
            200,
            "application/json",
        ),
    ],
)
def test_code_transport_rejects_untrusted_responses(monkeypatch, raw, status, content_type):
    response = TokenResponse(raw, status=status, content_type=content_type)
    calls = stub_transport(monkeypatch, response)
    with pytest.raises(IdentityUnavailable):
        TokenExchange(CONFIG, ORIGIN + LOGIN_PATH + "/callback")("code", "verifier")
    assert calls[0] == "connect" and calls[-1] == "close" and len(calls) == 3


@pytest.mark.parametrize(
    "error",
    [OSError("synthetic failure"), TimeoutError(), RemoteDisconnected()],
)
def test_code_transport_failure_never_retries(monkeypatch, error):
    calls = stub_transport(monkeypatch, error=error)
    with pytest.raises(IdentityUnavailable):
        TokenExchange(CONFIG, ORIGIN + LOGIN_PATH + "/callback")("code", "verifier")
    assert calls == ["connect", "close"]


@pytest.mark.parametrize("mode", ["success", "slow-header", "slow-body"])
def test_direct_transport_real_socket_success_and_total_response_deadline(monkeypatch, mode):
    """Exercise EOF/closed socket and slow byte streams absent from in-memory doubles."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(2)
    stopped = threading.Event()
    errors = []
    body = b'{"access_token":"synthetic-network-token","token_type":"Bearer"}'

    def serve():
        try:
            with listener.accept()[0] as peer:
                peer.settimeout(2)
                request = b""
                while b"\r\n\r\n" not in request:
                    request += peer.recv(4096)
                head, received_body = request.split(b"\r\n\r\n", 1)
                length = next(
                    int(line.split(b":", 1)[1])
                    for line in head.split(b"\r\n")
                    if line.lower().startswith(b"content-length:")
                )
                while len(received_body) < length:
                    received_body += peer.recv(4096)
                headers = (
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
                    + str(len(body)).encode()
                    + b"\r\n\r\n"
                )
                if mode == "success":
                    peer.sendall(headers + body)
                else:
                    stream = headers + body if mode == "slow-header" else body
                    if mode == "slow-body":
                        peer.sendall(headers)
                    for byte in stream:
                        if stopped.wait(0.03):
                            break
                        try:
                            peer.sendall(bytes([byte]))
                        except OSError:
                            break
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    monkeypatch.setattr(
        login,
        "HTTPSConnection",
        lambda host, port, timeout: HTTPConnection(
            "127.0.0.1", listener.getsockname()[1], timeout=timeout
        ),
    )
    monkeypatch.setattr(login, "EXCHANGE_SECONDS", 0.25)
    started = time.monotonic()
    try:
        exchange = TokenExchange(CONFIG, ORIGIN + LOGIN_PATH + "/callback")
        if mode == "success":
            assert exchange("code", "verifier") == "synthetic-network-token"
        else:
            with pytest.raises(IdentityUnavailable):
                exchange("code", "verifier")
            assert 0.15 <= time.monotonic() - started < 1.5
    finally:
        stopped.set()
        listener.close()
        thread.join(3)
    assert not thread.is_alive() and not errors


@pytest.fixture
def login_client(pg, token_tools):
    _, verifier, sign = token_tools
    calls = []
    outcome = {"token": sign("login-user")}

    def exchange(code, verifier):
        calls.append((code, verifier))
        if "error" in outcome:
            raise outcome["error"]
        return outcome["token"]

    app = create_workspace_app(
        engine=pg[0],
        verifier=verifier,
        browser_origin=ORIGIN,
        login_config=CONFIG,
        login_exchange=exchange,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, calls, outcome, sign, pg[0]


def begin(client):
    response = client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert response.status_code == 303
    fields = parse_qs(urlsplit(response.headers["location"]).query)
    return fields["state"][0], client.cookies.get(PENDING_COOKIE), response, fields


def complete(client, state, **kwargs):
    data = {"state": state, "iss": "https://identity.example", "code": "synthetic-code"}
    data.update(kwargs)
    return client.post(
        LOGIN_PATH + "/complete",
        content=urlencode(data),
        headers={"Origin": ORIGIN, "Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


def signed_in(issued):
    """A successful completion is a same-origin 303 to the workspace shell."""
    assert issued.status_code == 303
    assert issued.headers["location"] == "/api/v2/workspace"
    assert issued.headers["cache-control"] == "no-store"
    assert issued.headers["referrer-policy"] == "strict-origin"
    assert "code" not in issued.headers["location"] and "state" not in issued.headers["location"]
    session = next(
        value for value in issued.headers.get_list("set-cookie") if value.startswith(COOKIE_NAME)
    )
    assert "HttpOnly" in session and "SameSite=strict" in session
    assert "Path=/api/v2" in session and "Domain=" not in session
    return True


@pytest.mark.postgres
def test_login_http_signed_session_lifecycle(login_client):
    client, calls, _, _, engine = login_client
    page = client.get(LOGIN_PATH)
    assert page.status_code == 200 and "<form" in page.text
    assert page.headers["cache-control"] == "no-store"
    state, verifier, response, fields = begin(client)
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and f"Path={LOGIN_PATH}" in cookie
    assert "Domain=" not in cookie
    assert fields == {
        "response_type": ["code"],
        "client_id": [CONFIG.client_id],
        "redirect_uri": [ORIGIN + LOGIN_PATH + "/callback"],
        "scope": ["flowpilot:read flowpilot:write"],
        "state": [state],
        "code_challenge_method": ["S256"],
        "code_challenge": [
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        ],
    }
    callback = client.get(
        LOGIN_PATH + "/callback",
        params={
            "state": state,
            "iss": "https://identity.example",
            "code": '<synthetic&"code>',
            "redirect_uri": "https://extension.example/ignored",
        },
    )
    assert callback.status_code == 200 and "Continue sign-in" in callback.text
    assert "&lt;synthetic&amp;&quot;code&gt;" in callback.text
    assert "<script" not in callback.text and calls == []
    assert "extension.example" not in callback.text
    assert callback.headers["referrer-policy"] == "strict-origin"
    assert_sign_in_csp(callback, "'self'")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM browser_sessions")).scalar_one() == 0
        assert connection.execute(text("SELECT count(*) FROM users")).scalar_one() == 0
    assert "autofocus" in callback.text
    issued = complete(client, state)
    assert signed_in(issued)
    assert calls == [("synthetic-code", verifier)]
    assert client.cookies.get(PENDING_COOKIE) is None
    shell = client.get(issued.headers["location"])
    assert shell.status_code == 200 and "text/html" in shell.headers["content-type"]
    assert any("SameSite=strict" in value for value in issued.headers.get_list("set-cookie"))
    session = client.get("/api/v2/session")
    assert session.status_code == 200
    assert session.json()["subject"] == "login-user"
    csrf = session.json()["csrf_token"]
    assert (
        client.post(
            "/api/v2/workspaces", json={"name": "Denied"}, headers={"Origin": ORIGIN}
        ).status_code
        == 403
    )
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    assert (
        client.post(
            "/api/v2/workspaces", json={"name": "Synthetic login team"}, headers=headers
        ).status_code
        == 201
    )
    assert client.delete("/api/v2/session", headers=headers).status_code == 204
    client.cookies.set(PENDING_COOKIE, verifier, path=LOGIN_PATH)
    assert complete(client, state).status_code == 400
    assert len(calls) == 1


@pytest.mark.postgres
@pytest.mark.parametrize("origin", [None, "null", "http://localhost", "http://127.0.0.1:8001"])
def test_login_initiation_requires_exact_origin(login_client, origin):
    client, calls, _, _, engine = login_client
    headers = {} if origin is None else {"Origin": origin}
    assert client.post(LOGIN_PATH, headers=headers).status_code == 403
    assert calls == [] and client.cookies.get(PENDING_COOKIE) is None
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM login_transactions")).scalar_one() == 0


@pytest.mark.postgres
@pytest.mark.parametrize(
    "mutation",
    [
        "issuer",
        "duplicate",
        "state",
        "missing-cookie",
        "duplicate-cookie",
        "oversize",
        "encoding",
    ],
)
def test_callback_rejects_ambiguous_unbound_or_oversized_input(login_client, mutation):
    client, calls, _, _, _ = login_client
    state, verifier, _, _ = begin(client)
    params = {"state": state, "iss": "https://identity.example", "code": "synthetic-code"}
    headers = {}
    if mutation == "issuer":
        params["iss"] = "https://evil.example"
    if mutation == "state":
        params["state"] = "invalid"
    if mutation == "missing-cookie":
        client.cookies.clear()
    if mutation == "duplicate-cookie":
        headers["Cookie"] = f"{PENDING_COOKIE} ={verifier}; {PENDING_COOKIE}={verifier}"
    raw = urlencode(params)
    if mutation == "duplicate":
        raw += "&code=second"
    if mutation == "oversize":
        raw += "x" * 8193
    if mutation == "encoding":
        raw = raw.replace("synthetic-code", "%FF")
    response = client.get(LOGIN_PATH + "/callback?" + raw, headers=headers)
    assert response.status_code == 400 and calls == []
    assert response.headers.get_list("set-cookie") == []
    assert client.cookies.get(PENDING_COOKIE) == (
        None if mutation == "missing-cookie" else verifier
    )
    assert client.cookies.get(COOKIE_NAME) is None


@pytest.mark.postgres
@pytest.mark.parametrize(
    "failure", ["forged", "expired", "audience", "client", "id-token", "scope", "network"]
)
def test_exchange_or_strict_verification_failure_consumes_once(login_client, failure):
    client, calls, outcome, sign, engine = login_client
    state, verifier, _, _ = begin(client)
    tokens = {
        "forged": "forged",
        "expired": sign(overrides={"exp": int(time.time()) - 60}),
        "audience": sign(overrides={"aud": "other-api"}),
        "client": sign(overrides={"client_id": "other-client"}),
        "id-token": sign(headers={"typ": "JWT"}),
        "scope": sign(overrides={"scope": "flowpilot:read"}),
    }
    if failure == "network":
        outcome["error"] = IdentityUnavailable()
    else:
        outcome["token"] = tokens[failure]
    response = complete(client, state)
    assert response.status_code == (503 if failure == "network" else 400)
    assert_sign_in_csp(response, "'self'")
    assert client.cookies.get(COOKIE_NAME) is None and client.cookies.get(PENDING_COOKIE) is None
    client.cookies.set(PENDING_COOKIE, verifier, path=LOGIN_PATH)
    assert complete(client, state).status_code == 400 and len(calls) == 1
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM browser_sessions")).scalar_one() == 0
        assert (
            connection.execute(
                text("SELECT count(*) FROM login_transactions WHERE consumed_at IS NOT NULL")
            ).scalar_one()
            == 1
        )


@pytest.mark.postgres
def test_provider_denial_consumes_without_exchange(login_client):
    client, calls, _, _, engine = login_client
    state, _, _, _ = begin(client)
    raw = urlencode(
        {
            "state": state,
            "iss": "https://identity.example",
            "error": "access_denied",
            "error_description": "<untrusted>",
            "error_uri": "https://extension.example/ignored",
        }
    )
    response = client.post(
        LOGIN_PATH + "/complete",
        content=raw,
        headers={"Origin": ORIGIN, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 400 and "cancelled" in response.text
    assert "<untrusted>" not in response.text and calls == []
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM login_transactions WHERE consumed_at IS NOT NULL")
            ).scalar_one()
            == 1
        )


@pytest.mark.postgres
def test_completion_revalidates_origin_cookie_state_and_existing_session(login_client):
    client, calls, _, _, _ = login_client
    state, verifier, _, _ = begin(client)
    assert (
        client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False).status_code
        == 409
    )
    body = urlencode({"state": state, "iss": "https://identity.example", "code": "synthetic-code"})
    assert (
        client.post(
            LOGIN_PATH + "/complete",
            content=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ).status_code
        == 403
    )
    assert client.cookies.get(PENDING_COOKIE) == verifier
    assert complete(client, secrets.token_urlsafe(32)).status_code == 400
    client.cookies.set(PENDING_COOKIE, verifier, path=LOGIN_PATH)
    assert signed_in(complete(client, state))
    credential = client.cookies.get(COOKIE_NAME)
    assert (
        client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False).status_code
        == 409
    )
    client.cookies.set(PENDING_COOKIE, verifier, path=LOGIN_PATH)
    signed_in_already = complete(client, state)
    assert_recovery_page(
        signed_in_already,
        409,
        "Sign-in could not complete",
        '<a href="/api/v2/workspace">Open FlowPilot</a>',
    )
    assert client.cookies.get(COOKIE_NAME) == credential and len(calls) == 1


@pytest.mark.postgres
@pytest.mark.parametrize("kind", ["authorization", "cross-site"])
def test_login_posts_reject_bearer_credentials_and_cross_site_metadata(login_client, kind):
    client, calls, _, sign, engine = login_client
    headers = {"Origin": ORIGIN}
    headers.update(
        {"Authorization": f"Bearer {sign()}"}
        if kind == "authorization"
        else {"Sec-Fetch-Site": "cross-site"}
    )
    expected = 409 if kind == "authorization" else 403
    assert client.post(LOGIN_PATH, headers=headers, follow_redirects=False).status_code == expected
    state, _, _, _ = begin(client)
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    body = urlencode({"state": state, "iss": "https://identity.example", "code": "synthetic-code"})
    assert (
        client.post(LOGIN_PATH + "/complete", headers=headers, content=body).status_code == expected
    )
    assert calls == [] and client.cookies.get(COOKIE_NAME) is None
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM login_transactions WHERE consumed_at IS NOT NULL")
            ).scalar_one()
            == 0
        )


@pytest.mark.postgres
@pytest.mark.parametrize("kind", ["json", "oversize", "nonascii"])
def test_completion_rejects_invalid_form_before_consumption(login_client, kind):
    client, calls, _, _, engine = login_client
    begin(client)
    body = {"json": b"{}", "oversize": b"x" * 8193, "nonascii": b"\xff"}[kind]
    content_type = "application/json" if kind == "json" else "application/x-www-form-urlencoded"
    response = client.post(
        LOGIN_PATH + "/complete",
        content=body,
        headers={"Origin": ORIGIN, "Content-Type": content_type},
    )
    assert response.status_code == 400 and calls == []
    assert client.cookies.get(PENDING_COOKIE) is None
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM login_transactions WHERE consumed_at IS NOT NULL")
            ).scalar_one()
            == 0
        )


@pytest.mark.postgres
def test_login_start_limit_returns_busy_page_without_state(login_client, monkeypatch):
    client, calls, _, _, engine = login_client
    monkeypatch.setattr(login_transactions, "LOGIN_STARTS_PER_HOUR", 1)
    state, verifier, _, _ = begin(client)
    # A script can omit the pending cookie; the deployment-wide cap still applies.
    client.cookies.delete(PENDING_COOKIE, path=LOGIN_PATH)
    busy = client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert busy.status_code == 429
    assert busy.headers["content-type"].startswith("text/html")
    assert 3500 <= int(busy.headers["retry-after"]) <= 3600
    assert busy.headers["cache-control"] == "no-store"
    assert_sign_in_csp(busy, "'self'")
    assert "Sign-in is busy" in busy.text and "<form" not in busy.text
    assert "location" not in busy.headers and "set-cookie" not in busy.headers
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM login_transactions")).scalar_one() == 1
    # The sign-in that already started can still finish.
    client.cookies.set(PENDING_COOKIE, verifier, path=LOGIN_PATH)
    issued = complete(client, state)
    assert signed_in(issued)
    assert calls == [("synthetic-code", verifier)]
    assert client.get("/api/v2/session").status_code == 200


END_SESSION = "https://identity.example/oidc/logout"
LOGOUT_CONFIG = LoginConfig(
    CONFIG.client_id, CONFIG.authorization_url, CONFIG.token_url, END_SESSION
)


def test_end_session_configuration(token_tools, monkeypatch):
    _, verifier, _ = token_tools
    for name in ("CLIENT_ID", "AUTHORIZATION_URL", "TOKEN_URL", "END_SESSION_URL"):
        monkeypatch.delenv("FLOWPILOT_LOGIN_" + name, raising=False)
    monkeypatch.setenv("FLOWPILOT_LOGIN_END_SESSION_URL", END_SESSION)
    with pytest.raises(ValueError, match="before the end-session URL"):
        LoginConfig.from_environment()
    monkeypatch.setenv("FLOWPILOT_LOGIN_CLIENT_ID", CONFIG.client_id)
    monkeypatch.setenv("FLOWPILOT_LOGIN_AUTHORIZATION_URL", CONFIG.authorization_url)
    monkeypatch.setenv("FLOWPILOT_LOGIN_TOKEN_URL", CONFIG.token_url)
    assert LoginConfig.from_environment() == LOGOUT_CONFIG
    monkeypatch.setenv("FLOWPILOT_LOGIN_END_SESSION_URL", "")
    with pytest.raises(ValueError):
        LoginConfig.from_environment()
    monkeypatch.delenv("FLOWPILOT_LOGIN_END_SESSION_URL")
    assert LoginConfig.from_environment() == CONFIG
    assert CONFIG.end_session_url is None
    engine = create_engine("sqlite://")
    try:
        with pytest.raises(ValueError, match="share the configured issuer"):
            create_workspace_app(
                engine=engine,
                verifier=verifier,
                browser_origin=ORIGIN,
                login_config=LoginConfig(
                    CONFIG.client_id,
                    CONFIG.authorization_url,
                    CONFIG.token_url,
                    "https://other.example/oidc/logout",
                ),
            )
    finally:
        engine.dispose()


@pytest.fixture
def logout_client(pg, token_tools):
    _, verifier, sign = token_tools
    app = create_workspace_app(
        engine=pg[0],
        verifier=verifier,
        browser_origin=ORIGIN,
        login_config=LOGOUT_CONFIG,
        login_exchange=lambda code, verifier: sign("login-user"),
    )
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, pg[0]


def provider_logout_attribute(response):
    match = re.search(r'data-provider-logout="([^"]*)"', response.text)
    return None if match is None else html.unescape(match.group(1))


@pytest.mark.postgres
def test_workspace_shell_publishes_fixed_provider_logout(logout_client, login_client):
    client, _ = logout_client
    for path in (
        "/api/v2/workspace",
        "/api/v2/workspace?post_logout_redirect_uri=https://evil.example",
    ):
        response = client.get(path)
        assert response.status_code == 200
        url = urlsplit(provider_logout_attribute(response) or "")
        assert f"{url.scheme}://{url.netloc}{url.path}" == END_SESSION
        assert parse_qs(url.query, strict_parsing=True) == {
            "client_id": [CONFIG.client_id],
            "post_logout_redirect_uri": [ORIGIN + SIGNED_OUT_PATH],
        }
    assert provider_logout_attribute(login_client[0].get("/api/v2/workspace")) is None


@pytest.mark.postgres
def test_signed_out_page_is_static_and_accepts_provider_return(logout_client):
    client, engine = logout_client
    page = client.get(
        SIGNED_OUT_PATH + "?next=%3Cscript%3E", headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert page.status_code == 200 and "Signed out of FlowPilot" in page.text
    assert '<form method=post action="/api/v2/login">' in page.text
    assert "script" not in page.text and "next" not in page.text
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["referrer-policy"] == "strict-origin"
    assert_sign_in_csp(page, "'self' https://identity.example")
    assert client.get(SIGNED_OUT_PATH, headers={"Host": "evil.example"}).status_code == 400
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM login_transactions")).scalar_one() == 0


def audit_count(engine, operation):
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT count(*) FROM browser_session_audit WHERE operation = :op"),
            {"op": operation},
        ).scalar_one()


@pytest.mark.postgres
def test_logout_keeps_origin_and_csrf_with_provider_logout(logout_client):
    client, engine = logout_client
    state, _, _, _ = begin(client)
    assert signed_in(complete(client, state))
    csrf = client.get("/api/v2/session").json()["csrf_token"]
    assert (
        client.delete(
            "/api/v2/session", headers={"Origin": "http://evil.example", "X-CSRF-Token": csrf}
        ).status_code
        == 403
    )
    assert client.delete("/api/v2/session", headers={"Origin": ORIGIN}).status_code == 403
    assert client.get("/api/v2/session").status_code == 200
    assert audit_count(engine, "revoked") == 0
    assert (
        client.delete(
            "/api/v2/session", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}
        ).status_code
        == 204
    )
    assert audit_count(engine, "revoked") == 1


@pytest.mark.postgres
def test_expired_session_can_still_be_cleared_before_provider_logout(logout_client):
    client, engine = logout_client
    state, _, _, _ = begin(client)
    assert signed_in(complete(client, state))
    with engine.begin() as connection:
        connection.execute(text("UPDATE browser_sessions SET expires_at = 0"))
    assert client.get("/api/v2/session").status_code == 401
    cleared = client.delete("/api/v2/session", headers={"Origin": ORIGIN})
    assert cleared.status_code == 204
    assert client.cookies.get(COOKIE_NAME) is None
    assert audit_count(engine, "revoked") == 0


@pytest.mark.postgres
def test_login_completion_uses_configured_session_lifetime(pg, token_tools):
    _, verifier, sign = token_tools
    app = create_workspace_app(
        engine=pg[0],
        verifier=verifier,
        browser_origin=ORIGIN,
        login_config=CONFIG,
        login_exchange=lambda code, verifier: sign(
            "login-user", overrides={"exp": int(time.time()) + 60}
        ),
        session_hours=12,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        state, _, _, _ = begin(client)
        issued = complete(client, state)
        assert signed_in(issued)
        cookie = next(
            value for value in issued.headers.get_list("set-cookie") if COOKIE_NAME in value
        )
        max_age = int(cookie.split("Max-Age=")[1].split(";")[0])
        assert 43198 <= max_age <= 43200
        with pg[0].connect() as connection:
            stored = connection.execute(
                text("SELECT expires_at FROM browser_sessions")
            ).scalar_one()
        assert abs(stored - (int(time.time()) + 43200)) <= 2
        assert client.get("/api/v2/session").json()["expires_at"] == stored


def test_sign_in_pages_set_mobile_viewport_and_keep_csp(token_tools):
    _, verifier, _ = token_tools
    engine = create_engine("sqlite://")  # These pages read no data.
    try:
        app = create_workspace_app(
            engine=engine, verifier=verifier, browser_origin=ORIGIN, login_config=LOGOUT_CONFIG
        )
        with TestClient(app, base_url=ORIGIN) as client:
            for path in (LOGIN_PATH, SIGNED_OUT_PATH):
                page = client.get(path)
                assert page.status_code == 200
                assert (
                    '<meta name=viewport content="width=device-width, initial-scale=1">'
                    in page.text
                )
                assert_sign_in_csp(page, "'self' https://identity.example")
    finally:
        engine.dispose()


@pytest.mark.postgres
def test_unavailable_sign_in_storage_shows_the_unavailable_page(login_client, monkeypatch):
    client, calls, _, _, engine = login_client
    from flowpilot_api.login_transactions import LoginStorageUnavailable, LoginTransactions

    def unavailable(self):
        raise LoginStorageUnavailable

    monkeypatch.setattr(LoginTransactions, "begin", unavailable)
    page = client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert page.status_code == 503
    assert "Sign-in unavailable" in page.text and "location" not in page.headers
    assert page.headers["cache-control"] == "no-store"
    assert_sign_in_csp(page, "'self'")
    assert client.cookies.get(PENDING_COOKIE) is None and calls == []


def assert_recovery_page(response, status, heading, link):
    """A sign-in problem is a readable page with a fixed same-origin way forward (0104)."""
    assert response.status_code == status
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "strict-origin"
    assert_sign_in_csp(response, "'self'")
    assert f"<h1>{heading}</h1>" in response.text
    assert link in response.text
    assert "detail" not in response.text and "location" not in response.headers


@pytest.mark.postgres
def test_sign_in_conflicts_are_readable_pages(login_client):
    client, calls, _, _, _ = login_client
    state, verifier, _, _ = begin(client)
    pending = client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert_recovery_page(
        pending, 409, "Sign-in already in progress", '<a href="/api/v2/login">Sign in again</a>'
    )
    assert "5 minutes" in pending.text
    assert client.cookies.get(PENDING_COOKIE) == verifier
    assert signed_in(complete(client, state))
    already = client.post(LOGIN_PATH, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert_recovery_page(
        already, 409, "You're already signed in", '<a href="/api/v2/workspace">Open FlowPilot</a>'
    )
    assert len(calls) == 1


@pytest.mark.postgres
def test_failed_sign_in_pages_offer_a_way_forward_without_reflecting_input(login_client):
    client, _, _, _, _ = login_client
    state, _, _, _ = begin(client)
    marker = "<script>synthetic-marker</script>"
    body = {
        "state": state,
        "iss": "https://identity.example",
        "error": "access_denied",
        "error_description": marker,
    }
    cancelled = client.post(
        LOGIN_PATH + "/complete",
        content=urlencode(body),
        headers={"Origin": ORIGIN, "Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )
    assert_recovery_page(
        cancelled, 400, "Sign-in cancelled", '<a href="/api/v2/login">Sign in again</a>'
    )
    begin(client)
    failed = complete(client, "unknown-" + marker)
    assert_recovery_page(
        failed, 400, "Sign-in could not complete", '<a href="/api/v2/login">Sign in again</a>'
    )
    for page in (cancelled, failed):
        assert "synthetic-marker" not in page.text


@pytest.mark.postgres
def test_expired_callback_and_invalid_completion_offer_a_way_forward(login_client):
    """A callback after the 5-minute pending sign-in expired is not a dead end (#108 audit)."""
    client, _, _, _, _ = login_client
    state, _, _, _ = begin(client)
    client.cookies.delete(PENDING_COOKIE, path=LOGIN_PATH)
    query = urlencode({"state": state, "iss": "https://identity.example", "code": "synthetic"})
    expired = client.get(LOGIN_PATH + "/callback?" + query)
    assert_recovery_page(
        expired, 400, "Invalid sign-in callback", '<a href="/api/v2/login">Sign in again</a>'
    )
    assert "took too long" in expired.text and "synthetic" not in expired.text
    wrong_type = client.post(
        LOGIN_PATH + "/complete",
        content="state=x",
        headers={"Origin": ORIGIN, "Content-Type": "text/plain"},
        follow_redirects=False,
    )
    assert_recovery_page(
        wrong_type, 400, "Invalid sign-in request", '<a href="/api/v2/login">Sign in again</a>'
    )
