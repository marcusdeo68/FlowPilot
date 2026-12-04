"""Versioned checklist steps on tasks.

Every write locks the task row, checks the caller's expected version, changes
one step, then recomputes the task's progress counts from the step rows in the
same UPDATE that bumps the version. A metadata-only ``checklist_changed`` audit
event records who changed the checklist, never the step text.

Only the task creator may add, rename, and delete steps. Anyone who may change
the task's status (an owner or member who can see it) may check or uncheck.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, text

from flowpilot_api.access import AccessDenied, Membership
from flowpilot_api.repository import InvalidTransition, VersionConflict
from flowpilot_api.work import UNFINISHED_TASK_STATUSES, Task
from flowpilot_api.work_service import Principal, StoredWork, WorkNotFound, WorkService, _stored

MAX_STEPS = 50


class ChecklistStepNotFound(Exception):
    """The step does not exist on this task in this workspace."""


class ChecklistFull(Exception):
    """The task already has the maximum number of steps."""


# One line of 1-200 characters after trimming; no control or line-separator characters.
StepText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern="^[^\\x00-\\x1f\\x7f-\\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]+$",
    ),
]


class ChecklistCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    expected_version: int = Field(ge=1, strict=True)


class AddStep(ChecklistCommand):
    text: StepText


class RenameStep(ChecklistCommand):
    text: StepText


class CheckStep(ChecklistCommand):
    done: bool = Field(strict=True)


class DeleteStep(ChecklistCommand):
    pass


@dataclass(frozen=True)
class ChecklistStep:
    id: UUID
    text: str
    done: bool


@dataclass(frozen=True)
class TaskChecklist:
    task: StoredWork
    steps: list[ChecklistStep]


# Returns True when it changed a step, False for a no-op.
_Change = Callable[[Connection, Membership, StoredWork], bool]


class ChecklistService:
    def __init__(self, work: WorkService):
        self.work = work

    @staticmethod
    def _steps(connection: Connection, workspace_id: UUID, work_id: UUID) -> list[ChecklistStep]:
        rows = connection.execute(
            text("""SELECT id, text, done FROM task_checklist_steps
            WHERE workspace_id = :workspace AND work_id = :work ORDER BY position"""),
            {"workspace": workspace_id, "work": work_id},
        ).mappings()
        return [ChecklistStep(row["id"], row["text"], row["done"]) for row in rows]

    @staticmethod
    def _step(connection: Connection, task: StoredWork, step_id: UUID) -> tuple[str, bool]:
        row = (
            connection.execute(
                text("""SELECT text, done FROM task_checklist_steps
                WHERE workspace_id = :workspace AND work_id = :work AND id = :id"""),
                {"workspace": task.workspace_id, "work": task.id, "id": step_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ChecklistStepNotFound
        return row["text"], row["done"]

    def get(self, principal: Principal, workspace_id: UUID, work_id: UUID) -> TaskChecklist:
        with self.work.engine.begin() as connection:
            member = self.work._member(connection, principal, workspace_id)
            # A share lock waits for an in-flight write, so the steps match the version.
            task = self.work._work(connection, member, work_id, read_lock=True)
            if not isinstance(task.data, Task):
                raise WorkNotFound
            task = self.work._one_with_evidence(connection, member, task)
            return TaskChecklist(task, self._steps(connection, workspace_id, work_id))

    def _write(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        expected_version: int,
        change: _Change,
        *,
        creator_only: bool,
    ) -> TaskChecklist:
        with self.work.engine.begin() as connection:
            member = self.work._member(connection, principal, workspace_id, write=True)
            current = self.work._work(connection, member, work_id, write=True)
            if not isinstance(current.data, Task):
                raise WorkNotFound
            if creator_only and current.creator_id != member.user_id:
                raise AccessDenied
            if current.version != expected_version:
                raise VersionConflict
            if current.data.status not in UNFINISHED_TASK_STATUSES:
                raise InvalidTransition("Finished tasks cannot change their checklist")
            if not change(connection, member, current):
                current = self.work._one_with_evidence(connection, member, current)
                return TaskChecklist(current, self._steps(connection, workspace_id, work_id))
            row = (
                connection.execute(
                    text("""UPDATE work_items SET
                    checklist_total = (SELECT count(*) FROM task_checklist_steps s
                        WHERE s.workspace_id = :workspace AND s.work_id = :id),
                    checklist_done = (SELECT count(*) FROM task_checklist_steps s
                        WHERE s.workspace_id = :workspace AND s.work_id = :id AND s.done),
                    version = version + 1, updated_at = now()
                    WHERE workspace_id = :workspace AND id = :id AND version = :version
                    RETURNING *"""),
                    {"workspace": workspace_id, "id": work_id, "version": expected_version},
                )
                .mappings()
                .one()
            )
            updated = _stored(row)
            self.work._audit(connection, member, updated, "checklist_changed")
            updated = self.work._one_with_evidence(connection, member, updated)
            return TaskChecklist(updated, self._steps(connection, workspace_id, work_id))

    def add(
        self, principal: Principal, workspace_id: UUID, work_id: UUID, payload: AddStep
    ) -> TaskChecklist:
        def change(connection: Connection, _: Membership, task: StoredWork) -> bool:
            count, last = connection.execute(
                text("""SELECT count(*), COALESCE(max(position), 0) FROM task_checklist_steps
                WHERE workspace_id = :workspace AND work_id = :work"""),
                {"workspace": task.workspace_id, "work": task.id},
            ).one()
            if count >= MAX_STEPS:
                raise ChecklistFull
            connection.execute(
                text("""INSERT INTO task_checklist_steps (workspace_id, work_id, id, position, text)
                VALUES (:workspace, :work, :id, :position, :text)"""),
                {
                    "workspace": task.workspace_id,
                    "work": task.id,
                    "id": uuid4(),
                    "position": last + 1,
                    "text": payload.text,
                },
            )
            return True

        return self._write(
            principal,
            workspace_id,
            work_id,
            payload.expected_version,
            change,
            creator_only=True,
        )

    def rename(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        step_id: UUID,
        payload: RenameStep,
    ) -> TaskChecklist:
        def change(connection: Connection, _: Membership, task: StoredWork) -> bool:
            current, _done = self._step(connection, task, step_id)
            if current == payload.text:
                return False
            connection.execute(
                text("""UPDATE task_checklist_steps SET text = :text, updated_at = now()
                WHERE workspace_id = :workspace AND work_id = :work AND id = :id"""),
                {
                    "text": payload.text,
                    "workspace": task.workspace_id,
                    "work": task.id,
                    "id": step_id,
                },
            )
            return True

        return self._write(
            principal,
            workspace_id,
            work_id,
            payload.expected_version,
            change,
            creator_only=True,
        )

    def check(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        step_id: UUID,
        payload: CheckStep,
    ) -> TaskChecklist:
        def change(connection: Connection, _: Membership, task: StoredWork) -> bool:
            _text, done = self._step(connection, task, step_id)
            if done == payload.done:
                return False
            connection.execute(
                text("""UPDATE task_checklist_steps SET done = :done, updated_at = now()
                WHERE workspace_id = :workspace AND work_id = :work AND id = :id"""),
                {
                    "done": payload.done,
                    "workspace": task.workspace_id,
                    "work": task.id,
                    "id": step_id,
                },
            )
            return True

        return self._write(
            principal,
            workspace_id,
            work_id,
            payload.expected_version,
            change,
            creator_only=False,
        )

    def delete(
        self,
        principal: Principal,
        workspace_id: UUID,
        work_id: UUID,
        step_id: UUID,
        payload: DeleteStep,
    ) -> TaskChecklist:
        def change(connection: Connection, _: Membership, task: StoredWork) -> bool:
            deleted = connection.execute(
                text("""DELETE FROM task_checklist_steps
                WHERE workspace_id = :workspace AND work_id = :work AND id = :id"""),
                {"workspace": task.workspace_id, "work": task.id, "id": step_id},
            ).rowcount
            if not deleted:
                raise ChecklistStepNotFound
            return True

        return self._write(
            principal,
            workspace_id,
            work_id,
            payload.expected_version,
            change,
            creator_only=True,
        )
