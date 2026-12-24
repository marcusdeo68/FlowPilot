"""Authorized PostgreSQL commands for synthetic work.

Only a verified authentication adapter may construct Principal for an API.
No request is permitted to assert its own issuer/subject or role.
"""

from dataclasses import dataclass, field, fields, replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator
from sqlalchemy import Connection, Engine, TextClause, bindparam, text

from flowpilot_api.access import (
    AccessDenied,
    EvidenceVisibility,
    Membership,
    Visibility,
    may_see_evidence,
    require_work_access,
    shared_evidence,
    visible_evidence,
)
from flowpilot_api.member_context import resolve_member
from flowpilot_api.recurrence import insert_next_occurrence, next_due
from flowpilot_api.repository import InvalidTransition, VersionConflict
from flowpilot_api.work import (
    UNFINISHED_TASK_STATUSES,
    Commitment,
    Event,
    EventScheduleChange,
    InvalidEventSchedule,
    InvalidRepeat,
    SeriesContinued,
    Task,
    TaskDetails,
    TaskPriority,
    TaskRepeat,
    TaskStatusFilter,
    WorkDetails,
    WorkItem,
    can_change_work_status,
)
from flowpilot_api.work_cursor import WorkSort, decode, encode, filter_fingerprint


@dataclass(frozen=True)
class Principal:
    issuer: str
    subject: str


class WorkNotFound(Exception):
    """Absent and inaccessible objects deliberately have the same result."""


class SourceNotFound(Exception):
    pass


class SourceInUse(Exception):
    """The source is task evidence, or a suggestion for it appeared meanwhile."""


class ProjectNotFound(Exception):
    pass


class ManualSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    reference: str = Field(min_length=1, max_length=300)
    summary: str = Field(min_length=1, max_length=500)
    excerpt: str = Field(min_length=1, max_length=2000)

    @field_validator("reference", "summary", "excerpt")
    @classmethod
    def meaningful_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Text cannot contain NUL characters")
        if not value.strip():
            raise ValueError("Text must not be blank")
        return value.strip()


@dataclass(frozen=True)
class StoredWork:
    id: UUID
    workspace_id: UUID
    creator_id: UUID
    owner_id: UUID
    visibility: Visibility
    version: int
    data: Commitment | Task | Event
    created_at: datetime
    updated_at: datetime
    project_id: UUID | None = None
    priority: TaskPriority | None = None
    # Checklist progress, recomputed from the step rows on every checklist write.
    checklist_total: int = 0
    checklist_done: int = 0
    # A task's repeat rule. The monthly anchor day and series link stay internal.
    repeat: TaskRepeat | None = None
    # True when the evidence endpoint would show this viewer at least one entry (0084).
    # Counts only evidence the viewer may see, never someone else's private links.
    has_evidence: bool = False


# Who may see an audit event, mirroring access.may_see_evidence with the event's actor
# as the source owner: an evidence_linked event for a private link (or one recorded
# before 0085, when the visibility was not stored) is shown only to its actor (0085).
VISIBLE_HISTORY_SQL = (
    "(operation <> 'evidence_linked' OR actor_id = :user"
    " OR COALESCE(evidence_visibility, 'private') <> 'private')"
)
# Evidence links this viewer may see, applied before a cap counts them (0085).
VISIBLE_EVIDENCE_SQL = "(e.source_owner_id = :user OR e.visibility <> 'private')"


@dataclass(frozen=True)
class TransitionResult(StoredWork):
    """A status change, plus the next occurrence created by completing a repeating task."""

    next_occurrence: StoredWork | None = None


@dataclass(frozen=True)
class WorkspaceProject:
    id: UUID
    name: str


@dataclass(frozen=True)
class WorkPage:
    items: list[StoredWork]
    next_after: UUID | None


@dataclass(frozen=True)
class SortedWorkPage:
    """A page of tasks in due-date or priority order (0070). A null cursor ends the list."""

    items: list[StoredWork]
    next_cursor: str | None


@dataclass(frozen=True)
class DueTasks:
    items: list[StoredWork]
    has_more: bool


@dataclass(frozen=True)
class UpcomingEvents:
    items: list[StoredWork]
    has_more: bool


@dataclass(frozen=True)
class WeekAgenda:
    """Unfinished tasks due in a local week, and scheduled events overlapping it (0067)."""

    tasks: list[StoredWork]
    events: list[StoredWork]
    more_tasks: bool
    more_events: bool


@dataclass(frozen=True)
class SharePreview:
    item: StoredWork
    evidence: list[dict[str, str]]
    project_name: str | None = None
    checklist: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TaskReminder:
    id: UUID
    title: str
    due_date: date


@dataclass(frozen=True)
class EventReminder:
    id: UUID
    title: str
    starts_at: datetime


@dataclass(frozen=True)
class ReminderCandidates:
    tasks: list[TaskReminder]
    events: list[EventReminder]
    has_more: bool


ReminderCategory = Literal["tasks", "events", "both"]
ReminderTaskPriority = Literal["all", "high"]


class _StoredWorkPayload(RootModel[WorkItem]):
    """Validate a database projection against the same tagged union used by the API."""


def _stored(row) -> StoredWork:
    fields = {
        "kind": row["kind"],
        "title": row["title"],
        "description": row["description"],
        "status": row["status"],
    }
    if row["kind"] == "event":
        keys = ("starts_at", "ends_at", "time_zone", "start_date", "end_date")
        fields.update({key: row[key] for key in keys})
    else:
        fields["due_date"] = row["due_date"]
    return StoredWork(
        id=row["id"],
        workspace_id=row["workspace_id"],
        creator_id=row["creator_id"],
        owner_id=row["owner_id"],
        visibility=Visibility(row["visibility"]),
        version=row["version"],
        data=_StoredWorkPayload.model_validate(fields).root,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        project_id=row.get("project_id"),
        priority=(row.get("task_priority") or "normal") if row["kind"] == "task" else None,
        checklist_total=row.get("checklist_total") or 0,
        checklist_done=row.get("checklist_done") or 0,
        repeat=(
            TaskRepeat(unit=row["repeat_unit"], interval=row["repeat_interval"])
            if row.get("repeat_unit")
            else None
        ),
    )


def _repeat_day(repeat: TaskRepeat | None, due_date: date | None) -> int | None:
    """Validate a rule against its task and return the monthly anchor day."""
    if repeat is None:
        return None
    if due_date is None:
        raise InvalidRepeat("A repeating task needs a due date")
    return due_date.day if repeat.unit == "monthly" else None


