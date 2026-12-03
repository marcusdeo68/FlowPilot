"""Durable per-account write rate limits (decision 0038).

Every admitted write counts one against two fixed windows for the verified
principal: one minute and one day. The count lives in PostgreSQL, so it
survives restarts and sleeping replicas, and one atomic upsert decides each
request, so parallel requests can never be admitted past the limit.

A refused request changes nothing: the upsert's WHERE clause skips the update,
so counts and window starts stay exactly as stored, and the refusal and its
Retry-After are read from those stored windows. Windows have fixed lengths
(60 and 86,400 seconds), independent of the session time zone. Rows hold
counts and times only, never content.
"""

import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.work_service import Principal

WRITE_LIMIT_DETAIL = "Too many changes in a short time. Wait a moment and try again."
WRITE_LIMIT_UNAVAILABLE_DETAIL = "Changes are temporarily unavailable"

MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
_ASCII_INTEGER = re.compile(r"[0-9]{1,7}")


def _limit(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, str(default))
    if not _ASCII_INTEGER.fullmatch(raw) or not low <= int(raw) <= high:
        raise ValueError(f"Set {name} to a whole number from {low:,} to {high:,}")
    return int(raw)


@dataclass(frozen=True)
class WriteLimits:
    per_minute: int = 120
    per_day: int = 2000

    def __post_init__(self) -> None:
        # The environment allows 10 to 10,000 and 100 to 1,000,000; tests pass
        # smaller limits directly.
        if not 1 <= self.per_minute <= 10_000 or not 1 <= self.per_day <= 1_000_000:
            raise ValueError("Write limits must be positive and within the documented ranges")
        if self.per_day < self.per_minute:
            raise ValueError("The daily write limit must be at least the per-minute limit")

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "WriteLimits":
        env = os.environ if environ is None else environ
        per_minute = _limit(env, "FLOWPILOT_WRITE_LIMIT_PER_MINUTE", 120, 10, 10_000)
        per_day = _limit(env, "FLOWPILOT_WRITE_LIMIT_PER_DAY", 2000, 100, 1_000_000)
        if per_day < per_minute:
            raise ValueError(
                "Set FLOWPILOT_WRITE_LIMIT_PER_DAY to at least FLOWPILOT_WRITE_LIMIT_PER_MINUTE"
            )
        return cls(per_minute=per_minute, per_day=per_day)


class WriteRateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Write rate limit reached")
        self.retry_after = retry_after


class WriteLimitUnavailable(Exception):
    pass


@dataclass(frozen=True)
class WriteWindows:
    minute_start: datetime
    minute_writes: int
    day_start: datetime
    day_writes: int
    now: datetime


def retry_after(row: WriteWindows, limits: WriteLimits) -> int:
    """Whole seconds until every full, unexpired window has ended, from 1 to 86400."""
    waits = [
        (start + length - row.now).total_seconds()
        for start, length, count, limit in (
            (row.minute_start, MINUTE, row.minute_writes, limits.per_minute),
            (row.day_start, DAY, row.day_writes, limits.per_day),
        )
        if count >= limit and start + length > row.now
    ]
    return min(86400, max(1, math.ceil(max(waits, default=1))))


_NOW = "COALESCE(CAST(:now AS timestamptz), statement_timestamp())"
# In ON CONFLICT DO UPDATE, `w` is the stored row and EXCLUDED carries this
# statement's time in both start columns. Fixed second counts keep a "day"
# 86,400 seconds long even where the session time zone observes DST.
_MINUTE_ENDED = "w.minute_start <= EXCLUDED.minute_start - interval '60 seconds'"
_DAY_ENDED = "w.day_start <= EXCLUDED.day_start - interval '86400 seconds'"
_ADMIT_SQL = text(f"""
    INSERT INTO write_rate_limits AS w
        (issuer, subject, minute_start, minute_writes, day_start, day_writes)
    VALUES (:issuer, :subject, {_NOW}, 1, {_NOW}, 1)
    ON CONFLICT (issuer, subject) DO UPDATE SET
        minute_start = CASE WHEN {_MINUTE_ENDED}
            THEN EXCLUDED.minute_start ELSE w.minute_start END,
        minute_writes = CASE WHEN {_MINUTE_ENDED} THEN 1 ELSE w.minute_writes + 1 END,
        day_start = CASE WHEN {_DAY_ENDED} THEN EXCLUDED.day_start ELSE w.day_start END,
        day_writes = CASE WHEN {_DAY_ENDED} THEN 1 ELSE w.day_writes + 1 END
    WHERE ({_MINUTE_ENDED} OR w.minute_writes < :per_minute)
        AND ({_DAY_ENDED} OR w.day_writes < :per_day)
    RETURNING 1
""")
# Read only after a refusal, in the same transaction: the stored windows
# decide how long to wait.
_REFUSED_SQL = text(f"""
    SELECT minute_start, minute_writes, day_start, day_writes, {_NOW} AS now
    FROM write_rate_limits WHERE issuer = :issuer AND subject = :subject
""")


class WriteLimiter:
    """Admit or refuse one write for a principal with a single committed statement."""

    def __init__(
        self,
        engine: Engine,
        limits: WriteLimits,
        clock: Callable[[], datetime] | None = None,
    ):
        self.engine = engine
        self.limits = limits
        self.clock = clock

    def admit(self, principal: Principal) -> None:
        parameters = {
            "issuer": principal.issuer,
            "subject": principal.subject,
            "now": self.clock() if self.clock is not None else None,
            "per_minute": self.limits.per_minute,
            "per_day": self.limits.per_day,
        }
        try:
            # Its own short transaction, committed before the route runs, so a
            # route's rollback cannot undo the count and no lock is held long.
            # The upsert locks the row, so concurrent requests see each
            # other's counts; a skipped update (no row returned) is a refusal.
            with self.engine.begin() as connection:
                if connection.execute(_ADMIT_SQL, parameters).first() is not None:
                    return
                stored = connection.execute(_REFUSED_SQL, parameters).mappings().one()
        except SQLAlchemyError as exc:
            # The engine hides parameters; nothing about the request is logged.
            raise WriteLimitUnavailable from exc
        # Absolute UTC instants, whatever the session time zone.
        row = WriteWindows(
            minute_start=stored["minute_start"].astimezone(UTC),
            minute_writes=stored["minute_writes"],
            day_start=stored["day_start"].astimezone(UTC),
            day_writes=stored["day_writes"],
            now=stored["now"].astimezone(UTC),
        )
        raise WriteRateLimited(retry_after(row, self.limits))
