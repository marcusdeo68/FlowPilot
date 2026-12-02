"""Value cursors for sorted Work items pages (0070).

A sorted page continues after the sort key of the last row it returned: its
priority rank (priority sort only), whether its due date is missing, the due
date, its creation time, and its ID. The cursor carries those values, so the
next page needs no pivot lookup and no lock. A forged cursor can only move the
reader to another position among rows the reader is already allowed to see.

The second segment is a fingerprint of the workspace, the sort, and the
filters. It is not a MAC and protects no secret: it only makes a cursor from
another sort, filter set, search term, or workspace fail with one clear error
instead of quietly returning an unrelated page.
"""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

WorkSort = Literal["due", "priority"]

CURSOR_MAX_LENGTH = 120
# ASCII digits only: a bare \d also matches other scripts' digits.
CURSOR_PATTERN = (
    r"^(d1\.[A-Za-z0-9_-]{16}|p1\.[A-Za-z0-9_-]{16}\.[hnl])"
    r"\.([0-9]{4}-[0-9]{2}-[0-9]{2}|-)\.[0-9]{1,18}"
    r"\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_CURSOR = re.compile(
    r"(?P<prefix>d1|p1)\.(?P<fp>[A-Za-z0-9_-]{16})(?:\.(?P<rank>[hnl]))?"
    r"\.(?P<due>[0-9]{4}-[0-9]{2}-[0-9]{2}|-)\.(?P<created>[0-9]{1,18})"
    r"\.(?P<id>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.ASCII,
)
_PREFIX: dict[str, str] = {"due": "d1", "priority": "p1"}
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# 9999-12-31T23:59:59.999999Z in microseconds since the epoch: the last datetime.
_MAX_CREATED_US = 253402300799999999
# Priority ranks in sort order: High, then Normal (no override), then Low.
_RANK_LETTER = {0: "h", 1: "n", 2: "l"}
_LETTER_RANK = {letter: rank for rank, letter in _RANK_LETTER.items()}


class InvalidPageCursor(ValueError):
    """A cursor that is malformed or belongs to another sort, filter set, or workspace."""


@dataclass(frozen=True)
class CursorPosition:
    priority_rank: int | None
    due_missing: bool
    due_key: date
    created_at: datetime
    id: UUID


def priority_rank(priority: str | None) -> int:
    """The SQL rank: CASE task_priority WHEN 'high' THEN 0 WHEN 'low' THEN 2 ELSE 1 END."""
    return 0 if priority == "high" else 2 if priority == "low" else 1


def filter_fingerprint(
    workspace_id: UUID,
    sort: WorkSort,
    *,
    visibility: str | None,
    task_status: str | None,
    project_id: UUID | None,
    priority: str | None,
    q: str,
) -> str:
    """Bind a cursor to its workspace, sort, and filters. Not a MAC (see the module notes)."""
    material = json.dumps(
        [
            1,
            str(workspace_id),
            sort,
            visibility,
            task_status,
            str(project_id) if project_id else None,
            priority,
            q.strip(),
        ],
        separators=(",", ":"),
    )
    # json.dumps escapes every non-ASCII character, so the material is ASCII.
    digest = hashlib.sha256(material.encode("ascii")).digest()[:12]
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def encode(
    sort: WorkSort,
    fingerprint: str,
    *,
    priority: str | None,
    due_date: date | None,
    created_at: datetime,
    work_id: UUID,
) -> str:
    """The cursor after one row, from the values its sort compares."""
    created_us = (created_at - _EPOCH) // timedelta(microseconds=1)
    parts = [_PREFIX[sort], fingerprint]
    if sort == "priority":
        parts.append(_RANK_LETTER[priority_rank(priority)])
    parts += [due_date.isoformat() if due_date is not None else "-", str(created_us), str(work_id)]
    return ".".join(parts)


def decode(cursor: str, sort: WorkSort, fingerprint: str) -> CursorPosition:
    """Parse a cursor for this sort and fingerprint, or raise InvalidPageCursor."""
    if len(cursor) > CURSOR_MAX_LENGTH:
        raise InvalidPageCursor
    match = _CURSOR.fullmatch(cursor)
    if match is None or match["prefix"] != _PREFIX[sort] or match["fp"] != fingerprint:
        raise InvalidPageCursor
    if (sort == "priority") != (match["rank"] is not None):
        raise InvalidPageCursor
    due_missing = match["due"] == "-"
    try:
        due_key = date.max if due_missing else date.fromisoformat(match["due"])
        created_us = int(match["created"])
        if created_us > _MAX_CREATED_US:
            raise InvalidPageCursor
        created_at = _EPOCH + timedelta(microseconds=created_us)
        work_id = UUID(match["id"])
    except (ValueError, OverflowError) as exc:
        raise InvalidPageCursor from exc
    if str(work_id) != match["id"]:
        raise InvalidPageCursor
    return CursorPosition(
        priority_rank=_LETTER_RANK[match["rank"]] if match["rank"] is not None else None,
        due_missing=due_missing,
        due_key=due_key,
        created_at=created_at,
        id=work_id,
    )
