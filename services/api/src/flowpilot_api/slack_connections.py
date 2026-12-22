"""Connect and disconnect one person's Slack account in one fixed workspace (0118).

Off unless ``FLOWPILOT_SLACK=1``. The only workspace it accepts is the one named by
``FLOWPILOT_SLACK_TEAM_ID``. Slack's developer policy requires deleting its data when a
person removes the app, so ending the access, from either side, also deletes what was
imported. The connection rules are in ``provider_connections.py``.

PKCE is not used: switching it on turns a Slack app into a public client for good. The
code is exchanged with the client secret, and the browser-bound cookie still ties the
answer to the tab that asked.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from flowpilot_api.plain_text import one_line
from flowpilot_api.provider_connections import (
    Account,
    ConnectionService,
    Granted,
    GrantRefused,
    ProviderSettings,
    ProviderSpec,
    ProviderUnavailable,
    delete_connections,
    revoke_deleted,
)
from flowpilot_api.slack_client import (
    ALLOWED_SCOPES,
    AUTHORIZE_URL,
    SLACK_SCOPE,
    TEAM_ID,
    HttpSlackClient,
    SlackClient,
    SlackRejected,
    SlackUnavailable,
)
from flowpilot_api.token_crypto import TokenKeys
from flowpilot_api.work_service import SourceInUse, SourceNotFound, delete_source_rows

_CLIENT_ID = re.compile(r"[0-9]{1,30}\.[0-9]{1,30}")
_SECRET = re.compile(r"[!-~]{8,200}")
REMOVED = "(removed)"

SLACK = ProviderSpec(
    name="slack",
    label="Slack",
    company="Slack",
    scope=SLACK_SCOPE,
    authorize_url=AUTHORIZE_URL,
    authorize_params=(("user_scope", SLACK_SCOPE),),
    issuer=None,
    scope_needed=(
        "FlowPilot needs exactly the permission to see your emoji reactions. Nothing was connected."
    ),
    disclosure_version=1,
    disclosure=(
        "Connecting lets FlowPilot see the Slack messages you react to with any emoji, and"
        " basic information about your Slack account. FlowPilot only reads them when you"
        " choose Import, only keeps messages you marked with the inbox tray emoji"
        " (:inbox_tray:), and never posts or changes anything in Slack. Importing copies a"
        " message's text, date and link into your Private inbox, shortened to 2,000"
        " characters. That can include direct messages and private channels, so mark only"
        " what you may copy. An imported message that no task uses is removed after 90 days,"
        " when you next import or when the operator runs the cleanup. Disconnecting deletes"
        " the imported messages from FlowPilot, also where you shared them as evidence."
        " Tasks you made from them stay."
    ),
    pkce=False,
    replaceable=False,
)


@dataclass(frozen=True)
class SlackSettings(ProviderSettings):
    team_id: str = ""

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "SlackSettings":
        env = os.environ if environ is None else environ
        flag = env.get("FLOWPILOT_SLACK", "0")
        if flag not in ("0", "1"):
            raise ValueError("Set FLOWPILOT_SLACK to 0 or 1")
        if flag == "0":
            return cls(enabled=False)
        client_id = env.get("FLOWPILOT_SLACK_CLIENT_ID", "")
        secret = env.get("FLOWPILOT_SLACK_CLIENT_SECRET", "")
        team = env.get("FLOWPILOT_SLACK_TEAM_ID", "")
        if not _CLIENT_ID.fullmatch(client_id):
            raise ValueError("Slack connections require FLOWPILOT_SLACK_CLIENT_ID")
        if not _SECRET.fullmatch(secret):
            raise ValueError("Slack connections require FLOWPILOT_SLACK_CLIENT_SECRET")
        if not TEAM_ID.fullmatch(team):
            raise ValueError("Slack connections require FLOWPILOT_SLACK_TEAM_ID")
        return cls(True, client_id, secret, TokenKeys.from_environment(env), team)


class SlackConnectionService(ConnectionService[SlackClient]):
    spec = SLACK

    def __init__(
        self,
        engine: Engine,
        settings: SlackSettings,
        *,
        origin: str | None,
        client: SlackClient | None = None,
    ):
        super().__init__(engine, settings, origin=origin, client=client)
        self.team_id = settings.team_id

    @classmethod
    def from_environment(cls, engine: Engine, origin: str | None) -> "SlackConnectionService":
        return cls(engine, SlackSettings.from_environment(), origin=origin)

    def _http_client(self, settings: ProviderSettings) -> SlackClient:
        return HttpSlackClient(settings.client_id, settings.client_secret)

    def _authorize_extra(self) -> dict[str, str]:
        return {"team": self.team_id}

    def _grant(self, client: SlackClient, code: str, verifier: str) -> Granted:
        try:
            grant = client.exchange_code(code, self.redirect)
        except SlackUnavailable as exc:
            raise ProviderUnavailable from exc
        except SlackRejected as exc:
            raise GrantRefused("rejected") from exc
        if grant.team_id != self.team_id:
            raise GrantRefused("team")
        if grant.scopes not in ALLOWED_SCOPES:
            raise GrantRefused("scope")
        return Granted(
            grant.token, Account(name=one_line(grant.team_name, 200) or "Slack workspace")
        )

    def _forget(self, c: Connection, user_id: UUID) -> None:
        forget_messages(c, user_id)


def forget_messages(c: Connection, user_id: UUID) -> int:
    """Delete every imported Slack message of this person, in the caller's transaction.

    A source that a task uses as evidence, or in a workspace where the person can no
    longer write, cannot be deleted, so its Slack text is removed instead, also from its
    suggestions. Tasks keep their titles.
    """
    rows = c.execute(
        text("""SELECT s.workspace_id, s.id FROM slack_imported_messages l
        JOIN source_items s ON s.id=l.source_id
        WHERE l.user_id=:user ORDER BY s.workspace_id, s.id"""),
        {"user": user_id},
    ).all()
    # Hold the memberships first, as leaving a workspace does before it deletes sources.
    memberships = c.execute(
        text("""SELECT workspace_id, active AND role IN ('owner', 'member') AS writable
        FROM memberships WHERE user_id=:user AND workspace_id = ANY(:workspaces)
        ORDER BY workspace_id FOR SHARE"""),
        {"user": user_id, "workspaces": list({row.workspace_id for row in rows})},
    ).all()
    writable = {row.workspace_id for row in memberships if row.writable}
    for workspace_id, source_id in rows:
        if workspace_id in writable:
            try:
                delete_source_rows(c, workspace_id, user_id, source_id)
                continue
            except SourceNotFound:
                continue  # Deleted meanwhile.
            except SourceInUse:
                pass
        args = {"removed": REMOVED, "workspace": workspace_id, "id": source_id}
        # A suggestion's title starts as a copy of the message. Suggestions are locked
        # before the source, as in review().
        c.execute(
            text("""WITH closed AS (
                UPDATE task_proposals SET title=:removed, state='dismissed',
                    version=version+1, updated_at=now()
                WHERE workspace_id=:workspace AND source_id=:id AND state='pending_review'
                RETURNING workspace_id, id, owner_id, version)
            INSERT INTO proposal_events (workspace_id, proposal_id, actor_id, version, operation)
            SELECT workspace_id, id, owner_id, version, 'dismissed' FROM closed"""),
            args,
        )
        c.execute(
            text("""UPDATE task_proposals SET title=:removed
            WHERE workspace_id=:workspace AND source_id=:id AND title<>:removed"""),
            args,
        )
        c.execute(
            text("""UPDATE source_items SET summary=:removed, excerpt=:removed,
            reference='removed-source:' || gen_random_uuid()::text
            WHERE workspace_id=:workspace AND id=:id"""),
            args,
        )
    c.execute(text("DELETE FROM slack_imported_messages WHERE user_id=:user"), {"user": user_id})
    return len(rows)


@dataclass(frozen=True)
class DeletedSlackData:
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
    client: SlackClient | None = None,
) -> DeletedSlackData:
    """Operator deletion of one identity's Slack connection and imported messages."""
    with engine.begin() as c:
        user_id = c.execute(
            text("""SELECT id FROM users WHERE issuer=:issuer AND subject=:subject
            FOR NO KEY UPDATE"""),
            {"issuer": issuer, "subject": subject},
        ).scalar_one_or_none()
        deleted = delete_connections(c, issuer, subject, SLACK.name)
        imported = 0 if user_id is None else forget_messages(c, user_id)
    return DeletedSlackData(
        len(deleted.rows),
        deleted.pending,
        deleted.events,
        imported,
        revoke_deleted(deleted, SLACK.name, keys, client),
    )
