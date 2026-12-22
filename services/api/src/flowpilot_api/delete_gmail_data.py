"""Operator command: delete one identity's Gmail connection and unused imported emails.

Run inside the deployment when removing an account, for example:
    python -m flowpilot_api.delete_gmail_data --subject 'auth0|123'
"""

from sqlalchemy import Engine

from flowpilot_api.gmail_connections import DeletedGmailData, GmailSettings, delete_for_subject
from flowpilot_api.google_client import HttpGoogleClient
from flowpilot_api.provider_connections import ProviderSettings
from flowpilot_api.provider_deletion import run
from flowpilot_api.storage import create_database_engine


def _delete(
    engine: Engine, issuer: str, subject: str, settings: ProviderSettings
) -> DeletedGmailData:
    client = (
        HttpGoogleClient(settings.client_id, settings.client_secret) if settings.enabled else None
    )
    return delete_for_subject(engine, issuer, subject, keys=settings.keys, client=client)


def _emails(deleted: DeletedGmailData) -> tuple[str, bool]:
    if not deleted.complete:
        return (
            "The database failed while deleting imported emails, so some may remain. Run this"
            " command again.",
            False,
        )
    return (
        f"Deleted {deleted.sources} imported email(s) that no task uses and kept {deleted.kept}.",
        True,
    )


def main(argv: list[str] | None = None) -> int:
    return run(
        argv,
        command="delete_gmail_data",
        label="Gmail",
        records="imported-email",
        load_settings=GmailSettings.from_environment,
        create_engine=lambda: create_database_engine(),
        delete=_delete,
        detail=_emails,
    )


if __name__ == "__main__":
    raise SystemExit(main())
