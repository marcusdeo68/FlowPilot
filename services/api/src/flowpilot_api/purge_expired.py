"""Operator command: delete sign-in and session records past retention.

    python -m flowpilot_api.purge_expired

Prints only counts. Sign-in starts also purge a small batch automatically, and
AI suggestion requests purge AI usage records older than 90 days. Write-limit
counters are deleted 2 days after their day window started. Pending Gmail
connections are deleted after a day and Gmail connection events after 365 days.
Imported emails that no task uses are deleted after 90 days, and the record that
a deleted email was imported after 365 days.
The AI, write-limit and Gmail lines are printed only when some were deleted.
"""

import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.gmail_connections import GMAIL
from flowpilot_api.gmail_import import purge_gmail_imports_all
from flowpilot_api.provider_connections import purge_connection_records
from flowpilot_api.retention import purge_ai_usage_all, purge_all, purge_write_limits_all
from flowpilot_api.storage import create_database_engine


def main(argv: list[str] | None = None) -> int:
    if argv if argv is not None else sys.argv[1:]:
        print("This command takes no arguments.", file=sys.stderr)
        return 2
    try:
        engine = create_database_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        totals = purge_all(engine)
        ai_usage = purge_ai_usage_all(engine)
        write_limits = purge_write_limits_all(engine)
        pending, events = purge_connection_records(engine, GMAIL.name)
        imports = purge_gmail_imports_all(engine)
    except SQLAlchemyError:
        print(
            "Could not purge. Check that the database is reachable and migrated, then retry.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    print(
        f"Deleted {totals['login_transactions']} sign-in record(s) and "
        f"{totals['browser_sessions']} session(s)."
    )
    if ai_usage:
        print(f"Deleted {ai_usage} AI usage record(s).")
    if write_limits:
        print(f"Deleted {write_limits} write-limit record(s).")
    if pending or events:
        print(
            f"Deleted {pending} pending Gmail connection(s) and {events} Gmail connection event(s)."
        )
    if any(imports.values()):
        print(
            f"Deleted {imports['sources']} imported Gmail source(s) and "
            f"{imports['records']} Gmail import record(s)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
