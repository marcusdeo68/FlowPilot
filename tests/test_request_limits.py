"""Request body limits (0069): reject oversized bodies before the app buffers them."""

import asyncio
import json
import socket
import threading
import time
from uuid import uuid4

import pytest
import uvicorn
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from flowpilot_api.login import LOGIN_PATH, LoginConfig
from flowpilot_api.request_limits import (
    BODY_LIMITS,
    DEFAULT_BODY_LIMIT,
    MAX_BODY_LIMIT,
    TOO_LARGE,
    RequestBodyLimit,
    body_limit_for,
)
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import create_engine, text
from starlette.exceptions import HTTPException

MARK = "SYNTHETIC-SECRET-MARK"
FEEDBACK = "/api/v2/feedback"
ORIGIN = "https://app.flowpilot.example"
LOOPBACK = "http://127.0.0.1"
PROBE_HOST = "healthcheck.railway.app"
UPSTREAM = "flowpilot-test.up.railway.app"
RAILWAY_ORIGIN = f"https://{UPSTREAM}"
EMOJI = "\U0001f600"
LIMIT_BODY = {"detail": TOO_LARGE}


# Bare middleware ---------------------------------------------------------------


class Harness:
    """A scripted receive, a capturing send, and an inner app that reads everything."""

    def __init__(self, messages=()):
        self.messages = list(messages)
        self.receive_calls = 0
        self.app_calls = 0
        self.seen = b""
        self.sent = []

    async def receive(self):
        self.receive_calls += 1
        return self.messages.pop(0)

    async def send(self, message):
        self.sent.append(message)

    async def app(self, scope, receive, send):
        self.app_calls += 1
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            self.seen += message.get("body", b"")
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    def run(self, scope, app=None):
        middleware = RequestBodyLimit(app or self.app)
        asyncio.run(middleware(scope, self.receive, self.send))

    def status(self):
        return self.sent[0]["status"]


def http(path=FEEDBACK, method="POST", headers=()):
    return {"type": "http", "method": method, "path": path, "headers": list(headers)}


def declared(value):
    return (b"content-length", value if isinstance(value, bytes) else str(value).encode())


def chunks(*sizes):
    return [
        {"type": "http.request", "body": b"x" * size, "more_body": index < len(sizes) - 1}
        for index, size in enumerate(sizes)
    ]


def assert_pre_app_413(harness):
    assert harness.app_calls == 0 and harness.receive_calls == 0
    start, body = harness.sent
    assert start["status"] == 413
    assert (b"connection", b"close") in start["headers"]
    assert (b"content-type", b"application/json") in start["headers"]
    assert json.loads(body["body"]) == LIMIT_BODY


@pytest.mark.parametrize(
    ("path", "limit"),
    [
        (FEEDBACK, 32_768),
        (f"/api/v2/workspaces/{uuid4()}/work", 65_536),
        (f"/api/v2/workspaces/{uuid4()}/projects", DEFAULT_BODY_LIMIT),
        ("/not-a-route", DEFAULT_BODY_LIMIT),
    ],
)
def test_declared_length_over_limit_is_rejected_unread(path, limit):
    harness = Harness(chunks(limit + 1))
    harness.run(http(path, headers=[declared(limit + 1)]))
    assert_pre_app_413(harness)


def test_body_at_limit_is_accepted_and_one_byte_over_is_rejected():
    harness = Harness(chunks(16_384, 16_384))
    harness.run(http(headers=[declared(32_768)]))
    assert harness.status() == 200 and harness.seen == b"x" * 32_768
    over = Harness(chunks(32_769))
    over.run(http(headers=[declared(32_769)]))
    assert_pre_app_413(over)


def test_understated_length_is_counted_and_stops_reading():
    harness = Harness(chunks(32_768, 1, 5))
    errors = []

    async def stubborn(scope, receive, send):
        for _ in range(3):
            try:
                await receive()
            except HTTPException as exc:
                errors.append(exc)

    harness.run(http(headers=[declared(10)]), stubborn)
    assert [error.status_code for error in errors] == [413, 413]
    assert errors[0].detail == TOO_LARGE and errors[0].headers == {"Connection": "close"}
    assert harness.receive_calls == 2  # the 5-byte chunk is never read
    assert harness.sent == []


