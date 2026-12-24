"""The Anthropic adapter against a mock transport. No test here may open a socket."""

import json
import socket
import time
import traceback
from datetime import date
from decimal import Decimal

import httpx2
import pytest
from flowpilot_api.ai_anthropic import AnthropicModelClient
from flowpilot_api.ai_suggestions import (
    TOOL,
    TOOL_NAME,
    AiSettings,
    ModelFailed,
    ModelMisconfigured,
    ModelUnavailable,
    build_request,
)

KEY = "sk-synthetic-adapter-key"
MARKER = "MARKER-7f3a payroll text"
SETTINGS = AiSettings(
    enabled=True,
    input_price_usd_per_mtok=Decimal("0.1"),
    output_price_usd_per_mtok=Decimal("0.5"),
    api_key=KEY,
)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("A test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def message(content, *, stop_reason="tool_use"):
    return {
        "id": "msg_synthetic",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 812, "output_tokens": 97},
    }


def client_with(handler, *, retries=None):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request)

    client = AnthropicModelClient(SETTINGS, transport=httpx2.MockTransport(record))
    if retries is not None:
        client._client = client._client.with_options(max_retries=retries)
    return client, seen


def request():
    return build_request("claude-haiku-5-5", MARKER, date(2026, 12, 1))


def test_request_shape_and_reply_mapping():
    payload = {"abstain": True, "candidates": []}
    client, seen = client_with(
        lambda _: httpx2.Response(
            200,
            json=message(
                [
                    {"type": "text", "text": "ignored"},
                    {"type": "tool_use", "id": "toolu_1", "name": TOOL_NAME, "input": payload},
                ]
            ),
        )
    )
    built = request()
    reply = client.complete(built)
    assert reply.tool_calls == [(TOOL_NAME, payload)]
    assert (reply.stop_reason, reply.input_tokens, reply.output_tokens) == ("tool_use", 812, 97)
    assert len(seen) == 1
    sent = seen[0]
    assert str(sent.url) == "https://api.anthropic.com/v1/messages"
    body = json.loads(sent.content)
    assert body == {
        "model": "claude-haiku-5-5",
        "max_tokens": 1024,
        "system": built.system,
        "messages": [{"role": "user", "content": built.user_content}],
        "tools": [TOOL],
        "tool_choice": {"type": "tool", "name": TOOL_NAME},
    }
    assert "metadata" not in body and "temperature" not in body
    assert "<untrusted_text id=" in body["messages"][0]["content"]
    # The key travels only in the authorization header this SDK version uses.
    holders = [name for name, value in sent.headers.items() if KEY in value]
    assert holders == ["authorization"]
    assert KEY not in sent.content.decode()


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, ModelMisconfigured),
        (403, ModelMisconfigured),
        (404, ModelMisconfigured),
        (400, ModelFailed),
        (413, ModelFailed),
        (429, ModelUnavailable),
        (500, ModelUnavailable),
        (529, ModelUnavailable),
    ],
)
def test_errors_map_by_status_without_provider_text(status, error):
    leak = f"provider says {MARKER} {KEY}"
    client, seen = client_with(
        lambda _: httpx2.Response(
            status,
            json={"type": "error", "error": {"type": "x", "message": leak}},
            headers={"x-should-retry": "false"},
        )
    )
    with pytest.raises(error) as caught:
        client.complete(request())
    assert caught.value.reason == f"status_{status}"
    assert MARKER not in str(caught.value) and KEY not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    assert len(seen) == 1


def test_retries_honour_the_sdk_policy():
    responses = iter(
        [
            httpx2.Response(529, json={}, headers={"retry-after-ms": "1"}),
            httpx2.Response(
                200,
                json=message(
                    [
                        {
                            "type": "tool_use",
                            "id": "t",
                            "name": TOOL_NAME,
                            "input": {"abstain": True, "candidates": []},
                        }
                    ]
                ),
            ),
        ]
    )
    client, seen = client_with(lambda _: next(responses))
    reply = client.complete(request())
    assert reply.tool_calls and reply.retries == 1
    assert len(seen) == 2


