"""Operator command: end every FlowPilot browser session for one identity.

Run inside the deployment, for example:
    python -m flowpilot_api.revoke_sessions --subject 'auth0|123'
Output never repeats the subject or database settings.
"""

import argparse
import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.browser_sessions import SessionUnavailable, revoke_subject_sessions
from flowpilot_api.identity import IdentityConfig
from flowpilot_api.storage import create_database_engine


def valid_subject(subject: str) -> bool:
    """A bounded provider subject without control characters; shared by operator commands."""
    return 1 <= len(subject) <= 255 and not any(ord(c) < 32 or ord(c) == 127 for c in subject)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flowpilot_api.revoke_sessions",
        description="End every FlowPilot browser session for one provider subject.",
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
        count = revoke_subject_sessions(engine, issuer, args.subject)
    except SessionUnavailable:
        print("Could not revoke sessions: the database is unavailable.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Revoked {count} session(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