def test_overstated_length_is_rejected_from_the_declaration():
    harness = Harness(chunks(1))
    harness.run(http(headers=[declared(99_999)]))
    assert_pre_app_413(harness)


@pytest.mark.parametrize("sizes", [(32_768,), (32_767, 1), (16_384, 16_384, 0)])
def test_chunked_body_up_to_limit_passes(sizes):
    harness = Harness(chunks(*sizes))
    harness.run(http())
    assert harness.status() == 200 and len(harness.seen) == 32_768


@pytest.mark.parametrize("sizes", [(32_769,), (32_768, 1), (1,) * 5 + (32_764,)])
def test_chunked_body_over_limit_raises_at_the_crossing_chunk(sizes):
    harness = Harness(chunks(*sizes))
    with pytest.raises(HTTPException) as caught:
        harness.run(http())
    assert caught.value.status_code == 413
    assert harness.receive_calls == len(sizes) and harness.sent == []


@pytest.mark.parametrize(
    "headers",
    [
        [declared(b"abc")],
        [declared(b"-1")],
        [declared(b"+5")],
        [declared(b" 5")],
        [declared(b"5 ")],
        [declared(b"")],
        [declared(b"\xd9\xa1")],
        [declared(b"5"), declared(b"5")],
        [declared(b"40000"), declared(b"5")],
    ],
)
def test_malformed_or_duplicate_length_falls_back_to_counting(headers):
    small = Harness(chunks(5))
    small.run(http(headers=headers))
    assert small.status() == 200 and small.seen == b"x" * 5
    large = Harness(chunks(32_768, 1))
    with pytest.raises(HTTPException) as caught:
        large.run(http(headers=headers))
    assert caught.value.status_code == 413


def test_thirty_digit_length_is_rejected_without_error():
    harness = Harness(chunks(1))
    harness.run(http(headers=[declared(b"9" * 30)]))
    assert_pre_app_413(harness)


def test_disconnect_passes_through_uncounted():
    harness = Harness([*chunks(32_768)[:1], {"type": "http.disconnect"}])
    harness.messages[0]["more_body"] = True
    harness.run(http())
    assert harness.status() == 200 and len(harness.seen) == 32_768
    assert harness.receive_calls == 2


@pytest.mark.parametrize("kind", ["lifespan", "websocket"])
def test_other_scopes_pass_through_untouched(kind):
    calls = []

    async def app(scope, receive, send):
        calls.append((scope, receive, send))

    async def receive():
        raise AssertionError("not called")

    async def send(_):
        raise AssertionError("not called")

    scope = {"type": kind, "path": FEEDBACK, "headers": [declared(10**9)]}
    asyncio.run(RequestBodyLimit(app)(scope, receive, send))
    assert calls == [(scope, receive, send)]


def fill(template):
    return (
        template.replace("{workspace_id}", str(uuid4()))
        .replace("{work_id}", str(uuid4()))
        .replace("{note_id}", str(uuid4()))
    )


@pytest.mark.parametrize(("method", "template", "limit"), BODY_LIMITS)
def test_body_limit_for_matches_only_exact_routes(method, template, limit):
    path = fill(template)
    assert body_limit_for(method, path) == limit
    other = "PUT" if method != "PUT" else "POST"
    assert body_limit_for(other, path) == DEFAULT_BODY_LIMIT
    assert body_limit_for("GET", path) == DEFAULT_BODY_LIMIT
    assert body_limit_for(method.lower(), path) == DEFAULT_BODY_LIMIT
    assert body_limit_for(method, path + "/") == DEFAULT_BODY_LIMIT
    assert body_limit_for(method, path + "/extra") == DEFAULT_BODY_LIMIT
    assert body_limit_for(method, "/prefix" + path) == DEFAULT_BODY_LIMIT
    # The server decodes the path before routing, so an encoded literal segment
    # reaching the middleware is not the route the router would match either.
    assert path.startswith("/api/")
    assert body_limit_for(method, "/%61pi/" + path[5:]) == DEFAULT_BODY_LIMIT
    assert body_limit_for(method, path.replace("/v2/", "/v%32/")) == DEFAULT_BODY_LIMIT