def _page_filters(
    *,
    visibility: Visibility | None,
    task_status: TaskStatusFilter | None,
    project_id: UUID | None,
    priority: TaskPriority | None,
    q: str,
) -> tuple[str, dict[str, object], bool]:
    """The optional work-page filters as fixed SQL with bound values.

    Returns the SQL, its parameters, and whether it uses the expanding
    ``:unfinished`` parameter (see ``_filtered_text``).
    """
    sql, params, unfinished = "", {}, False
    if visibility is not None:
        sql += " AND visibility = :visibility"
        params["visibility"] = visibility
    if task_status == "unfinished":
        sql += " AND kind = 'task' AND status IN :unfinished"
        params["unfinished"] = UNFINISHED_TASK_STATUSES
        unfinished = True
    elif task_status == "unfinished_work":
        # Fixed SQL: open, active and blocked tasks plus scheduled events (0105a).
        sql += " AND status NOT IN ('completed', 'canceled')"
    elif task_status is not None:
        sql += " AND kind = 'task' AND status = :task_status"
        params["task_status"] = task_status
    if project_id is not None:
        sql += " AND project_id = :project"
        params["project"] = project_id
    if priority is not None:
        sql += " AND kind = 'task' AND COALESCE(task_priority, 'normal') = :priority"
        params["priority"] = priority
    title_query = q.strip()
    if title_query:
        sql += " AND strpos(lower(title), lower(:title_query)) > 0"
        params["title_query"] = title_query
    return sql, params, unfinished


def _filtered_text(sql: str, unfinished: bool) -> TextClause:
    statement = text(sql)
    return (
        statement.bindparams(bindparam("unfinished", expanding=True)) if unfinished else statement
    )


# Sort keys for sorted work pages (0070). ORDER BY and the cursor condition both use
# these exact expressions, so a page continues where the last one stopped. Dated tasks
# come first (false sorts before true), and a missing due date compares as 9999-12-31.
_DUE_KEY = "due_date IS NULL, COALESCE(due_date, DATE '9999-12-31')"
_PRIORITY_RANK = "CASE task_priority WHEN 'high' THEN 0 WHEN 'low' THEN 2 ELSE 1 END"
_SORT_KEYS: dict[str, str] = {"due": _DUE_KEY, "priority": _PRIORITY_RANK + ", " + _DUE_KEY}


def _has_successor(connection: Connection, workspace_id: UUID, work_id: UUID) -> bool:
    """Whether completing this task already created its next occurrence."""
    return bool(
        connection.execute(
            text("""SELECT EXISTS(SELECT 1 FROM work_items
                WHERE workspace_id = :workspace AND recurrence_previous_id = :id)"""),
            {"workspace": workspace_id, "id": work_id},
        ).scalar_one()
    )


def delete_source_rows(
    connection: Connection,
    workspace_id: UUID,
    user_id: UUID,
    source_id: UUID,
    *,
    keep_unresolved_reply: bool = False,
) -> None:
    """Delete an owner's unused source in the caller's transaction (0095).

    The caller has checked that the owner may write in the workspace. Locks follow
    ``review()``: the suggestions first, then the source. With
    ``keep_unresolved_reply``, a source whose reply draft is saving or uncertain is
    in use: the reply may be in Gmail (0122). A save locks the source before writing
    "saving", so the check after the source lock sees every save that has started.
    """
    args = {"workspace": workspace_id, "user": user_id, "id": source_id}
    proposals = list(
        connection.execute(
            text("""SELECT id FROM task_proposals WHERE workspace_id = :workspace
                AND owner_id = :user AND source_id = :id ORDER BY id FOR UPDATE"""),
            args,
        ).scalars()
    )
    if (
        connection.execute(
            text("""SELECT id FROM source_items WHERE workspace_id = :workspace
            AND owner_id = :user AND id = :id FOR UPDATE"""),
            args,
        ).first()
        is None
    ):
        raise SourceNotFound
    in_use = connection.execute(
        text("""SELECT EXISTS (SELECT 1 FROM evidence_links
                WHERE workspace_id = :workspace AND source_id = :id)
            OR EXISTS (SELECT 1 FROM task_proposals
                WHERE workspace_id = :workspace AND source_id = :id
                AND id <> ALL(CAST(:locked AS uuid[])))
            OR (:keep AND EXISTS (SELECT 1 FROM reply_drafts
                WHERE workspace_id = :workspace AND source_id = :id
                AND state IN ('saving', 'uncertain')))"""),
        {**args, "locked": proposals, "keep": keep_unresolved_reply},
    ).scalar_one()
    if in_use:
        # Evidence, or a suggestion made after the first lookup: reload first.
        raise SourceInUse
    # The database checks this grant and allows deleting only this source's history.
    connection.execute(
        text("""INSERT INTO erasure_grants (scope, workspace_id, user_id, source_id)
            VALUES ('source', :workspace, :user, :id)"""),
        args,
    )
    if proposals:
        connection.execute(
            text("""DELETE FROM proposal_events
                WHERE workspace_id = :workspace AND proposal_id = ANY(:proposals)"""),
            {**args, "proposals": proposals},
        )
        connection.execute(
            text("""DELETE FROM task_proposals WHERE workspace_id = :workspace
                AND owner_id = :user AND id = ANY(:proposals)"""),
            {**args, "proposals": proposals},
        )
    connection.execute(
        text("DELETE FROM audit_events WHERE workspace_id = :workspace AND source_id = :id"),
        args,
    )
    connection.execute(
        text("""DELETE FROM source_items WHERE workspace_id = :workspace
            AND owner_id = :user AND id = :id"""),
        args,
    )
    connection.execute(
        text("DELETE FROM erasure_grants WHERE transaction_id = pg_current_xact_id()")
    )