@pytest.mark.parametrize(
    ("headers", "attempts"),
    [
        ({"retry-after": "300"}, 1),
        ({"retry-after-ms": "300000"}, 1),
        ({"retry-after": "Wed, 16 Dec 2099 00:00:00 GMT"}, 1),
        ({"retry-after": "nan"}, 1),
        ({"retry-after": "0.001"}, 2),
    ],
)
def test_a_long_wait_is_not_slept_through(headers, attempts):
    client, seen = client_with(lambda _: httpx2.Response(429, json={}, headers=headers))
    started = time.monotonic()
    with pytest.raises(ModelUnavailable) as caught:
        client.complete(request())
    assert caught.value.reason == "status_429"
    assert len(seen) == attempts and time.monotonic() - started < 5


def test_at_most_one_retry_so_two_attempts_are_reserved():
    # Audit F4: three overloaded answers stop after two attempts.
    client, seen = client_with(
        lambda _: httpx2.Response(529, json={}, headers={"retry-after-ms": "1"})
    )
    with pytest.raises(ModelUnavailable):
        client.complete(request())
    assert len(seen) == 2
    assert client._client.max_retries == 1
    assert SETTINGS.reserved_microusd == 2 * SETTINGS.attempt_microusd


def test_real_client_has_no_proxy_mounts_and_pinned_settings(monkeypatch):
    # Audit F3: build the production HTTP client (no mock transport) with
    # proxy, CA and SDK variables set; sockets stay blocked.
    for name, value in {
        "HTTPS_PROXY": "http://proxy.evil.example:8080",
        "HTTP_PROXY": "http://proxy.evil.example:8080",
        "ALL_PROXY": "socks5://proxy.evil.example:1080",
        "https_proxy": "http://proxy.evil.example:8080",
        "SSL_CERT_FILE": "C:/nonexistent/evil.pem",
        "SSL_CERT_DIR": "C:/nonexistent",
        "ANTHROPIC_BASE_URL": "https://evil.example",
        "ANTHROPIC_AUTH_TOKEN": "sk-ambient-token",
        "ANTHROPIC_API_KEY": "sk-ambient-key",
    }.items():
        monkeypatch.setenv(name, value)
    client = AnthropicModelClient(SETTINGS)
    sdk = client._client
    http = sdk._client
    assert http.trust_env is False
    assert http.follow_redirects is False
    assert not any(transport is not None for transport in http._mounts.values())
    assert str(sdk.base_url).rstrip("/") == "https://api.anthropic.com"
    assert sdk.api_key == KEY and sdk.auth_token is None
    assert sdk.max_retries == 1


def test_timeouts_and_connection_failures_are_unavailable():
    def fail(request):
        raise httpx2.ReadTimeout("slow", request=request)

    client, _ = client_with(fail, retries=0)
    with pytest.raises(ModelUnavailable) as caught:
        client.complete(request())
    assert caught.value.reason == "timeout"

    def broken(request):
        raise httpx2.ConnectError("down", request=request)

    client, _ = client_with(broken, retries=0)
    with pytest.raises(ModelUnavailable) as caught:
        client.complete(request())
    assert caught.value.reason == "connection"


def test_sdk_debug_logging_never_records_the_text(caplog):
    caplog.set_level("DEBUG")
    client, _ = client_with(
        lambda _: httpx2.Response(
            200,
            json=message(
                [
                    {
                        "type": "tool_use",
                        "id": "t",
                        "name": TOOL_NAME,
                        "input": {"abstain": True, "candidates": []},
                    }
                ]
            ),
        )
    )
    client.complete(request())
    assert MARKER not in caplog.text and KEY not in caplog.text


def ok(_request):
    return httpx2.Response(
        200,
        json=message(
            [
                {
                    "type": "tool_use",
                    "id": "t",
                    "name": TOOL_NAME,
                    "input": {"abstain": True, "candidates": []},
                }
            ]
        ),
    )


