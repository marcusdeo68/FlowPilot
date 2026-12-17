"""The Anthropic adapter against a mock transport. No test here may open a socket."""

import json
import socket
import time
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
