"""Operator command: delete sign-in and session records past retention.

    python -m flowpilot_api.purge_expired

Prints only counts. Sign-in starts also purge a small batch automatically.
"""

import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.retention import purge_all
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
