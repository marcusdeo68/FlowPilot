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
        }
        if transport is not None:  # Tests pass httpx2.MockTransport; nothing else does.
            options["transport"] = transport
        self._sdk = anthropic
        self._client = anthropic.Anthropic(
            api_key=settings.api_key,
            base_url=API_URL,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,  # The SDK's backoff honours Retry-After.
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
            message = raw.parse()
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
        calls = [(block.name, block.input) for block in message.content if block.type == "tool_use"]
        return ModelReply(
            tool_calls=calls,
            stop_reason=message.stop_reason,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            retries=raw.retries_taken,
        )
