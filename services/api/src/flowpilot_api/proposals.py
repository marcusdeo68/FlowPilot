"""Private manual-source review. No connector, inference or action execution."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection, Engine, text

from flowpilot_api.access import Membership, Visibility
from flowpilot_api.member_context import resolve_member
from flowpilot_api.notes import NoteNotFound
from flowpilot_api.repository import InvalidTransition, VersionConflict
from flowpilot_api.work import Task
from flowpilot_api.work_service import Principal, SourceNotFound, WorkService

Decision = Literal["accept", "dismiss"]
State = Literal["pending_review", "accepted", "dismissed"]


class ProposalNotFound(Exception):
    pass


class ReviewConflict(Exception):
    """Reload the proposal before deciding again."""


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expected_version: int = Field(ge=1, strict=True)


class Correction(Revision):
    title: str = Field(min_length=1, max_length=200)
    due_date: date | None

    @field_validator("title")
    @classmethod
    def canonical_title(cls, value: str) -> str:
        return Task(title=value).title


class Review(Revision):
    decision: Decision


@dataclass(frozen=True)
class Proposal:
    id: UUID
    source_id: UUID
    candidate: int  # 0, or 1 to 5 for an AI suggestion from an email (0114).
    title: str
    due_date: date | None
    state: State
    version: int
    work_id: UUID | None
    updated_at: datetime


def member_for(c: Connection, p: Principal, ws: UUID, *, write: bool) -> Membership:
    return resolve_member(c, issuer=p.issuer, subject=p.subject, workspace_id=ws, write=write)


def scope(member: Membership) -> dict:
    return {"ws": member.workspace_id, "owner": member.user_id}


def view(row) -> Proposal:
    return Proposal(**{field: row[field] for field in Proposal.__dataclass_fields__})


def record(c: Connection, member: Membership, proposal: Proposal, operation: str) -> None:
    c.execute(
        text("""INSERT INTO proposal_events(workspace_id, proposal_id, actor_id, version, operation)
            VALUES (:ws, :id, :owner, :version, :operation)"""),
        {**scope(member), "id": proposal.id, "version": proposal.version, "operation": operation},
    )


def propose(
    c: Connection,
    member: Membership,
    source: UUID,
    summary: str,
    *,
    due_date: date | None = None,
    candidate: int = 0,
) -> Proposal:
    """Insert this suggestion of a source, or return the existing one in its current state.

    Manual and note sources never pass ``due_date``; only the AI path does, after
    checking that the date is quoted in the source text (see ai_suggestions.postprocess).
    Only an imported email has a ``candidate`` other than 0.
    """
    args = {**scope(member), "source": source, "id": uuid4(), "candidate": candidate}
    # A bounded literal title, never an instruction or an inferred deadline.
    row = (
        c.execute(
            text("""INSERT INTO task_proposals
            (id, workspace_id, source_id, owner_id, title, due_date, candidate)
        VALUES (:id, :ws, :source, :owner, :title, :due, :candidate)
        ON CONFLICT DO NOTHING RETURNING *"""),
            {**args, "title": Task(title=summary[:200]).title, "due": due_date},
        )
        .mappings()
        .first()
    )
    if row is None:
        existing = (
            c.execute(
                text("""SELECT * FROM task_proposals WHERE workspace_id=:ws
            AND owner_id=:owner AND source_id=:source AND candidate=:candidate"""),
                args,
            )
            .mappings()
            .one()
        )
        return view(existing)
    proposal = view(row)
    record(c, member, proposal, "suggested")
    return proposal


def lookup(c: Connection, member: Membership, pid: UUID, *, lock: bool = False) -> Proposal:
    query = "SELECT * FROM task_proposals WHERE workspace_id=:ws AND owner_id=:owner AND id=:id"
    row = (
        c.execute(text(query + (" FOR UPDATE" if lock else "")), {**scope(member), "id": pid})
        .mappings()
        .first()
    )
    if row is None:
        raise ProposalNotFound
    return view(row)


def require_pending(proposal: Proposal, version: int) -> None:
    if proposal.version != version or proposal.state != "pending_review":
        raise ReviewConflict


class ProposalService:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.work = WorkService(engine)

    def suggest(self, p: Principal, ws: UUID, source: UUID) -> Proposal:
        with self.engine.begin() as c:
            member = member_for(c, p, ws, write=True)
            args = {**scope(member), "source": source}
            summary = c.execute(
                text(
                    # KEY SHARE waits for a concurrent source deletion (0095).
                    "SELECT summary FROM source_items WHERE workspace_id=:ws AND owner_id=:owner "
                    "AND id=:source FOR KEY SHARE"
                ),
                args,
            ).scalar_one_or_none()
            if summary is None:
                raise SourceNotFound
            return propose(c, member, source, summary)

    def suggest_from_note(
        self, p: Principal, ws: UUID, note_id: UUID, note_version: int
    ) -> Proposal:
        """Snapshot the author's current note version as a private source and propose a task."""
        with self.engine.begin() as c:
            # Resolve write access before the lookup so denied callers learn nothing about notes.
            member = member_for(c, p, ws, write=True)
            args = {**scope(member), "note": note_id, "note_version": note_version}
            # The row lock serializes retries and blocks concurrent edits until commit.
            note = (
                c.execute(
                    text("""SELECT body, archived, version FROM notes WHERE workspace_id=:ws
                AND owner_id=:owner AND id=:note FOR UPDATE"""),
                    args,
                )
                .mappings()
                .first()
            )
            if note is None:
                raise NoteNotFound
            if note["version"] != note_version:
                raise VersionConflict
            if note["archived"]:
                raise InvalidTransition
            existing = (
                c.execute(
                    text("""SELECT p.* FROM source_items s JOIN task_proposals p
                ON p.workspace_id=s.workspace_id AND p.source_id=s.id AND p.owner_id=s.owner_id
                WHERE s.workspace_id=:ws AND s.owner_id=:owner AND s.note_id=:note
                AND s.note_version=:note_version"""),
                    args,
                )
                .mappings()
                .first()
            )
            if existing is not None:
                return view(existing)
            body: str = note["body"]
            summary = body.strip()[:500].rstrip()
            source = self.work.insert_source(
                c,
                member,
                reference=f"note:{note_id}:v{note_version}",
                summary=summary,
                excerpt=body,
                note_id=note_id,
                note_version=note_version,
            )
            return propose(c, member, source, summary)

    def get(self, p: Principal, ws: UUID, pid: UUID) -> Proposal:
        with self.engine.begin() as c:
            return lookup(c, member_for(c, p, ws, write=False), pid)

    def for_source(self, p: Principal, ws: UUID, source: UUID) -> list[Proposal]:
        """Every suggestion of one of the caller's sources; an email can have several."""
        with self.engine.begin() as c:
            member = member_for(c, p, ws, write=False)
            args = {**scope(member), "source": source}
            if (
                c.execute(
                    text("""SELECT 1 FROM source_items WHERE workspace_id=:ws
                    AND owner_id=:owner AND id=:source"""),
                    args,
                ).first()
                is None
            ):
                raise SourceNotFound
            rows = c.execute(
                text("""SELECT * FROM task_proposals WHERE workspace_id=:ws
                AND owner_id=:owner AND source_id=:source ORDER BY candidate"""),
                args,
            ).mappings()
            return [view(row) for row in rows]

    def queue(self, p: Principal, ws: UUID, limit: int) -> list[Proposal]:
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as c:
            member = member_for(c, p, ws, write=False)
            rows = c.execute(
                text("""SELECT * FROM task_proposals WHERE workspace_id=:ws
                AND owner_id=:owner AND state='pending_review' ORDER BY updated_at DESC,id LIMIT :limit"""),
                {**scope(member), "limit": limit},
            ).mappings()
            return [view(row) for row in rows]

    def correct(self, p: Principal, ws: UUID, pid: UUID, edit: Correction) -> Proposal:
        with self.engine.begin() as c:
            member = member_for(c, p, ws, write=True)
            current = lookup(c, member, pid, lock=True)
            require_pending(current, edit.expected_version)
            if (current.title, current.due_date) == (edit.title, edit.due_date):
                raise ReviewConflict
            row = (
                c.execute(
                    text("""UPDATE task_proposals SET title=:title, due_date=:due,
                version=version+1, updated_at=now() WHERE workspace_id=:ws AND owner_id=:owner
                AND id=:id RETURNING *"""),
                    {**scope(member), "id": pid, "title": edit.title, "due": edit.due_date},
                )
                .mappings()
                .one()
            )
            updated = view(row)
            record(c, member, updated, "corrected")
            return updated

    def review(self, p: Principal, ws: UUID, pid: UUID, review: Review) -> Proposal:
        with self.engine.begin() as c:
            member = member_for(c, p, ws, write=True)
            current = lookup(c, member, pid, lock=True)
            require_pending(current, review.expected_version)
            work_id = None
            state = "dismissed"
            if review.decision == "accept":
                item = self.work.insert_authorized_work(
                    c,
                    member,
                    Task(title=current.title, due_date=current.due_date),
                    visibility=Visibility.PRIVATE,
                )
                c.execute(
                    text("""INSERT INTO evidence_links
                    (workspace_id, work_id, source_id, source_owner_id, visibility)
                    VALUES (:ws, :work, :source, :owner, 'private')"""),
                    {**scope(member), "work": item.id, "source": current.source_id},
                )
                work_id, state = item.id, "accepted"
            row = (
                c.execute(
                    text("""UPDATE task_proposals SET state=:state, work_id=:work,
                version=version+1, updated_at=now() WHERE workspace_id=:ws AND owner_id=:owner
                AND id=:id RETURNING *"""),
                    {**scope(member), "id": pid, "state": state, "work": work_id},
                )
                .mappings()
                .one()
            )
            updated = view(row)
            record(c, member, updated, state)
            return updated
