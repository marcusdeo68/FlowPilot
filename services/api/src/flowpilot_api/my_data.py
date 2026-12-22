"""A member's own data: what leaving would change, and a bounded JSON export.

The export applies the same visibility rules as the ordinary reads: workspace
work plus the member's own private work, the member's own sources and notes,
and evidence projected through ``visible_evidence``. Evidence and history rows
the member may not see are filtered in SQL before the caps count them (0085).
"""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

from flowpilot_api.access import EvidenceVisibility, visible_evidence
from flowpilot_api.ai_suggestions import export_rows
from flowpilot_api.calendar_connections import CALENDAR
from flowpilot_api.calendar_import import export_imported as export_calendar_imported
from flowpilot_api.erasure import preview_member
from flowpilot_api.feedback import STORED_PER_USER
from flowpilot_api.gmail_connections import GMAIL
from flowpilot_api.gmail_drafts import GMAIL_DRAFTS
from flowpilot_api.gmail_import import export_imported
from flowpilot_api.member_context import resolve_member
from flowpilot_api.provider_connections import export_rows as export_connections
from flowpilot_api.reply_drafts import export_replies
from flowpilot_api.slack_connections import SLACK
from flowpilot_api.slack_import import export_imported as export_slack_imported
from flowpilot_api.work_service import (
    VISIBLE_EVIDENCE_SQL,
    VISIBLE_HISTORY_SQL,
    Principal,
    StoredWork,
    _stored,
)

ROW_LIMIT = 1000
WORK_LIMIT = 5 * ROW_LIMIT  # Calendar imports add many events (0117).
EVIDENCE_LIMIT = 2000
SUGGESTION_LIMIT = 6 * ROW_LIMIT  # An email can have up to six (0114).
HISTORY_LIMIT = 5 * WORK_LIMIT
CHECKLIST_LIMIT = 50 * ROW_LIMIT
_WORK = TypeAdapter(StoredWork)


class ExportTooLarge(Exception):
    pass


class ExportConflict(Exception):
    pass


def _bounded(connection: Connection, sql: str, params: dict, limit: int) -> list[dict]:
    rows = (
        connection.execute(text(sql + " LIMIT :cap"), params | {"cap": limit + 1}).mappings().all()
    )
    if len(rows) > limit:
        raise ExportTooLarge
    return [dict(row) for row in rows]


