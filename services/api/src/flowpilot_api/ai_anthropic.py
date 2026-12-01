"""Anthropic Messages API adapter for task suggestions.

Imported only when FLOWPILOT_AI_SUGGESTIONS=1. Errors are mapped by status or
exception type to fixed labels; SDK and provider messages are never copied,
because they can echo request content.
"""

import logging
from typing import Any

from flowpilot_api.ai_suggestions import (
    AiSettings,
    ModelFailed,
    ModelMisconfigured,
    ModelReply,
    ModelRequest,
    ModelUnavailable,
)

API_URL = "https://api.anthropic.com"
TIMEOUT_SECONDS = 20.0
MAX_RETRIES = 2


class AnthropicModelClient:
    def __init__(self, settings: AiSettings, *, http_client: Any = None):
        import anthropic

        # The SDK's debug records include request bodies; never let them through.
        for name in ("anthropic", "httpx2", "httpcore2"):
            logger = logging.getLogger(name)
            if logger.getEffectiveLevel() < logging.INFO:
                logger.setLevel(logging.INFO)
        self._sdk = anthropic
        self._client = anthropic.Anthropic(
            api_key=settings.api_key,
            base_url=API_URL,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,  # The SDK's backoff honours Retry-After.
            http_client=http_client,
            open_telemetry=False,
        )

    def complete(self, request: ModelRequest) -> ModelReply:
        sdk = self._sdk
        try:
            message = self._client.messages.create(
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
        calls = [(block.name, block.input) for block in message.content if block.type == "tool_use"]
        return ModelReply(
            tool_calls=calls,
            stop_reason=message.stop_reason,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )
