"""Bound request bodies per route before the application buffers them (see 0069)."""

import re

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TOO_LARGE = "Request body is too large"
DEFAULT_BODY_LIMIT = 16_384
MAX_BODY_LIMIT = 65_536
CLOSE = {"Connection": "close"}

# (method, FastAPI path template, limit in bytes). Each limit covers the route's
# longest valid body with every character escaped as a 12-byte surrogate pair.
BODY_LIMITS: tuple[tuple[str, str, int], ...] = (
    ("POST", "/api/v2/workspaces/{workspace_id}/work", 65_536),
    ("PATCH", "/api/v2/workspaces/{workspace_id}/work/{work_id}/task-details", 65_536),
    ("POST", "/api/v2/workspaces/{workspace_id}/work-events", 65_536),
    ("PATCH", "/api/v2/workspaces/{workspace_id}/work/{work_id}/event-details", 65_536),
    ("POST", "/api/v2/workspaces/{workspace_id}/sources", 49_152),
    ("POST", "/api/v2/workspaces/{workspace_id}/notes", 32_768),
    ("PATCH", "/api/v2/workspaces/{workspace_id}/notes/{note_id}", 32_768),
    ("POST", "/api/v2/feedback", 32_768),
    ("POST", "/api/v2/workspaces/{workspace_id}/ai/task-suggestions", 32_768),
    ("PUT", "/api/v2/workspaces/{workspace_id}/sources/{source_id}/reply", 65_536),
)


def _compile(template: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[a-z_]+\})", template)
    return re.compile(
        "".join("[^/]+" if part.startswith("{") else re.escape(part) for part in parts)
    )


_ROUTES = tuple((method, _compile(template), limit) for method, template, limit in BODY_LIMITS)


def body_limit_for(method: str, path: str) -> int:
    for route_method, pattern, limit in _ROUTES:
        if method == route_method and pattern.fullmatch(path):
            return limit
    return DEFAULT_BODY_LIMIT


def _declared_length(headers: list[tuple[bytes, bytes]]) -> int | None:
    """Return one well-formed Content-Length, or None to count the body instead."""
    values = [value for name, value in headers if name == b"content-length"]
    if len(values) != 1 or not values[0].isdigit():
        return None
    if len(values[0]) > 18:
        return MAX_BODY_LIMIT + 1
    return int(values[0])


def _too_large() -> HTTPException:
    # FastAPI re-raises Starlette's HTTPException from body parsing, so this
    # becomes the same 413 JSON response instead of a generic 400.
    return HTTPException(413, TOO_LARGE, headers=CLOSE)


class RequestBodyLimit:
    """Reject a declared oversized body unread; otherwise count what the app receives."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = body_limit_for(scope["method"], scope["path"])
        declared = _declared_length(scope["headers"])
        if declared is not None and declared > limit:
            # Neither the app nor receive runs, so uvicorn sends no 100 Continue
            # and reads no body; Connection: close drops the unread bytes.
            response = JSONResponse({"detail": TOO_LARGE}, status_code=413, headers=CLOSE)
            await response(scope, receive, send)
            return
        received = 0
        exceeded = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            if exceeded:
                raise _too_large()
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise _too_large()
            return message

        await self.app(scope, limited_receive, send)