class MyDataService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def _member_row(self, connection: Connection, principal: Principal, workspace_id: UUID):
        member = resolve_member(
            connection,
            issuer=principal.issuer,
            subject=principal.subject,
            workspace_id=workspace_id,
        )
        row = (
            connection.execute(
                text("""SELECT w.name, m.version FROM workspaces w JOIN memberships m
                ON m.workspace_id=w.id WHERE w.id=:ws AND m.user_id=:user"""),
                {"ws": workspace_id, "user": member.user_id},
            )
            .mappings()
            .one()
        )
        return member, row

    def summary(self, principal: Principal, workspace_id: UUID) -> dict:
        with self.engine.begin() as connection:
            member, row = self._member_row(connection, principal, workspace_id)
            owners, active = connection.execute(
                text("""SELECT count(*) FILTER (WHERE role='owner'), count(*) FROM memberships
                WHERE workspace_id=:ws AND active"""),
                {"ws": workspace_id},
            ).one()
            return {
                "workspace_id": workspace_id,
                "name": row["name"],
                "role": member.role,
                "membership_version": row["version"],
                "can_leave": member.role != "owner" or owners > 1,
                "can_delete": member.role == "owner" and active == 1,
                **preview_member(connection, workspace_id, member.user_id),
            }

    def export(self, principal: Principal, workspace_id: UUID) -> dict:
        try:
            # One consistent snapshot for the whole document.
            with (
                self.engine.connect().execution_options(
                    isolation_level="REPEATABLE READ"
                ) as connection,
                connection.begin(),
            ):
                return self._export(connection, principal, workspace_id)
        except OperationalError as exc:
            if getattr(exc.orig, "sqlstate", None) == "40001":
                raise ExportConflict from exc
            raise

    def _export(self, connection: Connection, principal: Principal, workspace_id: UUID) -> dict:
        member, row = self._member_row(connection, principal, workspace_id)
        params = {"ws": workspace_id, "user": member.user_id}
        # Only the person's own name; other people stay as IDs (0140).
        own_name = connection.execute(
            text("SELECT display_name FROM users WHERE id=:user"), params
        ).scalar_one()
        projects = _bounded(
            connection,
            """SELECT id, name, created_at FROM workspace_projects WHERE workspace_id=:ws
            ORDER BY lower(name), id""",
            params,
            ROW_LIMIT,
        )
        work_rows = _bounded(
            connection,
            """SELECT * FROM work_items WHERE workspace_id=:ws
            AND (visibility='workspace' OR creator_id=:user) ORDER BY created_at, id""",
            params,
            WORK_LIMIT,
        )
        visible_ids = [item["id"] for item in work_rows]
        evidence_rows = _bounded(
            connection,
            """SELECT e.work_id, e.visibility, s.owner_id, s.summary, s.excerpt
            FROM evidence_links e JOIN source_items s ON s.workspace_id=e.workspace_id
                AND s.id=e.source_id AND s.owner_id=e.source_owner_id
            WHERE e.workspace_id=:ws AND e.work_id = ANY(:ids) AND """
            # Filter before the cap, so other people's private links never count (0085).
            + VISIBLE_EVIDENCE_SQL
            + " ORDER BY e.work_id, e.source_id",
            params | {"ids": visible_ids},
            EVIDENCE_LIMIT,
        )
        history_rows = _bounded(
            connection,
            """SELECT work_id, operation, actor_id, from_status, to_status, version, created_at
            FROM audit_events WHERE workspace_id=:ws AND work_id = ANY(:ids) AND """
            + VISIBLE_HISTORY_SQL
            + " ORDER BY work_id, version, created_at, id",
            params | {"ids": visible_ids},
            HISTORY_LIMIT,
        )
        checklist_rows = _bounded(
            connection,
            """SELECT work_id, text, done FROM task_checklist_steps
            WHERE workspace_id=:ws AND work_id = ANY(:ids) ORDER BY work_id, position""",
            params | {"ids": visible_ids},
            CHECKLIST_LIMIT,
        )
        checklists: dict[UUID, list[dict]] = {}
        for item in checklist_rows:
            work_id = item.pop("work_id")
            checklists.setdefault(work_id, []).append(item)
        evidence: dict[UUID, list[dict]] = {}
        for item in evidence_rows:
            projected = visible_evidence(
                member,
                workspace_id,
                item["owner_id"],
                EvidenceVisibility(item["visibility"]),
                summary=item["summary"],
                excerpt=item["excerpt"],
            )
            if projected:
                evidence.setdefault(item["work_id"], []).append(projected)
        history: dict[UUID, list[dict]] = {}
        for item in history_rows:
            work_id = item.pop("work_id")
            history.setdefault(work_id, []).append(item)
        work = []
        for item in work_rows:
            # The indicator matches the evidence list exported beside it (0084).
            stored = _stored(item)
            stored = replace(stored, has_evidence=stored.id in evidence)
            work.append(
                _WORK.dump_python(stored, mode="json")
                | {
                    "evidence": evidence.get(stored.id, []),
                    "history": history.get(stored.id, []),
                    "checklist": checklists.get(stored.id, []),
                }
            )
        sources = _bounded(
            connection,
            """SELECT id, reference, summary, excerpt, created_at FROM source_items
            WHERE workspace_id=:ws AND owner_id=:user ORDER BY created_at, id""",
            params,
            ROW_LIMIT,
        )
        suggestion_rows = _bounded(
            connection,
            """SELECT source_id, title, due_date, state, work_id FROM task_proposals
            WHERE workspace_id=:ws AND owner_id=:user ORDER BY source_id, candidate""",
            params,
            SUGGESTION_LIMIT,
        )
        suggestions: dict[UUID, list[dict]] = {}
        for item in suggestion_rows:
            suggestions.setdefault(item.pop("source_id"), []).append(item)
        for item in sources:
            # The single fields predate emails with several suggestions (0114).
            found = suggestions.get(item["id"], [])
            first = found[0] if found else {}
            item["suggestion_title"] = first.get("title")
            item["suggestion_state"] = first.get("state")
            item["suggestion_work_id"] = first.get("work_id")
            item["suggestions"] = found
        notes = _bounded(
            connection,
            """SELECT id, body, archived, version, created_at, updated_at FROM notes
            WHERE workspace_id=:ws AND owner_id=:user ORDER BY created_at, id""",
            params,
            ROW_LIMIT,
        )
        # Feedback belongs to the account, so every workspace export carries it.
        feedback = _bounded(
            connection,
            """SELECT id, category, screen, message, created_at FROM pilot_feedback
            WHERE user_id=:user ORDER BY created_at, id""",
            params,
            STORED_PER_USER,
        )
        # AI consent and usage metadata also belong to the account; never any text.
        ai = export_rows(connection, member.user_id, ROW_LIMIT)
        # The Gmail connection belongs to the account too; never its token.
        gmail = export_connections(connection, member.user_id, GMAIL.name, ROW_LIMIT)
        gmail["imported_messages"] = export_imported(connection, member.user_id, ROW_LIMIT)
        calendar = export_connections(connection, member.user_id, CALENDAR.name, ROW_LIMIT)
        calendar["imported_events"] = export_calendar_imported(
            connection, member.user_id, WORK_LIMIT
        )
        slack = export_connections(connection, member.user_id, SLACK.name, ROW_LIMIT)
        slack["imported_messages"] = export_slack_imported(connection, member.user_id, ROW_LIMIT)
        # Reply drafts: this workspace's replies, and the account's drafts connection.
        drafts = export_connections(connection, member.user_id, GMAIL_DRAFTS.name, ROW_LIMIT)
        drafts |= export_replies(connection, workspace_id, member.user_id, ROW_LIMIT)
        return {
            "format_version": 1,
            "exported_at": datetime.now(UTC).isoformat(),
            "account": {
                "user_id": member.user_id,
                "subject": principal.subject,
                "display_name": own_name,
            },
            "workspace": {
                "id": workspace_id,
                "name": row["name"],
                "role": member.role,
                "membership_version": row["version"],
            },
            "projects": projects,
            "work": work,
            "sources": sources,
            "notes": notes,
            "feedback": feedback,
            "ai": ai,
            "gmail": gmail,
            "calendar": calendar,
            "slack": slack,
            "gmail_drafts": drafts,
        }


def export_filename(workspace_id: UUID, now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    return f"flowpilot-export-{workspace_id}-{stamp}.json"