def test_path_parameters_cannot_span_segments():
    assert body_limit_for("POST", "/api/v2/workspaces/a/b/notes") == DEFAULT_BODY_LIMIT
    assert body_limit_for("POST", "/api/v2/workspaces//notes") == DEFAULT_BODY_LIMIT
    assert body_limit_for("PATCH", "/api/v2/workspaces/a/notes/b/c") == DEFAULT_BODY_LIMIT


# Limit table -------------------------------------------------------------------


@pytest.fixture
def mounted_app(token_tools):
    _, verifier, _ = token_tools
    login = LoginConfig(
        "synthetic-client", "https://identity.example/authorize", "https://identity.example/token"
    )
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    try:
        yield create_workspace_app(
            engine=engine, verifier=verifier, browser_origin=LOOPBACK, login_config=login
        )
    finally:
        engine.dispose()


def mutating_routes(app):
    routes = set()
    for context in iter_route_contexts(app.routes):
        if isinstance(context.original_route, APIRoute):
            routes.update((method, context.path) for method in context.methods or ())
    return routes


def test_every_limit_names_a_mounted_route(mounted_app):
    routes = mutating_routes(mounted_app)
    for method, template, _ in BODY_LIMITS:
        assert (method, template) in routes
    assert len({(method, template) for method, template, _ in BODY_LIMITS}) == len(BODY_LIMITS)


def test_limits_stay_within_bounds():
    assert DEFAULT_BODY_LIMIT > 8192  # login/complete keeps its own 400 page below this
    for _, _, limit in BODY_LIMITS:
        assert DEFAULT_BODY_LIMIT <= limit <= MAX_BODY_LIMIT


def text_budget(schema, components):
    if "$ref" in schema:
        return text_budget(components[schema["$ref"].rsplit("/", 1)[1]], components)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return max(text_budget(option, components) for option in schema[key])
    if "allOf" in schema:
        return sum(text_budget(part, components) for part in schema["allOf"])
    if schema.get("type") == "array" or "items" in schema:
        raise AssertionError("An array body needs an explicit item cap in its limit")
    if schema.get("type") == "object" or "properties" in schema:
        assert "additionalProperties" not in schema or schema["additionalProperties"] is False
        return sum(text_budget(field, components) for field in schema["properties"].values())
    if schema.get("type") == "string":
        if "maxLength" in schema:
            return schema["maxLength"]
        if "enum" in schema:
            return max(len(value) for value in schema["enum"])
        if "const" in schema:
            return len(schema["const"])
        # Formatted values (dates, UUIDs) and patterns are short by construction.
        assert "format" in schema or "pattern" in schema, ("unbounded string", schema)
        return 100
    return 0


def test_every_valid_body_fits_its_route_in_worst_case_encoding(mounted_app):
    spec = mounted_app.openapi()
    components = spec.get("components", {}).get("schemas", {})
    checked = 0
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            for media in operation.get("requestBody", {}).get("content", {}).values():
                budget = 12 * text_budget(media["schema"], components) + 4096
                assert budget <= body_limit_for(method.upper(), fill(path)), (method, path)
                checked += 1
    assert checked >= len(BODY_LIMITS)


# App level (no database access) -----------------------------------------------


@pytest.fixture
def sqlite_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    yield engine
    engine.dispose()


def padded(limit, payload):
    body = json.dumps(payload).encode()
    assert len(body) <= limit
    return body + b" " * (limit - len(body))


def oversized(limit):
    return padded(limit + 1, {"message": MARK})


def assert_limit_response(response):
    assert response.status_code == 413
    assert response.json() == LIMIT_BODY
    assert response.headers["connection"] == "close"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert MARK not in response.text
    assert all(MARK not in value for value in response.headers.values())