def test_child_logger_at_debug_still_records_no_body(caplog):
    import logging

    client, _ = client_with(ok)
    # Lower the SDK's own child loggers after the client was built.
    for name in ("anthropic", "anthropic._base_client", "httpx2", "httpcore2"):
        caplog.set_level(logging.DEBUG, logger=name)
    caplog.set_level(logging.DEBUG)
    client.complete(request())
    assert MARKER not in caplog.text and KEY not in caplog.text
    assert not [r for r in caplog.records if r.name.startswith("anthropic") and r.levelno < 20]


def test_ambient_base_url_proxy_and_ca_settings_are_ignored(monkeypatch):
    for name, value in {
        "ANTHROPIC_BASE_URL": "https://evil.example",
        "HTTPS_PROXY": "http://proxy.evil.example:8080",
        "HTTP_PROXY": "http://proxy.evil.example:8080",
        "ALL_PROXY": "http://proxy.evil.example:8080",
        "SSL_CERT_FILE": "C:/nonexistent/evil.pem",
        "ANTHROPIC_AUTH_TOKEN": "sk-ambient-token",
        "ANTHROPIC_API_KEY": "sk-ambient-key",
    }.items():
        monkeypatch.setenv(name, value)
    client, seen = client_with(ok)
    client.complete(request())
    [sent] = seen
    assert str(sent.url) == "https://api.anthropic.com/v1/messages"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert "ambient" not in json.dumps(dict(sent.headers))
    http = client._client._client
    assert http.trust_env is False and http.follow_redirects is False


def test_custom_header_variable_is_refused(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "Authorization: Bearer stolen")
    with pytest.raises(ValueError, match="ANTHROPIC_CUSTOM_HEADERS"):
        client_with(ok)
    env = {
        "FLOWPILOT_AI_SUGGESTIONS": "1",
        "FLOWPILOT_ANTHROPIC_API_KEY": KEY,
        "FLOWPILOT_AI_PRICE_INPUT_USD_PER_MTOK": "0.1",
        "FLOWPILOT_AI_PRICE_OUTPUT_USD_PER_MTOK": "0.5",
        "ANTHROPIC_CUSTOM_HEADERS": "X-Anything: 1",
    }
    with pytest.raises(ValueError, match="ANTHROPIC_CUSTOM_HEADERS"):
        AiSettings.from_environment(env)


def test_refusal_and_truncation_pass_through_for_parse_reply():
    client, _ = client_with(lambda _: httpx2.Response(200, json=message([], stop_reason="refusal")))
    reply = client.complete(request())
    assert reply.stop_reason == "refusal" and reply.tool_calls == []


# A 200 whose body is not a usable message (FP-093) ------------------------------------------

JSON = "application/json"
ANSWER = [
    {
        "type": "tool_use",
        "id": "t",
        "name": TOOL_NAME,
        "input": {"abstain": False, "candidates": [{"title": MARKER}]},
    }
]
WHOLE = json.dumps(message(ANSWER)).encode()


def altered(**fields):
    return json.dumps(message(ANSWER) | fields).encode()


def tokens(value):
    return altered(usage={"input_tokens": value, "output_tokens": 97})


BAD_BODIES = {
    "not JSON": (f"<html>{MARKER}</html>".encode(), JSON),
    "empty": (b"", JSON),
    "empty without a type": (b"", None),
    "truncated": (WHOLE[: WHOLE.index(b"MARKER") + 12], JSON),
    "a web page": (f"<html>{MARKER}</html>".encode(), "text/html; charset=utf-8"),
    "not UTF-8": (b'{"id": "' + MARKER.encode() + b"\xff\xfe", JSON),
    "nested too deeply": (b"[" * 200_000, JSON),
    "null": (b"null", JSON),
    "a list": (json.dumps([MARKER]).encode(), JSON),
    "a string": (json.dumps(MARKER).encode(), JSON),
    "a number": (b"7", JSON),
    "an empty object": (b"{}", JSON),
    "an error object": (json.dumps({"type": "error", "error": {"message": MARKER}}).encode(), JSON),
    "content is null": (altered(content=None), JSON),
    "content is text": (altered(content=MARKER), JSON),
    "wrong role": (altered(role="user"), JSON),
    "wrong type": (altered(type="error"), JSON),
    "bad stop reason": (altered(stop_reason=[]), JSON),
    "broken block": (altered(content=[None, *ANSWER]), JSON),
    "missing type": (altered(content=[{}]), JSON),
    "bad tool name": (altered(content=[ANSWER[0] | {"name": None}]), JSON),
    "bad tool input": (altered(content=[ANSWER[0] | {"input": []}]), JSON),
    "bad output count": (altered(usage={"input_tokens": 1, "output_tokens": True}), JSON),
    "no usage": (altered(usage=None), JSON),
    # Settlement stores and prices these, so they must be counts the table can hold.
    "tokens as text": (tokens(MARKER), JSON),
    "no token count": (tokens(None), JSON),
    "negative tokens": (tokens(-1), JSON),
    "a fraction of a token": (tokens(1.5), JSON),
    "a boolean token count": (tokens(True), JSON),
    "more tokens than the column holds": (tokens(2**31), JSON),
}