class WorkService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def _member(
        self,
        connection: Connection,
        principal: Principal,
        workspace_id: UUID,
        *,
        write: bool = False,
    ) -> Membership:
        return resolve_member(
            connection,
            issuer=principal.issuer,
            subject=principal.subject,
            workspace_id=workspace_id,
            write=write,
        )

    def _work(
        self,
        connection: Connection,
        member: Membership,
        work_id: UUID,
        *,
        write: bool = False,
        read_lock: bool = False,
    ) -> StoredWork:
        query = """SELECT * FROM work_items WHERE workspace_id = :workspace AND id = :id
                   AND (visibility = 'workspace' OR creator_id = :user)"""
        if write:
            query += " FOR UPDATE"
        elif read_lock:
            query += " FOR SHARE"
        row = (
            connection.execute(
                text(query),
                {"workspace": member.workspace_id, "id": work_id, "user": member.user_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise WorkNotFound
        item = _stored(row)
        require_work_access(
            member, item.workspace_id, item.creator_id, item.visibility, write=write
        )
        return item

    def _with_evidence(
        self, connection: Connection, member: Membership, items: list[StoredWork]
    ) -> list[StoredWork]:
        """Set has_evidence for this viewer with one query per response, not per item."""
        if not items:
            return items
        rows = connection.execute(
            text("""SELECT DISTINCT e.work_id, e.visibility, s.owner_id
                FROM evidence_links e JOIN source_items s ON s.workspace_id = e.workspace_id
                    AND s.id = e.source_id AND s.owner_id = e.source_owner_id
                WHERE e.workspace_id = :workspace AND e.work_id = ANY(:ids)"""),
            {"workspace": member.workspace_id, "ids": [item.id for item in items]},
        ).mappings()
        visible = {
            row["work_id"]
            for row in rows
            if may_see_evidence(
                member,
                member.workspace_id,
                row["owner_id"],
                EvidenceVisibility(row["visibility"]),
            )
        }
        return [replace(item, has_evidence=item.id in visible) for item in items]

    def _one_with_evidence(
        self, connection: Connection, member: Membership, item: StoredWork
    ) -> StoredWork:
        return self._with_evidence(connection, member, [item])[0]

    def _audit(
        self, connection, member, item, operation, from_status=None, *, evidence_visibility=None
    ):
        connection.execute(
            text("""
            INSERT INTO audit_events
                (id, workspace_id, work_id, actor_id, operation, from_status, to_status, version,
                 evidence_visibility)
            VALUES (:id, :workspace, :work, :actor, :operation, :before, :after, :version,
                    :evidence_visibility)
        """),
            {
                "id": uuid4(),
                "workspace": member.workspace_id,
                "work": item.id,
                "actor": member.user_id,
                "operation": operation,
                "before": from_status,
                "after": item.data.status,
                "version": item.version,
                "evidence_visibility": evidence_visibility,
            },
        )

    def _project_name(self, connection: Connection, workspace_id: UUID, project_id: UUID) -> str:
        name = connection.execute(
            text(
                "SELECT name FROM workspace_projects WHERE workspace_id = :workspace AND id = :id"
            ),
            {"workspace": workspace_id, "id": project_id},
        ).scalar_one_or_none()
        if name is None:
            raise ProjectNotFound
        return name

    def list_projects(self, principal: Principal, workspace_id: UUID) -> list[WorkspaceProject]:
        with self.engine.begin() as connection:
            self._member(connection, principal, workspace_id)
            rows = connection.execute(
                text("""SELECT id, name FROM workspace_projects WHERE workspace_id = :workspace
                    ORDER BY lower(name), id"""),
                {"workspace": workspace_id},
            ).mappings()
            return [WorkspaceProject(row["id"], row["name"]) for row in rows]

    def create_project(
        self, principal: Principal, workspace_id: UUID, name: str
    ) -> WorkspaceProject:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            project = WorkspaceProject(uuid4(), name)
            connection.execute(
                text("""INSERT INTO workspace_projects (workspace_id, id, name, created_by)
                    VALUES (:workspace, :id, :name, :actor)"""),
                {
                    "workspace": workspace_id,
                    "id": project.id,
                    "name": name,
                    "actor": member.user_id,
                },
            )
            return project

    def create_work(
        self,
        principal: Principal,
        workspace_id: UUID,
        data: Commitment | Task | Event,
        *,
        visibility: Visibility = Visibility.PRIVATE,
        project_id: UUID | None = None,
        priority: TaskPriority = "normal",
        repeat: TaskRepeat | None = None,
    ) -> StoredWork:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            return self.insert_authorized_work(
                connection,
                member,
                data,
                visibility=visibility,
                project_id=project_id,
                priority=priority,
                repeat=repeat,
            )

    def insert_authorized_work(
        self,
        connection: Connection,
        member: Membership,
        data: Commitment | Task | Event,
        *,
        visibility: Visibility,
        project_id: UUID | None = None,
        priority: TaskPriority = "normal",
        repeat: TaskRepeat | None = None,
    ) -> StoredWork:
        """Insert and audit using the caller's already-authorized transaction."""
        if visibility not in (Visibility.PRIVATE, Visibility.WORKSPACE):
            raise ValueError("Invalid visibility")
        initial = {"task": "open", "commitment": "detected", "event": "scheduled"}
        if data.status != initial[data.kind]:
            raise InvalidTransition("Creation requires the initial state")
        if not isinstance(data, Task) and priority != "normal":
            raise InvalidTransition("Only tasks can have a priority")
        workspace_id = member.workspace_id
        if project_id is not None:
            if not isinstance(data, Task):
                raise InvalidTransition("Only tasks can belong to projects")
            self._project_name(connection, workspace_id, project_id)
        if repeat is not None and not isinstance(data, Task):
            raise InvalidRepeat("Only tasks can repeat")
        repeat_day = _repeat_day(repeat, getattr(data, "due_date", None))
        values = {
            "id": uuid4(),
            "workspace": workspace_id,
            "user": member.user_id,
            "kind": data.kind,
            "title": data.title,
            "description": data.description,
            "status": data.status,
            "visibility": visibility,
            "due_date": getattr(data, "due_date", None),
            "starts_at": getattr(data, "starts_at", None),
            "ends_at": getattr(data, "ends_at", None),
            "time_zone": getattr(data, "time_zone", None),
            "start_date": getattr(data, "start_date", None),
            "end_date": getattr(data, "end_date", None),
            "project": project_id,
            "priority": None if priority == "normal" else priority,
            "repeat_unit": repeat.unit if repeat else None,
            "repeat_interval": repeat.interval if repeat else None,
            "repeat_day": repeat_day,
        }
        row = (
            connection.execute(
                text("""
            INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
                description, status, visibility, due_date, starts_at, ends_at, time_zone, project_id,
                task_priority, repeat_unit, repeat_interval, repeat_day, start_date, end_date)
            VALUES (:id, :workspace, :user, :user, :kind, :title, :description, :status,
                :visibility, :due_date, :starts_at, :ends_at, :time_zone, :project, :priority,
                :repeat_unit, :repeat_interval, :repeat_day, :start_date, :end_date)
            RETURNING *
        """),
                values,
            )
            .mappings()
            .one()
        )
        item = _stored(row)
        self._audit(connection, member, item, "created")
        return item

    def get_work(self, principal: Principal, workspace_id: UUID, work_id: UUID) -> StoredWork:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            return self._one_with_evidence(
                connection, member, self._work(connection, member, work_id)
            )

    def list_work(
        self, principal: Principal, workspace_id: UUID, *, limit: int = 50
    ) -> list[StoredWork]:
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            rows = connection.execute(
                text("""SELECT * FROM work_items
                WHERE workspace_id = :workspace AND (visibility = 'workspace' OR creator_id = :user)
                ORDER BY updated_at DESC, id LIMIT :limit"""),
                {"workspace": workspace_id, "user": member.user_id, "limit": limit},
            ).mappings()
            return self._with_evidence(connection, member, [_stored(row) for row in rows])

    def list_work_page(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        limit: int = 50,
        after: UUID | None = None,
        kind: Literal["event"] | None = None,
        visibility: Visibility | None = None,
        q: str = "",
        task_status: TaskStatusFilter | None = None,
        project_id: UUID | None = None,
        priority: TaskPriority | None = None,
    ) -> WorkPage:
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            filters, params, unfinished = _page_filters(
                visibility=visibility,
                task_status=task_status,
                project_id=project_id,
                priority=priority,
                q=q,
            )
            params.update(workspace=workspace_id, user=member.user_id, limit=limit + 1)
            boundary = (" AND kind = 'event'" if kind == "event" else "") + filters
            if after is not None:
                pivot = self._work(connection, member, after)
                if (kind is not None and pivot.data.kind != kind) or (
                    visibility is not None and pivot.visibility != visibility
                ):
                    raise WorkNotFound
                boundary += " AND (created_at, id) < (:created, :after)"
                params.update(created=pivot.created_at, after=pivot.id)
            rows = (
                connection.execute(
                    _filtered_text(
                        """SELECT * FROM work_items WHERE workspace_id=:workspace
                    AND (visibility='workspace' OR creator_id=:user)"""
                        + boundary
                        + " ORDER BY created_at DESC, id DESC LIMIT :limit",
                        unfinished,
                    ),
                    params,
                )
                .mappings()
                .all()
            )
            items = self._with_evidence(connection, member, [_stored(row) for row in rows[:limit]])
            return WorkPage(items, items[-1].id if len(rows) > limit else None)

    def list_sorted_work_page(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        sort: WorkSort,
        limit: int = 50,
        cursor: str | None = None,
        visibility: Visibility | None = None,
        q: str = "",
        task_status: TaskStatusFilter | None = None,
        project_id: UUID | None = None,
        priority: TaskPriority | None = None,
    ) -> SortedWorkPage:
        """Tasks in due-date or priority order, continued by a value cursor (0070).

        Due: dated tasks by date, then undated ones. Priority: High, Normal, Low, each in
        due order. Ties: newest first, then ID. The ORDER BY and the cursor condition use
        the same key expressions, so every eligible row appears once in a traversal that
        nothing changes. Read-only: no lock and no audit.
        """
        if sort not in _SORT_KEYS:
            raise ValueError("Unknown sort")
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as connection:
            # Membership first: a non-member learns nothing about cursors or filters.
            member = self._member(connection, principal, workspace_id)
            fingerprint = filter_fingerprint(
                workspace_id,
                sort,
                visibility=visibility.value if visibility is not None else None,
                task_status=task_status,
                project_id=project_id,
                priority=priority,
                q=q,
            )
            filters, params, unfinished = _page_filters(
                visibility=visibility,
                task_status=task_status,
                project_id=project_id,
                priority=priority,
                q=q,
            )
            params.update(workspace=workspace_id, user=member.user_id, limit=limit + 1)
            key = _SORT_KEYS[sort]
            boundary = filters
            if cursor is not None:
                position = decode(cursor, sort, fingerprint)
                values = ":c_missing, :c_due"
                if sort == "priority":
                    values = ":c_rank, " + values
                    params["c_rank"] = position.priority_rank
                boundary += f""" AND (({key}) > ({values}) OR (({key}) = ({values})
                    AND (created_at, id) < (:c_created, :c_id)))"""
                params.update(
                    c_missing=position.due_missing,
                    c_due=position.due_key,
                    c_created=position.created_at,
                    c_id=position.id,
                )
            rows = (
                connection.execute(
                    _filtered_text(
                        """SELECT * FROM work_items WHERE workspace_id = :workspace
                        AND (visibility = 'workspace' OR creator_id = :user) AND kind = 'task'"""
                        + boundary
                        + f" ORDER BY {key}, created_at DESC, id DESC LIMIT :limit",
                        unfinished,
                    ),
                    params,
                )
                .mappings()
                .all()
            )
            items = self._with_evidence(connection, member, [_stored(row) for row in rows[:limit]])
            next_cursor = None
            if len(rows) > limit:
                last = items[-1]
                next_cursor = encode(
                    sort,
                    fingerprint,
                    priority=last.priority,
                    due_date=None if isinstance(last.data, Event) else last.data.due_date,
                    created_at=last.created_at,
                    work_id=last.id,
                )
            return SortedWorkPage(items, next_cursor)

    def list_due_tasks(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        limit: int = 20,
        from_date: date | None = None,
    ) -> DueTasks:
        page = self.list_due_page(principal, workspace_id, limit=limit, from_date=from_date)
        return DueTasks(page.items, page.next_after is not None)

    def list_due_page(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        limit: int = 5,
        from_date: date | None = None,
        after: tuple[UUID, int] | None = None,
    ) -> WorkPage:
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            boundary = " AND due_date >= :from_date" if from_date is not None else ""
            params = {
                "workspace": workspace_id,
                "user": member.user_id,
                "unfinished": UNFINISHED_TASK_STATUSES,
                "limit": limit + 1,
                "from_date": from_date,
            }
            if after is not None:
                work_id, version = after
                pivot = self._work(connection, member, work_id, read_lock=True)
                task = pivot.data
                if (
                    not isinstance(task, Task)
                    or task.due_date is None
                    or task.status not in UNFINISHED_TASK_STATUSES
                    or pivot.version != version
                    or (from_date is not None and task.due_date < from_date)
                ):
                    raise WorkNotFound
                boundary += """ AND (due_date > :cursor_date OR (
                    due_date = :cursor_date AND (created_at, id) < (:cursor_created, :cursor_id)
                ))"""
                params.update(
                    cursor_date=task.due_date, cursor_created=pivot.created_at, cursor_id=pivot.id
                )
            rows = (
                connection.execute(
                    text(
                        """SELECT * FROM work_items WHERE workspace_id = :workspace
                        AND (visibility = 'workspace' OR creator_id = :user)
                        AND kind = 'task' AND due_date IS NOT NULL AND status IN :unfinished"""
                        + boundary
                        + " ORDER BY due_date ASC, created_at DESC, id DESC LIMIT :limit"
                    ).bindparams(bindparam("unfinished", expanding=True)),
                    params,
                )
                .mappings()
                .all()
            )
            items = self._with_evidence(connection, member, [_stored(row) for row in rows[:limit]])
            return WorkPage(items, items[-1].id if len(rows) > limit else None)

    def list_upcoming_events(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        limit: int = 5,
        local_date: date | None = None,
    ) -> UpcomingEvents:
        """The next seven days. All-day events follow the viewer's date, if it is given."""
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            rows = (
                connection.execute(
                    text("""SELECT * FROM work_items WHERE workspace_id = :workspace
                        AND (visibility = 'workspace' OR creator_id = :user)
                        AND kind = 'event' AND status = 'scheduled'
                        AND CASE WHEN start_date IS NULL OR CAST(:day AS date) IS NULL
                            THEN ends_at > CURRENT_TIMESTAMP
                                AND starts_at < CURRENT_TIMESTAMP + INTERVAL '168 hours'
                            ELSE end_date > :day AND start_date <= CAST(:day AS date) + 7 END
                        ORDER BY starts_at ASC, id ASC LIMIT :limit"""),
                    {
                        "workspace": workspace_id,
                        "user": member.user_id,
                        "limit": limit + 1,
                        "day": local_date,
                    },
                )
                .mappings()
                .all()
            )
            events = self._with_evidence(connection, member, [_stored(row) for row in rows[:limit]])
            return UpcomingEvents(events, len(rows) > limit)

    def list_schedule(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        limit: int = 20,
        after: tuple[UUID, int] | None = None,
        local_date: date | None = None,
    ) -> WorkPage:
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            params: dict[str, object] = {
                "workspace": workspace_id,
                "user": member.user_id,
                "limit": limit + 1,
                "day": local_date,
            }
            boundary = ""
            if after is not None:
                work_id, version = after
                # Keep the validated start time stable until the page query finishes.
                pivot = self._work(connection, member, work_id, read_lock=True)
                if not isinstance(pivot.data, Event) or (
                    pivot.data.status != "scheduled" or pivot.version != version
                ):
                    raise WorkNotFound
                boundary = " AND (starts_at, id) > (:starts, :after)"
                params.update(starts=pivot.data.starts_at, after=pivot.id)
            rows = (
                connection.execute(
                    text(
                        """SELECT * FROM work_items WHERE workspace_id = :workspace
                        AND (visibility = 'workspace' OR creator_id = :user)
                        AND kind = 'event' AND status = 'scheduled'
                        AND CASE WHEN start_date IS NULL OR CAST(:day AS date) IS NULL
                            THEN ends_at > statement_timestamp() ELSE end_date > :day END"""
                        + boundary
                        + " ORDER BY starts_at ASC, id ASC LIMIT :limit"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
            items = self._with_evidence(connection, member, [_stored(row) for row in rows[:limit]])
            return WorkPage(items, items[-1].id if len(rows) > limit else None)

    def list_week(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        start_date: date,
        window_start: datetime,
        window_end: datetime,
        limit: int = 100,
    ) -> WeekAgenda:
        """Read one local week. The browser supplies the local dates and the instant window.

        Tasks match the seven calendar days from ``start_date``. Events match the half-open
        window: they start before ``window_end`` and end after ``window_start``. All-day
        events match and sort by their dates, whatever zone they came from. The server
        never needs the viewer's time zone. The two reads use separate statement snapshots.
        """
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100")
        if window_start.utcoffset() is None or window_end.utcoffset() is None:
            raise ValueError("Week window times need a UTC offset")
        if window_end <= window_start:
            raise ValueError("The week window must end after it starts")
        last_day = start_date + timedelta(days=6)
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            params = {"workspace": workspace_id, "user": member.user_id, "limit": limit + 1}
            tasks = (
                connection.execute(
                    text("""SELECT * FROM work_items WHERE workspace_id = :workspace
                        AND (visibility = 'workspace' OR creator_id = :user)
                        AND kind = 'task' AND status IN :unfinished
                        AND due_date BETWEEN :first_day AND :last_day
                        ORDER BY due_date ASC, created_at DESC, id DESC LIMIT :limit""").bindparams(
                        bindparam("unfinished", expanding=True)
                    ),
                    {
                        **params,
                        "unfinished": UNFINISHED_TASK_STATUSES,
                        "first_day": start_date,
                        "last_day": last_day,
                    },
                )
                .mappings()
                .all()
            )
            events = (
                connection.execute(
                    text("""SELECT * FROM work_items WHERE workspace_id = :workspace
                        AND (visibility = 'workspace' OR creator_id = :user)
                        AND kind = 'event' AND status = 'scheduled'
                        AND CASE WHEN start_date IS NULL
                            THEN starts_at < :window_end AND ends_at > :window_start
                            ELSE start_date <= :last_day AND end_date > :first_day END
                        ORDER BY COALESCE(CAST(:window_start AS timestamptz)
                            + (start_date - CAST(:first_day AS date)) * INTERVAL '24 hours',
                            starts_at) ASC, id ASC LIMIT :limit"""),
                    {
                        **params,
                        "window_start": window_start,
                        "window_end": window_end,
                        "first_day": start_date,
                        "last_day": last_day,
                    },
                )
                .mappings()
                .all()
            )
            shown = self._with_evidence(
                connection,
                member,
                [_stored(row) for row in tasks[:limit]] + [_stored(row) for row in events[:limit]],
            )
            shown_tasks = min(len(tasks), limit)
            return WeekAgenda(
                shown[:shown_tasks],
                shown[shown_tasks:],
                len(tasks) > limit,
                len(events) > limit,
            )

    def reminder_candidates(
        self,
        principal: Principal,
        workspace_id: UUID,
        *,
        local_date: date,
        category: ReminderCategory = "both",
        event_lead_minutes: int = 15,
        task_priority: ReminderTaskPriority = "all",
        task_lead_days: int = 0,
    ) -> ReminderCandidates:
        if not 5 <= event_lead_minutes <= 60:
            raise ValueError("Event lead time must be between 5 and 60 minutes")
        if not 0 <= task_lead_days <= 7:
            raise ValueError("Task reminder lead must be between 0 and 7 days")
        if local_date > date.max - timedelta(days=task_lead_days):
            raise ValueError("Task reminder dates must end by 9999-12-31")
        # Due-task reminders cover the local date and up to a week ahead (0090).
        last_day = local_date + timedelta(days=task_lead_days)
        limit = 5
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            params = {"workspace": workspace_id, "user": member.user_id, "limit": limit + 1}
            tasks = (
                []
                if category == "events"
                else connection.execute(
                    text("""SELECT id, title, due_date FROM work_items
                    WHERE workspace_id = :workspace AND (visibility = 'workspace' OR creator_id = :user)
                    AND kind = 'task' AND status IN :unfinished
                    AND due_date BETWEEN :local_date AND :last_day
                    AND (:task_priority = 'all' OR task_priority = :task_priority)
                    ORDER BY due_date, created_at, id LIMIT :limit""").bindparams(
                        bindparam("unfinished", expanding=True)
                    ),
                    {
                        **params,
                        "local_date": local_date,
                        "last_day": last_day,
                        "unfinished": UNFINISHED_TASK_STATUSES,
                        "task_priority": task_priority,
                    },
                ).all()
            )
            events = (
                []
                if category == "tasks"
                else connection.execute(
                    text("""SELECT id, title, starts_at FROM work_items
                    WHERE workspace_id = :workspace AND (visibility = 'workspace' OR creator_id = :user)
                    AND kind = 'event' AND status = 'scheduled'
                    AND start_date IS NULL  -- An all-day event has no start time (0150).
                    AND starts_at > statement_timestamp()
                    AND starts_at <= statement_timestamp() + make_interval(mins => :event_lead_minutes)
                    ORDER BY starts_at, id LIMIT :limit"""),
                    {**params, "event_lead_minutes": event_lead_minutes},
                ).all()
            )
            return ReminderCandidates(
                [TaskReminder(row.id, row.title, row.due_date) for row in tasks[:limit]],
                [
                    EventReminder(row.id, row.title, row.starts_at.astimezone(UTC))
                    for row in events[:limit]
                ],
                len(tasks) > limit or len(events) > limit,
            )

    def edit_task(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        *,
        details: TaskDetails,
        expected_version: int,
    ) -> StoredWork:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            current = self._work(connection, member, work_id, write=True)
            if not isinstance(current.data, Task):
                raise WorkNotFound
            if current.creator_id != member.user_id:
                raise AccessDenied
            if current.version != expected_version:
                raise VersionConflict
            project_id = (
                details.project_id
                if "project_id" in details.model_fields_set
                else current.project_id
            )
            if project_id is not None and project_id != current.project_id:
                self._project_name(connection, workspace_id, project_id)
            priority = (
                details.priority if "priority" in details.model_fields_set else current.priority
            )
            repeat = details.repeat if "repeat" in details.model_fields_set else current.repeat
            repeat_day = _repeat_day(repeat, details.due_date)
            if (
                repeat is not None
                and repeat != current.repeat
                and current.data.status in ("completed", "canceled")
            ):
                raise InvalidTransition("Finished tasks cannot start repeating")
            # A reopened task whose series already continued keeps no rule (0066), so
            # a new or changed rule would start a second series. Change it on the
            # next occurrence instead.
            if (
                repeat is not None
                and repeat != current.repeat
                and _has_successor(connection, workspace_id, work_id)
            ):
                raise SeriesContinued
            if (
                current.data.title == details.title
                and current.data.description == details.description
                and current.data.due_date == details.due_date
                and current.project_id == project_id
                and current.priority == priority
                and current.repeat == repeat
            ):
                return self._one_with_evidence(connection, member, current)
            # A monthly anchor survives edits that keep a monthly rule and the due date
            # (even when the interval changes), so a series that moved from Jan 31 to
            # Feb 28 still returns to the 31st or the month's last day.
            keep_anchor = (
                repeat is not None
                and current.repeat is not None
                and repeat.unit == "monthly"
                and current.repeat.unit == "monthly"
                and current.data.due_date == details.due_date
            )
            row = (
                connection.execute(
                    text("""UPDATE work_items SET title = :title, description = :description,
                    due_date = :due_date, project_id = :project, task_priority = :priority,
                    repeat_unit = :repeat_unit, repeat_interval = :repeat_interval,
                    repeat_day = CASE WHEN :keep_anchor THEN repeat_day ELSE :repeat_day END,
                    version = version + 1, updated_at = now()
                    WHERE workspace_id = :workspace AND id = :id AND version = :version
                    RETURNING *"""),
                    {
                        "title": details.title,
                        "description": details.description,
                        "due_date": details.due_date,
                        "project": project_id,
                        "priority": None if priority == "normal" else priority,
                        "repeat_unit": repeat.unit if repeat else None,
                        "repeat_interval": repeat.interval if repeat else None,
                        "repeat_day": repeat_day,
                        "keep_anchor": keep_anchor,
                        "workspace": workspace_id,
                        "id": work_id,
                        "version": expected_version,
                    },
                )
                .mappings()
                .one()
            )
            updated = _stored(row)
            self._audit(connection, member, updated, "details_changed")
            return self._one_with_evidence(connection, member, updated)

    def edit_event(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        *,
        details: WorkDetails,
        schedule: EventScheduleChange | None,
        expected_version: int,
    ) -> StoredWork:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            current = self._work(connection, member, work_id, write=True)
            if not isinstance(current.data, Event):
                raise WorkNotFound
            if current.creator_id != member.user_id:
                raise AccessDenied
            if current.version != expected_version:
                raise VersionConflict
            if current.data.status != "scheduled":
                raise InvalidTransition
            starts_at = current.data.starts_at.astimezone(UTC)
            ends_at = current.data.ends_at.astimezone(UTC)
            time_zone = current.data.time_zone
            previous = {
                "title": current.data.title,
                "description": current.data.description,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "time_zone": time_zone,
                "start_date": current.data.start_date,
                "end_date": current.data.end_date,
            }
            if schedule is not None:
                if current.data.start_date is not None:
                    raise InvalidEventSchedule(
                        "The dates of an all-day event cannot be changed here"
                    )
                if schedule.time_zone != time_zone and (
                    schedule.starts_at is None or schedule.ends_at is None
                ):
                    raise InvalidEventSchedule("Provide both times when changing time zone")
                starts_at = schedule.starts_at or starts_at
                ends_at = schedule.ends_at or ends_at
                time_zone = schedule.time_zone
                if ends_at <= starts_at:
                    raise InvalidEventSchedule("Event end must follow start")
            changes = {
                **previous,
                "title": details.title,
                "description": details.description,
                "starts_at": starts_at,
                "ends_at": ends_at,
                "time_zone": time_zone,
            }
            if changes == previous:
                return self._one_with_evidence(connection, member, current)
            updated = self.update_event_row(connection, member, current, changes)
            return self._one_with_evidence(connection, member, updated)

    def lock_work(self, connection: Connection, member: Membership, work_id: UUID) -> StoredWork:
        """The caller's visible work, locked until their transaction ends."""
        return self._work(connection, member, work_id, write=True)

    def update_event_row(
        self, connection: Connection, member: Membership, current: StoredWork, changes: dict
    ) -> StoredWork:
        """Write and audit new event details. The caller holds the row lock and checked it."""
        row = (
            connection.execute(
                text("""UPDATE work_items SET title = :title, description = :description,
                starts_at = :starts_at, ends_at = :ends_at, time_zone = :time_zone,
                start_date = :start_date, end_date = :end_date,
                version = version + 1, updated_at = now()
                WHERE workspace_id = :workspace AND id = :id AND version = :version
                RETURNING *"""),
                {
                    **changes,
                    "workspace": member.workspace_id,
                    "id": current.id,
                    "version": current.version,
                },
            )
            .mappings()
            .one()
        )
        updated = _stored(row)
        self._audit(connection, member, updated, "details_changed")
        return updated

    def cancel_event_row(
        self, connection: Connection, member: Membership, current: StoredWork
    ) -> StoredWork:
        """Cancel and audit an event. The caller holds the row lock and checked it."""
        if not isinstance(current.data, Event) or not can_change_work_status(
            current.data, "canceled"
        ):
            raise InvalidTransition
        row = (
            connection.execute(
                text("""UPDATE work_items SET status = 'canceled',
                version = version + 1, updated_at = now()
                WHERE workspace_id = :workspace AND id = :id AND version = :version
                RETURNING *"""),
                {
                    "workspace": member.workspace_id,
                    "id": current.id,
                    "version": current.version,
                },
            )
            .mappings()
            .one()
        )
        updated = _stored(row)
        self._audit(connection, member, updated, "status_changed", current.data.status)
        return updated

    def transition(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        *,
        target: str,
        expected_version: int,
    ) -> StoredWork:
        result = self.change_status(
            principal, workspace_id, work_id, target=target, expected_version=expected_version
        )
        return StoredWork(**{item.name: getattr(result, item.name) for item in fields(StoredWork)})

    def change_status(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        *,
        target: str,
        expected_version: int,
    ) -> TransitionResult:
        """Change status; completing a repeating task also creates its next occurrence.

        The predecessor row stays locked (FOR UPDATE) from the version check to
        the commit, and each change bumps the version, so a retry or a racing
        request gets VersionConflict or InvalidTransition. The unique predecessor
        link is the database backstop: its IntegrityError rolls back the whole
        change.

        Reopening (completed or canceled to open) a task whose next occurrence
        already exists clears its repeat rule in the same UPDATE, so the series
        continues only on that occurrence and completing this one again creates
        nothing. Successors are inserted only while this row is locked, so the
        existence check cannot race a completion.
        """
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            current = self._work(connection, member, work_id, write=True)
            if current.version != expected_version:
                raise VersionConflict
            if not can_change_work_status(current.data, target):
                raise InvalidTransition
            detach = (
                target == "open"
                and isinstance(current.data, Task)
                and current.repeat is not None
                and _has_successor(connection, workspace_id, work_id)
            )
            row = (
                connection.execute(
                    text("""UPDATE work_items SET status = :status,
                repeat_unit = CASE WHEN :detach THEN NULL ELSE repeat_unit END,
                repeat_interval = CASE WHEN :detach THEN NULL ELSE repeat_interval END,
                repeat_day = CASE WHEN :detach THEN NULL ELSE repeat_day END,
                version = version + 1, updated_at = now()
                WHERE workspace_id = :workspace AND id = :id AND version = :version RETURNING *"""),
                    {
                        "status": target,
                        "detach": detach,
                        "workspace": workspace_id,
                        "id": work_id,
                        "version": expected_version,
                    },
                )
                .mappings()
                .one()
            )
            updated = _stored(row)
            self._audit(connection, member, updated, "status_changed", current.data.status)
            if detach:
                self._audit(connection, member, updated, "details_changed")
            successor = None
            if (
                target == "completed"
                and isinstance(updated.data, Task)
                and updated.repeat is not None
                and updated.data.due_date is not None
            ):
                due = next_due(
                    updated.data.due_date,
                    updated.repeat.unit,
                    updated.repeat.interval,
                    row["repeat_day"],
                )
                if due is not None:
                    successor = _stored(
                        insert_next_occurrence(connection, workspace_id, work_id, due)
                    )
                    self._audit(connection, member, successor, "created")
            if successor is None:
                (updated,) = self._with_evidence(connection, member, [updated])
            else:
                updated, successor = self._with_evidence(connection, member, [updated, successor])
            return TransitionResult(
                **{item.name: getattr(updated, item.name) for item in fields(StoredWork)},
                next_occurrence=successor,
            )

    def _shareable_work(
        self,
        connection: Connection,
        member: Membership,
        work_id: UUID,
        *,
        expected_version: int | None = None,
    ) -> StoredWork:
        item = self._work(connection, member, work_id, write=True)
        if item.creator_id != member.user_id:
            raise AccessDenied
        if expected_version is not None and item.version != expected_version:
            raise VersionConflict
        if item.visibility != Visibility.PRIVATE:
            raise InvalidTransition("Work is already shared")
        return item

    def share_preview(
        self, principal: Principal, workspace_id: UUID, work_id: UUID
    ) -> SharePreview:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            # Evidence linking locks this same row; shared links also change its version.
            item = self._shareable_work(connection, member, work_id)
            if isinstance(item.data, Event) and item.data.status != "scheduled":
                raise InvalidTransition("Only scheduled events can be previewed")
            evidence = []
            for row in self._evidence_rows(connection, workspace_id, work_id):
                fields = shared_evidence(
                    EvidenceVisibility(row["visibility"]),
                    summary=row["summary"],
                    excerpt=row["excerpt"],
                )
                if fields:
                    evidence.append(fields)
            project_name = (
                self._project_name(connection, workspace_id, item.project_id)
                if item.project_id is not None
                else None
            )
            # Checklist writes lock this same row, so the steps match item.version.
            checklist = list(
                connection.execute(
                    text("""SELECT text FROM task_checklist_steps
                    WHERE workspace_id = :workspace AND work_id = :work ORDER BY position"""),
                    {"workspace": workspace_id, "work": work_id},
                ).scalars()
            )
            item = self._one_with_evidence(connection, member, item)
            return SharePreview(item, evidence, project_name, checklist)

    def share_work(
        self, principal: Principal, workspace_id: UUID, work_id: UUID, *, expected_version: int
    ) -> StoredWork:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            self._shareable_work(connection, member, work_id, expected_version=expected_version)
            row = (
                connection.execute(
                    text("""UPDATE work_items SET visibility = 'workspace',
                version = version + 1, updated_at = now()
                WHERE workspace_id = :workspace AND id = :id RETURNING *"""),
                    {"workspace": workspace_id, "id": work_id},
                )
                .mappings()
                .one()
            )
            updated = _stored(row)
            self._audit(connection, member, updated, "shared")
            return self._one_with_evidence(connection, member, updated)

    def delete_work(
        self, principal: Principal, workspace_id: UUID, work_id: UUID, *, expected_version: int
    ) -> None:
        """Permanently delete the caller's own canceled private task or event (0092).

        Its checklist steps, evidence links and history go too. Sources stay, and an
        accepted suggestion keeps its state with its task link cleared. Concurrent
        writes to the item wait on the row lock and then find it gone.
        """
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            current = self._work(connection, member, work_id, write=True)
            if current.creator_id != member.user_id:
                raise AccessDenied
            if current.version != expected_version:
                raise VersionConflict
            if (
                isinstance(current.data, Commitment)
                or current.visibility != Visibility.PRIVATE
                or current.data.status != "canceled"
            ):
                raise InvalidTransition
            args = {"workspace": workspace_id, "user": member.user_id, "id": work_id}
            # The database checks this grant and allows deleting only this item's history.
            connection.execute(
                text("""INSERT INTO erasure_grants (scope, workspace_id, user_id, work_id)
                    VALUES ('work', :workspace, :user, :id)"""),
                args,
            )
            # Keep the suggestion's decision and history; only its task link goes.
            connection.execute(
                text("""UPDATE task_proposals SET work_id = NULL
                    WHERE workspace_id = :workspace AND owner_id = :user AND work_id = :id"""),
                args,
            )
            for table in ("evidence_links", "task_checklist_steps", "audit_events"):
                connection.execute(
                    text(f"DELETE FROM {table} WHERE workspace_id = :workspace AND work_id = :id"),  # noqa: S608
                    args,
                )
            connection.execute(
                text("""DELETE FROM work_items WHERE workspace_id = :workspace AND id = :id
                    AND creator_id = :user AND visibility = 'private'"""),
                args,
            )
            connection.execute(
                text("DELETE FROM erasure_grants WHERE transaction_id = pg_current_xact_id()")
            )

    def delete_source(self, principal: Principal, workspace_id: UUID, source_id: UUID) -> None:
        """Permanently delete the caller's own source that no task uses (0095).

        Its task suggestion and that suggestion's history go too, with the
        source's ``source_created`` audit row.
        """
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            delete_source_rows(connection, workspace_id, member.user_id, source_id)

    def create_source(self, principal: Principal, workspace_id: UUID, data: ManualSource) -> UUID:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            return self.insert_source(connection, member, **data.model_dump())

    def insert_source(
        self,
        connection: Connection,
        member: Membership,
        *,
        reference: str,
        summary: str,
        excerpt: str,
        note_id: UUID | None = None,
        note_version: int | None = None,
    ) -> UUID:
        """Insert a private source and its audit event in the caller's transaction."""
        source_id = uuid4()
        connection.execute(
            text("""INSERT INTO source_items
            (id, workspace_id, owner_id, reference, summary, excerpt, note_id, note_version)
            VALUES (:id, :workspace, :owner, :reference, :summary, :excerpt, :note, :note_version)"""),
            {
                "id": source_id,
                "workspace": member.workspace_id,
                "owner": member.user_id,
                "reference": reference,
                "summary": summary,
                "excerpt": excerpt,
                "note": note_id,
                "note_version": note_version,
            },
        )
        connection.execute(
            text("""INSERT INTO audit_events
            (id, workspace_id, source_id, actor_id, operation, version)
            VALUES (:id, :workspace, :source, :actor, 'source_created', 1)"""),
            {
                "id": uuid4(),
                "workspace": member.workspace_id,
                "source": source_id,
                "actor": member.user_id,
            },
        )
        return source_id

    def get_source(self, principal: Principal, workspace_id: UUID, source_id: UUID) -> ManualSource:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            row = (
                connection.execute(
                    text("""SELECT reference, summary, excerpt FROM source_items
                WHERE workspace_id = :workspace AND id = :id AND owner_id = :user"""),
                    {"workspace": workspace_id, "id": source_id, "user": member.user_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise SourceNotFound
            # Stored rows passed validation and database checks when written. Revalidating
            # would strip a note snapshot's exact excerpt, so return the stored text as is.
            return ManualSource.model_construct(**dict(row))

    def link_evidence(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        source_id: UUID,
        *,
        visibility: EvidenceVisibility,
        expected_version: int,
    ) -> StoredWork:
        if visibility not in tuple(EvidenceVisibility):
            raise ValueError("Invalid evidence visibility")
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id, write=True)
            current = self._work(connection, member, work_id, write=True)
            if current.version != expected_version:
                raise VersionConflict
            # KEY SHARE waits for a concurrent source deletion (0095), so a deleted
            # source is a clean 404 rather than a foreign-key failure.
            source = connection.execute(
                text("""SELECT id FROM source_items
                WHERE workspace_id = :workspace AND id = :id AND owner_id = :user
                FOR KEY SHARE"""),
                {"workspace": workspace_id, "id": source_id, "user": member.user_id},
            ).first()
            if source is None:
                raise SourceNotFound
            shared = visibility != EvidenceVisibility.PRIVATE
            connection.execute(
                text("""INSERT INTO evidence_links
                (workspace_id, work_id, source_id, source_owner_id, visibility, shared_by, shared_at)
                VALUES (:workspace, :work, :source, :owner, :visibility, :actor,
                        CASE WHEN :shared THEN now() ELSE NULL END)"""),
                {
                    "workspace": workspace_id,
                    "work": work_id,
                    "source": source_id,
                    "owner": member.user_id,
                    "visibility": visibility,
                    "shared": shared,
                    "actor": member.user_id if shared else None,
                },
            )
            # Only shared links reach share review's projection, so only they change the
            # version it binds to. A private link leaves the version and update time
            # alone, so other readers see no new activity (0085, FP-068).
            updated = current
            if shared:
                row = (
                    connection.execute(
                        text("""UPDATE work_items SET version = version + 1,
                    updated_at = now() WHERE workspace_id = :workspace AND id = :id
                    RETURNING *"""),
                        {"workspace": workspace_id, "id": work_id},
                    )
                    .mappings()
                    .one()
                )
                updated = _stored(row)
            # The actor owns the linked source (checked above), so the event's audience
            # is may_see_evidence with the actor as owner. A path that links someone
            # else's source would need to record the owner too.
            self._audit(
                connection, member, updated, "evidence_linked", evidence_visibility=visibility
            )
            return self._one_with_evidence(connection, member, updated)

    def _evidence_rows(self, connection: Connection, workspace_id: UUID, work_id: UUID):
        return connection.execute(
            text("""SELECT e.visibility, s.owner_id, s.summary, s.excerpt
                FROM evidence_links e JOIN source_items s ON s.workspace_id = e.workspace_id
                    AND s.id = e.source_id AND s.owner_id = e.source_owner_id
                WHERE e.workspace_id = :workspace AND e.work_id = :work
                ORDER BY e.source_id"""),
            {"workspace": workspace_id, "work": work_id},
        ).mappings()

    def evidence(self, principal: Principal, workspace_id: UUID, work_id: UUID) -> list[dict]:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            self._work(connection, member, work_id)
            result = []
            for row in self._evidence_rows(connection, workspace_id, work_id):
                projected = visible_evidence(
                    member,
                    workspace_id,
                    row["owner_id"],
                    EvidenceVisibility(row["visibility"]),
                    summary=row["summary"],
                    excerpt=row["excerpt"],
                )
                if projected:
                    result.append(projected)
            return result

    def history(self, principal: Principal, workspace_id: UUID, work_id: UUID) -> list[dict]:
        with self.engine.begin() as connection:
            member = self._member(connection, principal, workspace_id)
            self._work(connection, member, work_id)
            rows = connection.execute(
                text(
                    """SELECT operation, actor_id, from_status,
                to_status, version, created_at FROM audit_events
                WHERE workspace_id = :workspace AND work_id = :work AND """
                    + VISIBLE_HISTORY_SQL
                    + " ORDER BY version, created_at, id"
                ),
                {"workspace": workspace_id, "work": work_id, "user": member.user_id},
            ).mappings()
            return [dict(row) for row in rows]
