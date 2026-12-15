"""Connect and disconnect one person's Gmail account, read-only (0111, 0113).

Off unless ``FLOWPILOT_GMAIL=1``. The connection rules are shared with the other
providers in ``provider_connections.py``; only what is specific to Gmail is here.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import Engine, text

from flowpilot_api.google_client import (
    AUTHORIZE_URL,
    GMAIL_READONLY,
    GOOGLE_ISSUER,
    GoogleClient,
    HttpGoogleClient,
)
from flowpilot_api.google_connections import GoogleConnectionService, google_settings
from flowpilot_api.provider_connections import (
    Account,
    ProviderSettings,
    ProviderSpec,
    delete_connections,
    revoke_deleted,
)
from flowpilot_api.token_crypto import TokenKeys

GMAIL = ProviderSpec(
    name="gmail",
    label="Gmail",
    company="Google",
    scope=GMAIL_READONLY,
    authorize_url=AUTHORIZE_URL,
    authorize_params=(
        ("response_type", "code"),
        ("scope", GMAIL_READONLY),
        ("access_type", "offline"),
        ("prompt", "consent"),
    ),
    issuer=GOOGLE_ISSUER,
    scope_needed=(
        "FlowPilot needs permission to read your email to import the emails you"
        " label FlowPilot. Nothing was connected."
    ),
    disclosure_version=3,
    disclosure=(
        "Connecting lets FlowPilot read your Gmail. Google grants read access to the whole"
        " mailbox; FlowPilot only imports emails you give the label FlowPilot, and never"
        " changes, sends or deletes anything in Gmail. Importing copies those emails into"
        " your Private inbox, shortened to 2,000 characters. An imported email that no"
        " task uses is removed from FlowPilot after 90 days, when you next import or when"
        " the operator runs the cleanup. An imported email goes to Anthropic, the AI provider,"
        " only if you turn on AI suggestions and ask for tasks from that email. You can"
        " disconnect at any time."
    ),
)


@dataclass(frozen=True)
class GmailSettings(ProviderSettings):
    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "GmailSettings":
        found = google_settings(
            os.environ if environ is None else environ,
            label=GMAIL.label,
            flag="FLOWPILOT_GMAIL",
            client_id="FLOWPILOT_GOOGLE_CLIENT_ID",
            client_secret="FLOWPILOT_GOOGLE_CLIENT_SECRET",
        )
        return cls(enabled=False) if found is None else cls(True, *found)


class GmailConnectionService(GoogleConnectionService[GoogleClient]):
    spec = GMAIL

    @classmethod
    def from_environment(cls, engine: Engine, origin: str | None) -> "GmailConnectionService":
        return cls(engine, GmailSettings.from_environment(), origin=origin)

    def _http_client(self, settings: ProviderSettings) -> GoogleClient:
        return HttpGoogleClient(settings.client_id, settings.client_secret)

    def _account(self, client: GoogleClient, access_token: str) -> Account:
        return Account(email=client.profile(access_token))


@dataclass(frozen=True)
class DeletedGmailData:
    connections: int
    pending: int
    events: int
    imported: int
    revoked: bool


def delete_for_subject(
    engine: Engine,
    issuer: str,
    subject: str,
    *,
    keys: TokenKeys | None = None,
    client: GoogleClient | None = None,
) -> DeletedGmailData:
    """Operator deletion of one identity's connection, pending starts, events and
    imported-email records. Imported sources go with their workspaces, not here.

    Rows are deleted in one transaction first; revoking at Google afterwards is best
    effort and needs the token keys and a Google client.
    """
    with engine.begin() as c:
        deleted = delete_connections(c, issuer, subject, GMAIL.name)
        imported = c.execute(
            text("""DELETE FROM gmail_imported_messages g USING users u
            WHERE g.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject"""),
            {"issuer": issuer, "subject": subject},
        ).rowcount
    return DeletedGmailData(
        len(deleted.rows),
        deleted.pending,
        deleted.events,
        imported,
        revoke_deleted(deleted, GMAIL.name, keys, client),
    )
