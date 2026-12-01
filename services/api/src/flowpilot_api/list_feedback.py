"""Operator command: print pilot feedback, newest first, as JSON Lines.

Run inside the deployment, for example:
    python -m flowpilot_api.list_feedback --limit 20 --since 2026-12-01
Each line is one JSON object with only ASCII characters, so stored control,
bidirectional or escape characters cannot change the terminal. The output is
personal data: never paste it into issues or pull requests.
"""

import argparse
import json
import re
import sys
from datetime import UTC, date, datetime

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.feedback import list_all
from flowpilot_api.storage import create_database_engine

MAX_LIMIT = 500
_LIMIT = re.compile(r"[0-9]{1,3}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _limit(value: str) -> int | None:
    if not _LIMIT.fullmatch(value):
        return None
    limit = int(value)
    return limit if 1 <= limit <= MAX_LIMIT else None


def _since(value: str) -> datetime | None:
    if not _DATE.fullmatch(value):
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _line(row: dict) -> str:
    return json.dumps(
        {
            "created_at": row["created_at"].isoformat(),
            "id": str(row["id"]),
            "user_id": str(row["user_id"]),
            "subject": row["subject"],
            "category": row["category"],
            "screen": row["screen"],
            "message": row["message"],
        },
        ensure_ascii=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flowpilot_api.list_feedback",
        description="Print pilot feedback, newest first, one JSON object per line.",
    )
    parser.add_argument("--limit", default="50", help=f"Messages to print, 1 to {MAX_LIMIT}")
    parser.add_argument("--since", help="Only messages sent on or after this UTC date, YYYY-MM-DD")
    args = parser.parse_args(argv)
    limit = _limit(args.limit)
    if limit is None:
        print(f"Invalid limit: use a whole number from 1 to {MAX_LIMIT}.", file=sys.stderr)
        return 2
    since = None
    if args.since is not None:
        since = _since(args.since)
        if since is None:
            print("Invalid date: use YYYY-MM-DD.", file=sys.stderr)
            return 2
    try:
        engine = create_database_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        rows = list_all(engine, limit=limit, since=since)
    except SQLAlchemyError:
        print(
            "Could not list feedback. Check that the database is reachable and migrated.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    if not rows:
        print("No feedback.")
    for row in rows:
        print(_line(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
