"""Typed canonical-work contracts. Not yet exposed by the local commitment API."""

import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from flowpilot_api.domain import CommitmentStatus

LOCAL_EVENT_TIME_PATTERN = (
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?$"
)


class WorkDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(max_length=4000)

    @field_validator("title", "description")
    @classmethod
    def meaningful_text(cls, value: str | None) -> str | None:
        if value is not None:
            if "\x00" in value:
                raise ValueError("Text cannot contain NUL characters")
            value = value.strip()
            if not value:
                raise ValueError("Text must not be blank")
        return value


class WorkBase(WorkDetails):
    description: str | None = Field(default=None, max_length=4000)


class Commitment(WorkBase):
    kind: Literal["commitment"] = "commitment"
    status: CommitmentStatus = CommitmentStatus.DETECTED
    due_date: date | None = None


TaskStatus = Literal["open", "active", "blocked", "completed", "canceled"]
TaskPriority = Literal["low", "normal", "high"]


class Task(WorkBase):
    kind: Literal["task"] = "task"
    status: TaskStatus = "open"
    due_date: date | None = None


RepeatUnit = Literal["daily", "weekly", "monthly"]


class TaskRepeat(BaseModel):
    """A repeat rule. Completing the task creates the next one; see recurrence.py."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    unit: RepeatUnit
    interval: int = Field(default=1, ge=1, le=99, strict=True)


class InvalidRepeat(ValueError):
    """A repeat rule needs a task with a due date."""


class SeriesContinued(ValueError):
    """This task already created its next occurrence; change the rule on that task."""


class TaskDetails(WorkDetails):
    """Complete editable fields. Send null explicitly to clear a field."""

    due_date: date | None
    project_id: UUID | None = None
    priority: TaskPriority = "normal"
    # Omit to keep the current rule; send null to stop repeating.
    repeat: TaskRepeat | None = None

    @field_validator("due_date", mode="before")
    @classmethod
    def calendar_date(cls, value: object) -> date | None:
        if value is None or type(value) is date:
            return value
        if isinstance(value, str):
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                pass
            else:
                if parsed.isoformat() == value:
                    return parsed
        raise ValueError("Due date must be a YYYY-MM-DD calendar date or null")


class EventZone(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    time_zone: str = Field(min_length=1, max_length=100)

    @field_validator("time_zone")
    @classmethod
    def known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:  # "America" is a folder.
            raise ValueError("Use a valid IANA time zone") from exc
        return value


class EventSchedule(EventZone):
    starts_at: datetime
    ends_at: datetime

    @model_validator(mode="after")
    def valid_interval(self) -> "EventSchedule":
        if self.starts_at.utcoffset() is None or self.ends_at.utcoffset() is None:
            raise ValueError("Event timestamps must include an offset")
        try:
            starts_at = self.starts_at.astimezone(UTC)
            ends_at = self.ends_at.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Time is outside the supported date range") from exc
        if ends_at <= starts_at:
            raise ValueError("Event end must follow start")
        return self


class Event(WorkBase, EventSchedule):
    kind: Literal["event"] = "event"
    status: Literal["scheduled", "canceled"] = "scheduled"
    # An all-day event's first day and the day after its last (0150). Only the calendar
    # import sets them; starts_at and ends_at are then midnights in the event's zone.
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def valid_dates(self) -> "Event":
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("An all-day event needs both dates")
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            raise ValueError("An all-day event must end after it starts")
        return self


def resolve_local_event_time(value: object, info: ValidationInfo) -> datetime:
    """Resolve a wall time without guessing during daylight-saving transitions."""
    if not isinstance(value, str) or not re.fullmatch(LOCAL_EVENT_TIME_PATTERN, value):
        raise ValueError("Use a local date and time without an offset")
    local = datetime.fromisoformat(value)
    if not info.data or "time_zone" not in info.data:
        raise ValueError("Choose a valid IANA time zone")
    zone = ZoneInfo(info.data["time_zone"])
    candidates = set()
    try:
        for fold in (0, 1):
            instant = local.replace(tzinfo=zone, fold=fold).astimezone(UTC)
            if instant.astimezone(zone).replace(tzinfo=None) == local:
                candidates.add(instant)
    except OverflowError as exc:
        raise ValueError("Time is outside the supported date range") from exc
    if not candidates:
        raise ValueError("This local time does not exist in the selected zone")
    if len(candidates) > 1:
        raise ValueError("This local time occurs twice. Choose another time or enter it in UTC")
    return candidates.pop()


LocalEventTime = Annotated[
    datetime,
    BeforeValidator(
        resolve_local_event_time,
        json_schema_input_type=Annotated[str, Field(pattern=LOCAL_EVENT_TIME_PATTERN)],
    ),
]


class LocalEventSchedule(EventSchedule):
    starts_at: LocalEventTime
    ends_at: LocalEventTime


class EventScheduleChange(EventZone):
    starts_at: LocalEventTime | None = None
    ends_at: LocalEventTime | None = None


class InvalidEventSchedule(ValueError):
    """New times conflict with the event's retained schedule."""


WorkItem = Annotated[Commitment | Task | Event, Field(discriminator="kind")]

TASK_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "open": ("active", "canceled"),
    "active": ("completed", "blocked", "canceled"),
    "blocked": ("active", "canceled"),
    # Finished tasks can be reopened (0066). A reopened task is always open.
    "completed": ("open",),
    "canceled": ("open",),
}

# Tasks that still need doing: listed in Due, Today and reminders, with editable
# checklists. Use this, not the TASK_TRANSITIONS keys, which include the finished
# statuses because those can be reopened.
UNFINISHED_TASK_STATUSES: tuple[str, ...] = ("open", "active", "blocked")

# A work-list status filter: one task status, "unfinished" for any of the
# UNFINISHED_TASK_STATUSES (0070), or "unfinished_work" for every item that is not
# completed or canceled (0105a). It is a filter value, never a task's status.
TaskStatusFilter = TaskStatus | Literal["unfinished", "unfinished_work"]


def can_change_work_status(item: Commitment | Task | Event, target: str) -> bool:
    if isinstance(item, Commitment):
        from flowpilot_api.domain import can_transition

        try:
            return can_transition(item.status, CommitmentStatus(target))
        except ValueError:
            return False
    if isinstance(item, Task):
        return target in TASK_TRANSITIONS.get(item.status, ())
    return item.status == "scheduled" and target == "canceled"