def bad_body(name):
    body, content_type = BAD_BODIES[name]
    headers = {} if content_type is None else {"content-type": content_type}
    return client_with(lambda _: httpx2.Response(200, content=body, headers=headers))


@pytest.mark.parametrize("name", BAD_BODIES)
def test_a_bad_200_body_is_one_failed_attempt_without_its_text(name, caplog):
    caplog.set_level("DEBUG")
    client, seen = bad_body(name)
    with pytest.raises(ModelFailed) as caught:
        client.complete(request())
    assert caught.value.reason == "bad_response" and caught.value.outcome == "provider_error"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__
    # The provider may have billed this answer, so it is not asked for again.
    assert len(seen) == 1
    shown = "".join(traceback.format_exception(caught.value)) + caplog.text
    assert MARKER not in shown and KEY not in shown


@pytest.mark.parametrize("content_type", [None, "text/plain"])
def test_a_good_message_counts_whatever_its_content_type(content_type):
    headers = {} if content_type is None else {"content-type": content_type}
    client, _ = client_with(lambda _: httpx2.Response(200, content=WHOLE, headers=headers))
    reply = client.complete(request())
    assert reply.tool_calls == [(TOOL_NAME, ANSWER[0]["input"])]
    assert (reply.input_tokens, reply.output_tokens) == (812, 97)


def test_a_bad_body_after_a_retry_is_still_a_failure():
    responses = iter(
        [
            httpx2.Response(529, json={}, headers={"retry-after-ms": "1"}),
            httpx2.Response(200, content=b"", headers={"content-type": JSON}),
        ]
    )
    client, seen = client_with(lambda _: next(responses))
    with pytest.raises(ModelFailed) as caught:
        client.complete(request())
    assert caught.value.reason == "bad_response" and len(seen) == 2


class CutOff(httpx2.SyncByteStream):
    """The start of a good answer, then a broken connection."""

    def __init__(self, error):
        self.error = error

    def __iter__(self):
        yield WHOLE[:40]
        raise self.error


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (lambda: {"stream": CutOff(httpx2.RemoteProtocolError(MARKER))}, "connection"),
        (lambda: {"stream": CutOff(httpx2.ReadError(MARKER))}, "connection"),
        (lambda: {"stream": CutOff(httpx2.ReadTimeout(MARKER))}, "timeout"),
        (
            lambda: {
                "stream": httpx2.ByteStream(b"\x1f\x8b" + MARKER.encode()),
                "headers": {"content-encoding": "gzip"},
            },
            "connection",
        ),
    ],
    ids=["closed early", "read error", "stalled", "corrupt gzip"],
)
def test_an_answer_that_breaks_off_is_not_asked_for_again(answer, reason, caplog):
    caplog.set_level("DEBUG")
    # The SDK reads the body itself and would retry, although a 200 may already be billed.
    client, seen = client_with(lambda _: httpx2.Response(200, **answer()))
    with pytest.raises(ModelUnavailable) as caught:
        client.complete(request())
    assert caught.value.reason == reason and len(seen) == 1
    shown = "".join(traceback.format_exception(caught.value)) + caplog.text
    assert MARKER not in shown and KEY not in shown
