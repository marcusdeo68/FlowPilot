"""The Anthropic adapter against a mock transport. No test here may open a socket."""

import json
import socket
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

    client = AnthropicModelClient(
        SETTINGS, http_client=httpx2.Client(transport=httpx2.MockTransport(record))
    )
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
    assert client.complete(request()).tool_calls
    assert len(seen) == 2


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


def test_refusal_and_truncation_pass_through_for_parse_reply():
    client, _ = client_with(lambda _: httpx2.Response(200, json=message([], stop_reason="refusal")))
    reply = client.complete(request())
    assert reply.stop_reason == "refusal" and reply.tool_calls == []
