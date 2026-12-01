"""Next-occurrence date arithmetic and insertion for repeating tasks (0064b).

The next date is one step forward from the completed task's stored due date,
with no catch-up to today. It uses calendar dates only: no time zone and no
server clock. Monthly rules keep an anchor day, so Jan 31 moves to Feb 28 (or
29) and then back to Mar 31.

This module must not import work_service; the service converts and audits the
returned row inside its own transaction.
"""

import calendar
from datetime import date, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, text


def next_due(due: date, unit: str, interval: int, anchor_day: int | None) -> date | None:
    """Return the next due date, or None when it would pass 9999-12-31."""
    try:
        if unit == "daily":
            return due + timedelta(days=interval)
        if unit == "weekly":
            return due + timedelta(days=7 * interval)
        if unit == "monthly":
            months = due.year * 12 + (due.month - 1) + interval
            year, month = divmod(months, 12)
            month += 1
            day = min(anchor_day or due.day, calendar.monthrange(year, month)[1])
            return date(year, month, day)
    except (OverflowError, ValueError):
        return None
    raise ValueError("Unknown repeat unit")


def insert_next_occurrence(
    connection: Connection, workspace_id: UUID, previous_id: UUID, due_date: date
) -> RowMapping:
    """Copy a completed task into a new open task and copy its steps unchecked.

    The caller holds the predecessor's row lock. A second successor for the same
    predecessor violates ``uq_work_items_next_occurrence`` and raises
    IntegrityError, which rolls back the whole completion.
    """
    params = {"workspace": workspace_id, "previous": previous_id, "due": due_date}
    row = (
        connection.execute(
            text("""
            INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
                description, status, visibility, due_date, project_id, task_priority,
                repeat_unit, repeat_interval, repeat_day, recurrence_previous_id,
                checklist_total, checklist_done)
            SELECT :id, w.workspace_id, w.creator_id, w.owner_id, w.kind, w.title,
                w.description, 'open', w.visibility, :due, w.project_id, w.task_priority,
                w.repeat_unit, w.repeat_interval, w.repeat_day, w.id,
                (SELECT count(*) FROM task_checklist_steps s
                 WHERE s.workspace_id = w.workspace_id AND s.work_id = w.id), 0
            FROM work_items w
            WHERE w.workspace_id = :workspace AND w.id = :previous AND w.kind = 'task'
                AND w.repeat_unit IS NOT NULL
            RETURNING *
        """),
            params | {"id": uuid4()},
        )
        .mappings()
        .one()
    )
    connection.execute(
        text("""
        INSERT INTO task_checklist_steps (workspace_id, work_id, id, position, text, done)
        SELECT workspace_id, :next, gen_random_uuid(), position, text, false
        FROM task_checklist_steps WHERE workspace_id = :workspace AND work_id = :previous
        ORDER BY position
    """),
        params | {"next": row["id"]},
    )
    return row