ANONYMOUS_ROUTES = [
    (FEEDBACK, 32_768, {"message": MARK}, 401),
    ("/api/v2/workspaces/{w}/notes", 32_768, {"body": MARK}, 401),
    ("/api/v2/workspaces/{w}/projects", DEFAULT_BODY_LIMIT, {"name": MARK}, 401),
    ("/api/v2/not-a-route", DEFAULT_BODY_LIMIT, {"name": MARK}, 404),
]


@pytest.mark.parametrize(("template", "limit", "payload", "at_limit"), ANONYMOUS_ROUTES)
def test_anonymous_oversized_body_gets_413_before_authentication(
    token_tools, sqlite_engine, template, limit, payload, at_limit
):
    _, verifier, _ = token_tools
    app = create_workspace_app(engine=sqlite_engine, verifier=verifier)
    path = template.replace("{w}", str(uuid4()))
    json_type = {"Content-Type": "application/json"}
    with TestClient(app, base_url=LOOPBACK) as client:
        response = client.post(path, content=padded(limit + 1, payload), headers=json_type)
        assert_limit_response(response)
        accepted = client.post(path, content=padded(limit, payload), headers=json_type)
        assert accepted.status_code == at_limit
        assert MARK not in accepted.text


@pytest.mark.parametrize(
    ("template", "limit"),
    [(FEEDBACK, 32_768), ("/api/v2/workspaces/{w}/notes", 32_768)],
)
def test_chunked_oversized_body_gets_413_not_a_validation_error(
    token_tools, sqlite_engine, template, limit
):
    _, verifier, _ = token_tools
    app = create_workspace_app(engine=sqlite_engine, verifier=verifier)
    path = template.replace("{w}", str(uuid4()))
    body = oversized(limit)

    def stream():
        for start in range(0, len(body), 4096):
            yield body[start : start + 4096]

    with TestClient(app, base_url=LOOPBACK) as client:
        response = client.post(path, content=stream(), headers={"Content-Type": "application/json"})
    assert_limit_response(response)


def test_railway_ingress_rejections_win_over_body_limit(token_tools, sqlite_engine, monkeypatch):
    _, verifier, _ = token_tools
    monkeypatch.setenv("FLOWPILOT_RAILWAY_EDGE", "1")
    monkeypatch.setenv("FLOWPILOT_PROBE_HOST", PROBE_HOST)
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "")
    app = create_workspace_app(
        engine=sqlite_engine, verifier=verifier, hosted=True, browser_origin=RAILWAY_ORIGIN
    )
    body = oversized(32_768)
    https = {"X-Forwarded-Proto": "https", "Content-Type": "application/json"}
    with TestClient(app, base_url=f"http://{UPSTREAM}") as client:
        assert client.post(
            FEEDBACK, content=body, headers={**https, "Host": "wrong.example"}
        ).json() == {"detail": "Not found"}
        missing = client.post(FEEDBACK, content=body, headers={"Content-Type": "application/json"})
        assert missing.status_code == 404
        assert_limit_response(client.post(FEEDBACK, content=body, headers=https))
        assert client.post(FEEDBACK, content=padded(32_768, {}), headers=https).status_code == 401


def test_hosted_host_check_wins_over_body_limit(token_tools, sqlite_engine):
    _, verifier, _ = token_tools
    app = create_workspace_app(
        engine=sqlite_engine, verifier=verifier, hosted=True, browser_origin=ORIGIN
    )
    body = oversized(32_768)
    json_type = {"Content-Type": "application/json"}
    with TestClient(app, base_url=ORIGIN) as client:
        wrong = client.post(FEEDBACK, content=body, headers={**json_type, "Host": "wrong.example"})
        assert wrong.status_code == 400
        assert wrong.json() == {"detail": "Configured HTTPS host required"}
        assert_limit_response(client.post(FEEDBACK, content=body, headers=json_type))


def test_loopback_trusted_host_wins_over_body_limit(token_tools, sqlite_engine):
    _, verifier, _ = token_tools
    app = create_workspace_app(engine=sqlite_engine, verifier=verifier)
    with TestClient(app, base_url="http://evil.example") as client:
        response = client.post(FEEDBACK, content=oversized(32_768))
    assert response.status_code == 400 and response.text == "Invalid host header"


