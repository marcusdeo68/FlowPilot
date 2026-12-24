"""Anthropic Messages API adapter for task suggestions.

Imported only when FLOWPILOT_AI_SUGGESTIONS=1. Errors are mapped by status or
exception type to fixed labels; SDK and provider messages are never copied,
because they can echo request content.

The adapter ignores ambient configuration: it passes the base URL and key
explicitly, refuses ANTHROPIC_CUSTOM_HEADERS, and builds its own HTTP client
with ``trust_env=False`` so proxy and CA-bundle variables cannot reroute or
intercept the request.
"""

import logging
import os
from typing import Any

from flowpilot_api.ai_suggestions import (
    MODEL_ATTEMPTS,
    AiSettings,
    ModelFailed,
    ModelMisconfigured,
    ModelReply,
    ModelRequest,
    ModelUnavailable,
)

API_URL = "https://api.anthropic.com"
TIMEOUT_SECONDS = 20.0
# One retry at most: each attempt can be billed, and the reservation covers
# MODEL_ATTEMPTS attempts.
MAX_RETRIES = MODEL_ATTEMPTS - 1
MAX_RETRY_WAIT_SECONDS = 10.0
_SDK_LOGGERS = ("anthropic", "httpx2", "httpcore2")


class _DropBelowInfo(logging.Filter):
    """SDK debug records include request bodies, which hold the pasted text."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.INFO


_FILTER = _DropBelowInfo()


def _silence_sdk_debug() -> None:
    # A filter on a logger applies only to records created on that logger, so it
    # goes on every SDK logger, including children such as anthropic._base_client.
    # It drops debug records even if someone later lowers a child's level.
    names = [
        name
        for name in list(logging.root.manager.loggerDict)
        if any(name == root or name.startswith(root + ".") for root in _SDK_LOGGERS)
    ]
    for name in {*names, *_SDK_LOGGERS}:
        logger = logging.getLogger(name)
        if _FILTER not in logger.filters:
            logger.addFilter(_FILTER)
        if logger.level and logger.level < logging.INFO:
            logger.setLevel(logging.INFO)


def _limit_retries(response: Any) -> None:
    """Stop the SDK from retrying after a success, or when the provider asks for a long wait.

    A 200 may already be billed. If its body then breaks off, the SDK would ask again.
    For a long wait, the SDK would sleep as long as it is told while a person waits.
    """
    headers = response.headers
    if response.is_success:
        headers["x-should-retry"] = "false"
    for name, scale in (("retry-after-ms", 1000), ("retry-after", 1)):
        value = headers.get(name)
        if value is None:
            continue
        try:
            short = 0 <= float(value) / scale <= MAX_RETRY_WAIT_SECONDS
        except ValueError:  # A date, or nonsense.
            short = False
        if not short:
            headers["x-should-retry"] = "false"


class AnthropicModelClient:
    def __init__(self, settings: AiSettings, *, transport: Any = None):
        if "ANTHROPIC_CUSTOM_HEADERS" in os.environ:
            raise ValueError("Unset ANTHROPIC_CUSTOM_HEADERS; FlowPilot sends fixed headers only")
        import anthropic

        _silence_sdk_debug()
        options: dict[str, Any] = {
            "trust_env": False,  # No HTTP(S)_PROXY, ALL_PROXY, SSL_CERT_FILE or netrc.
            "follow_redirects": False,
            "timeout": TIMEOUT_SECONDS,
            "event_hooks": {"response": [_limit_retries]},
        }
        if transport is not None:  # Tests pass httpx2.MockTransport; nothing else does.
            options["transport"] = transport
        self._sdk = anthropic
        self._client = anthropic.Anthropic(
            api_key=settings.api_key,
            base_url=API_URL,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,  # The SDK honours a short Retry-After.
            http_client=anthropic.DefaultHttpxClient(**options),
            open_telemetry=False,
        )
        _silence_sdk_debug()  # Loggers the client created while starting.

    def complete(self, request: ModelRequest) -> ModelReply:
        sdk = self._sdk
        try:
            raw = self._client.messages.with_raw_response.create(
                model=request.model,
                max_tokens=request.max_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user_content}],
                tools=[request.tool],  # type: ignore[list-item]
                tool_choice={"type": "tool", "name": request.tool["name"]},
            )
        except sdk.APITimeoutError:
            raise ModelUnavailable("timeout") from None
        except sdk.APIConnectionError:
            raise ModelUnavailable("connection") from None
        except sdk.APIStatusError as exc:
            status = exc.status_code
            if status in (401, 403, 404):
                raise ModelMisconfigured(f"status_{status}") from None
            if status == 429 or status >= 500:
                raise ModelUnavailable(f"status_{status}") from None
            raise ModelFailed(f"status_{status}") from None
        except sdk.AnthropicError:
            raise ModelFailed("sdk_error") from None
        # Read the original JSON before SDK coercion can turn invalid counts
        # into billable integers. A response may already have been billed.
        try:
            return _model_reply(raw.json(), raw.retries_taken)
        except (ValueError, RecursionError):
            raise ModelFailed("bad_response") from None


def _token_count(value: object) -> int:
    # PostgreSQL integer columns. bool is a subclass of int.
    if type(value) is not int or not 0 <= value < 2**31:
        raise ValueError
    return value


def _model_reply(body: object, retries: int) -> ModelReply:
    if (
        not isinstance(body, dict)
        or body.get("type") != "message"
        or body.get("role") != "assistant"
    ):
        raise ValueError
    content = body.get("content")
    usage = body.get("usage")
    stop = body.get("stop_reason")
    if not isinstance(content, list) or not isinstance(usage, dict):
        raise ValueError
    if stop is not None and not isinstance(stop, str):
        raise ValueError

    calls: list[tuple[str, Any]] = []
    for block in content:
        if not isinstance(block, dict) or not isinstance(block.get("type"), str):
            raise ValueError
        if block["type"] == "tool_use":
            name, payload = block.get("name"), block.get("input")
            if not isinstance(name, str) or not isinstance(payload, dict):
                raise ValueError
            calls.append((name, payload))
    return ModelReply(
        tool_calls=calls,
        stop_reason=stop,
        input_tokens=_token_count(usage.get("input_tokens")),
        output_tokens=_token_count(usage.get("output_tokens")),
        retries=retries,
    )
