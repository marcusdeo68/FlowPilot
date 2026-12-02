"""Operator command: delete one identity's AI consent and AI usage records.

Run inside the deployment when removing an account, for example:
    python -m flowpilot_api.delete_ai_data --subject 'auth0|123'
Output never repeats the subject or the database settings. Suggestions already
in the person's inbox are sources; leaving or deleting the workspace removes them.
"""

import argparse
import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.ai_suggestions import delete_for_subject
from flowpilot_api.identity import IdentityConfig
from flowpilot_api.revoke_sessions import valid_subject
from flowpilot_api.storage import create_database_engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flowpilot_api.delete_ai_data",
        description="Delete the AI consent and AI usage records for one provider subject.",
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
        consents, usage = delete_for_subject(engine, issuer, args.subject)
    except SQLAlchemyError:
        print("Could not delete AI records: the database is unavailable.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Deleted {consents} AI consent(s) and {usage} AI usage record(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