def test_login_completion_keeps_its_page_and_gets_413_above_default(token_tools, sqlite_engine):
    _, verifier, _ = token_tools
    origin = LOOPBACK
    login = LoginConfig(
        "synthetic-client", "https://identity.example/authorize", "https://identity.example/token"
    )
    app = create_workspace_app(
        engine=sqlite_engine, verifier=verifier, browser_origin=origin, login_config=login
    )
    form = {"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"}
    with TestClient(app, base_url=origin) as client:
        page = client.post(LOGIN_PATH + "/complete", content=b"x" * 8193, headers=form)
        assert page.status_code == 400 and page.headers["content-type"].startswith("text/html")
        top = client.post(LOGIN_PATH + "/complete", content=b"x" * 16_384, headers=form)
        assert top.status_code == 400 and top.headers["content-type"].startswith("text/html")
        response = client.post(LOGIN_PATH + "/complete", content=b"x" * 16_385, headers=form)
    assert_limit_response(response)


# Real server -------------------------------------------------------------------


@pytest.fixture(params=["h11", "httptools"])
def railway_server(request, token_tools, sqlite_engine, monkeypatch):
    _, verifier, _ = token_tools
    monkeypatch.setenv("FLOWPILOT_RAILWAY_EDGE", "1")
    monkeypatch.setenv("FLOWPILOT_PROBE_HOST", PROBE_HOST)
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "")
    app = create_workspace_app(
        engine=sqlite_engine, verifier=verifier, hosted=True, browser_origin=RAILWAY_ORIGIN
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, http=request.param, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                pytest.fail("Loopback test server failed to start")
            time.sleep(0.02)
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive(), "Test server did not shut down"


def raw_exchange(port, request):
    """Send raw bytes and read until the server closes; a timeout means no EOF."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        connection.sendall(request)
        data = b""
        while chunk := connection.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    return head.lower().split(b"\r\n"), body


def request_head(path, *headers):
    lines = [f"POST {path} HTTP/1.1", f"Host: {UPSTREAM}", "X-Forwarded-Proto: https", *headers]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


def chunked(body, size=1024):
    encoded = b"".join(
        b"%x\r\n" % len(body[start : start + size]) + body[start : start + size] + b"\r\n"
        for start in range(0, len(body), size)
    )
    return encoded + b"0\r\n\r\n"


def test_server_rejects_declared_length_without_100_continue(railway_server):
    head, body = raw_exchange(
        railway_server,
        request_head(
            FEEDBACK,
            "Content-Type: application/json",
            "Content-Length: 70000",
            "Expect: 100-continue",
        ),
    )
    assert head[0].startswith(b"http/1.1 413")  # no interim 100 Continue came first
    assert b"connection: close" in head
    assert b"cache-control: no-store" in head
    assert json.loads(body) == LIMIT_BODY


def test_server_stops_chunked_body_over_limit(railway_server):
    path = f"/api/v2/workspaces/{uuid4()}/projects"
    head, body = raw_exchange(
        railway_server,
        request_head(path, "Content-Type: application/json", "Transfer-Encoding: chunked")
        + chunked(MARK.encode() * 1100),
    )
    assert head[0].startswith(b"http/1.1 413")
    assert b"connection: close" in head
    assert json.loads(body) == LIMIT_BODY


def test_server_accepts_chunked_body_at_limit(railway_server):
    path = f"/api/v2/workspaces/{uuid4()}/projects"
    head, _ = raw_exchange(
        railway_server,
        request_head(
            path,
            "Content-Type: application/json",
            "Transfer-Encoding: chunked",
            "Connection: close",
        )
        + chunked(padded(DEFAULT_BODY_LIMIT, {"name": "Synthetic"})),
    )
    assert head[0].startswith(b"http/1.1 401")


# PostgreSQL: worst-case valid bodies fit -----------------------------------------


def bearer(sign, subject):
    return {"Authorization": "Bearer " + sign(subject)}


def event_schedule():
    return {
        "time_zone": "America/New_York",
        "starts_at": "2030-06-14T09:00",
        "ends_at": "2030-06-14T10:00",
    }


def send_worst_case(client, method, path, headers, payload):
    body = json.dumps(payload).encode()
    limit = body_limit_for(method, path)
    assert DEFAULT_BODY_LIMIT < len(body) <= limit
    response = client.request(
        method, path, content=body, headers={**headers, "Content-Type": "application/json"}
    )
    assert response.status_code in (200, 201), response.text[:200]
    return response.json()


@pytest.mark.postgres
def test_worst_case_valid_bodies_are_accepted(workspace_client):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    member = bearer(sign, "member")
    title, description = EMOJI * 200, EMOJI * 4000

    task = send_worst_case(
        client,
        "POST",
        base + "/work",
        member,
        {"item": {"kind": "task", "title": title, "description": description}},
    )
    assert (task["data"]["title"], task["data"]["description"]) == (title, description)
    edited = send_worst_case(
        client,
        "PATCH",
        f"{base}/work/{task['id']}/task-details",
        member,
        {
            "details": {"title": title[1:] + "a", "description": description, "due_date": None},
            "expected_version": task["version"],
        },
    )
    assert edited["data"]["title"] == title[1:] + "a"

    event = send_worst_case(
        client,
        "POST",
        base + "/work-events",
        member,
        {"title": title, "description": description, "schedule": event_schedule()},
    )
    assert (event["data"]["title"], event["data"]["description"]) == (title, description)
    changed = send_worst_case(
        client,
        "PATCH",
        f"{base}/work/{event['id']}/event-details",
        member,
        {
            "details": {"title": title, "description": description[1:] + "b"},
            "schedule": event_schedule(),
            "expected_version": event["version"],
        },
    )
    assert changed["data"]["description"] == description[1:] + "b"

    source = {"reference": EMOJI * 300, "summary": EMOJI * 500, "excerpt": EMOJI * 2000}
    created = send_worst_case(client, "POST", base + "/sources", member, source)
    assert client.get(f"{base}/sources/{created['id']}", headers=member).json() == source

    note = send_worst_case(client, "POST", base + "/notes", member, {"body": EMOJI * 2000})
    assert note["body"] == EMOJI * 2000
    revised = send_worst_case(
        client,
        "PATCH",
        f"{base}/notes/{note['id']}",
        member,
        {"body": "a" + EMOJI * 1999, "expected_version": note["version"]},
    )
    assert revised["body"] == "a" + EMOJI * 1999

    feedback = send_worst_case(
        client,
        "POST",
        FEEDBACK,
        member,
        {"category": "other", "message": EMOJI * 2000, "screen": "notes"},
    )
    assert feedback["message"] == EMOJI * 2000


def count(engine, table):
    with engine.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


@pytest.mark.postgres
def test_padded_bodies_at_limit_succeed_and_one_byte_over_writes_nothing(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member = {**bearer(sign, "member"), "Content-Type": "application/json"}
    owner = {**bearer(sign, "owner"), "Content-Type": "application/json"}
    cases = [
        (base + "/work", member, {"item": {"kind": "task", "title": "Padded"}}, "work_items"),
        (
            base + "/sources",
            member,
            {"reference": "r", "summary": "s", "excerpt": "e"},
            "source_items",
        ),
        (base + "/notes", member, {"body": "Padded note"}, "notes"),
        (FEEDBACK, member, {"message": "Padded feedback"}, "pilot_feedback"),
        (base + "/projects", owner, {"name": "Padded"}, "workspace_projects"),
    ]
    for path, headers, payload, table in cases:
        limit = body_limit_for("POST", path)
        before = count(engine, table)
        assert client.post(path, content=padded(limit, payload), headers=headers).status_code == 201
        assert count(engine, table) == before + 1
        assert_limit_response(
            client.post(path, content=padded(limit + 1, payload), headers=headers)
        )
        assert count(engine, table) == before + 1
    assert body_limit_for("POST", base + "/projects") == DEFAULT_BODY_LIMIT
