"""Operator command: delete one identity's Gmail connection and import records.

Run inside the deployment when removing an account, for example:
    python -m flowpilot_api.delete_gmail_data --subject 'auth0|123'
Rows are deleted first. When Gmail is configured, the stored grant is then revoked
at Google (best effort). Output never repeats the subject, an address or a token.
"""

import argparse
import sys

from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.gmail_connections import GmailSettings, delete_for_subject
from flowpilot_api.google_client import HttpGoogleClient
from flowpilot_api.identity import IdentityConfig
from flowpilot_api.revoke_sessions import valid_subject
from flowpilot_api.storage import create_database_engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m flowpilot_api.delete_gmail_data",
        description="Delete the Gmail connection records for one provider subject.",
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
        settings = GmailSettings.from_environment()
    except ValueError:
        print("Gmail settings are invalid.", file=sys.stderr)
        return 2
    try:
        engine = create_database_engine()
    except (ValueError, SQLAlchemyError):
        print("Database settings are missing or invalid.", file=sys.stderr)
        return 2
    client = (
        HttpGoogleClient(settings.client_id, settings.client_secret) if settings.enabled else None
    )
    try:
        deleted = delete_for_subject(
            engine, issuer, args.subject, keys=settings.keys, client=client
        )
    except SQLAlchemyError:
        print("Could not delete Gmail records: the database is unavailable.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(
        f"Deleted {deleted.connections} Gmail connection(s), {deleted.pending} pending"
        f" connection(s), {deleted.events} connection event(s) and {deleted.imported}"
        " imported-email record(s)."
    )
    if deleted.connections and settings.enabled:
        print(
            "Google confirmed the access was revoked."
            if deleted.revoked
            else "Google did not confirm revocation; the person can remove FlowPilot in"
            " their Google Account."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
