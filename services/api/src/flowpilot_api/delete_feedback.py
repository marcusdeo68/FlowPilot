"""Operator command: delete every pilot feedback message for one identity.

Run inside the deployment when removing an account, for example:
    python -m flowpilot_api.delete_feedback --subject 'auth0|123'
Output never repeats the subject, the messages or the database settings.
"""

import argparse
import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.feedback import delete_for_subject
from flowpilot_api.identity import IdentityConfig
from flowpilot_api.revoke_sessions import valid_subject
from flowpilot_api.storage import create_database_engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flowpilot_api.delete_feedback",
        description="Delete every pilot feedback message for one provider subject.",
    )
    parser.add_argument("--subject", required=True, help="Provider user ID, e.g. auth0|123")
    args = parser.parse_args(argv)
    if not valid_subject(args.subject):
        print("Invalid subject.", file=sys.stderr)
        return 2
    try:
        issuer = IdentityConfig.from_environment().issuer
    except (KeyError, ValueError):
        print("Identity settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        engine = create_database_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    try:
        count = delete_for_subject(engine, issuer, args.subject)
    except SQLAlchemyError:
        print("Could not delete feedback: the database is unavailable.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Deleted {count} feedback message(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
