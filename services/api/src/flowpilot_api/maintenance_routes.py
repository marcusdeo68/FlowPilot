"""One keyed route that starts the retention cleanup, for a scheduled job (0120)."""

import hmac
import os
import re
import time
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.purge_expired import run_cleanup
from flowpilot_api.slack_connections import SlackConnectionService

PATH = "/api/v2/maintenance/cleanup"
GAP_SECONDS = 60
# The answer must arrive before the job's 240 seconds and Railway's 300 end.
SLACK_SECONDS = 120
_LOCK = 0x4650434C  # Any constant that nothing else uses as an advisory lock.


def cleanup_key_from_environment() -> str | None:
    """The key, or None when the route is off. The error never contains the value."""
    key = os.environ.get("FLOWPILOT_CLEANUP_KEY")
    if key is not None and (not re.fullmatch(r"[A-Za-z0-9_-]{43}", key) or len(set(key)) < 16):
        raise ValueError(
            "FLOWPILOT_CLEANUP_KEY must be the output of secrets.token_urlsafe(32), or unset"
        )
    return key


def maintenance_routes(
    key: str,
    engine: Engine,
    slack: SlackConnectionService,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> APIRouter:
    router = APIRouter()
    expected = f"Bearer {key}".encode()
    next_start = float("-inf")  # Read and written only under the lock.

    def answer(status: int, result: str, headers: dict[str, str] | None = None) -> JSONResponse:
        return JSONResponse({"result": result}, status, headers)

    # Not async: it runs in a worker thread, so other requests go on meanwhile.
    @router.post(PATH)
    def cleanup(request: Request) -> JSONResponse:
        """Report the outcome in the status only: no counts, people or providers."""
        nonlocal next_start
        sent = request.headers.getlist("authorization")
        if len(sent) != 1 or not hmac.compare_digest(sent[0].encode(), expected):
            raise HTTPException(401, "Cleanup key required", headers={"WWW-Authenticate": "Bearer"})
        try:
            with engine.begin() as c:
                # Ends with this transaction, even if the process dies.
                if not c.execute(
                    text("SELECT pg_try_advisory_xact_lock(:lock)"), {"lock": _LOCK}
                ).scalar_one():
                    return answer(409, "running")
                wait = next_start - clock()
                if wait > 0:
                    return answer(429, "too_soon", {"Retry-After": str(int(wait) + 1)})
                try:
                    report = run_cleanup(engine, slack, slack_seconds=SLACK_SECONDS)
                finally:
                    next_start = clock() + GAP_SECONDS
        except SQLAlchemyError:
            return answer(503, "failed")
        # 424, because 502, 503 and 504 can also come from the proxy.
        return answer(200, "finished") if report.finished else answer(424, "partial")

    return router
