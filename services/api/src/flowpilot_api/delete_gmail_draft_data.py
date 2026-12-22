"""Operator command: delete one identity's Gmail drafts connection and reply drafts (0121a).

Run inside the deployment when removing an account, for example:
    python -m flowpilot_api.delete_gmail_draft_data --subject 'auth0|123'

Drafts already saved in Gmail stay there; only FlowPilot's records are deleted.
"""

from dataclasses import dataclass

from sqlalchemy import Engine, text

from flowpilot_api.gmail_draft_client import HttpGmailDraftClient
from flowpilot_api.gmail_drafts import GMAIL_DRAFTS, GmailDraftSettings
from flowpilot_api.provider_connections import (
    ProviderSettings,
    delete_connections,
    revoke_deleted,
)
from flowpilot_api.provider_deletion import run
from flowpilot_api.reply_drafts import delete_replies_for_user
from flowpilot_api.storage import create_database_engine


@dataclass(frozen=True)
class DeletedDraftData:
    connections: int
    pending: int
    events: int
    imported: int  # Reply drafts and their events.
    revoked: bool


def _delete(engine: Engine, issuer: str, subject: str, settings: ProviderSettings):
    client = (
        HttpGmailDraftClient(settings.client_id, settings.client_secret)
        if settings.enabled
        else None
    )
    with engine.begin() as c:
        deleted = delete_connections(c, issuer, subject, GMAIL_DRAFTS.name)
        user_id = c.execute(
            text("SELECT id FROM users WHERE issuer=:issuer AND subject=:subject"),
            {"issuer": issuer, "subject": subject},
        ).scalar_one_or_none()
        replies = (0, 0) if user_id is None else delete_replies_for_user(c, user_id)
    return DeletedDraftData(
        len(deleted.rows),
        deleted.pending,
        deleted.events,
        sum(replies),
        revoke_deleted(deleted, GMAIL_DRAFTS.name, settings.keys, client),
    )


def main(argv: list[str] | None = None) -> int:
    return run(
        argv,
        command="delete_gmail_draft_data",
        label="Gmail drafts",
        records="reply draft",
        load_settings=GmailDraftSettings.from_environment,
        create_engine=lambda: create_database_engine(),
        delete=_delete,
    )


if __name__ == "__main__":
    raise SystemExit(main())
