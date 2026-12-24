"""Import the next 14 days of Google Calendar as private events, one click at a time (0117).

Like the Gmail import, a click claims the connection, reads Google with no database
transaction open, then stores everything in one transaction that first re-checks the
connection and the person's role.

A per-account ledger remembers which FlowPilot event came from which Google event and
the version FlowPilot last wrote. Importing again updates or cancels an event only if
it is still private, scheduled and at exactly that version, so nothing a person edited
or shared is overwritten (decision 0058). An event that an import canceled is added
again if it returns in Google. A deleted event leaves a tombstone and never returns.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from flowpilot_api.access import Visibility
from flowpilot_api.calendar_client import CalendarClient, EventPage
from flowpilot_api.calendar_connections import CalendarConnectionService
from flowpilot_api.calendar_events import to_event
from flowpilot_api.google_client import GoogleRateLimited, GoogleRejected, GoogleUnavailable
from flowpilot_api.member_context import resolve_member
from flowpilot_api.provider_connections import (
    Claim,
    ConnectionStorageUnavailable,
    ProviderUnavailable,
)
from flowpilot_api.work import Event
from flowpilot_api.work_service import (
    Principal,
    StoredWork,
    WorkNotFound,
    WorkService,
)

WINDOW = timedelta(days=14)
LIST_PAGES = 4
LOOKUP_LIMIT = 25
LOOKUP_AGAIN = timedelta(hours=1)
WRITE_LIMIT = 100
BUDGET_SECONDS = 20.0

Stopped = Literal["busy", "unavailable", "deadline"]


@dataclass(frozen=True)
class CalendarImportResult:
    added: int
    updated: int
    canceled: int
    kept: int  # Changed or shared in FlowPilot, so left as they are.
    elsewhere: int  # Already imported into another workspace.
    deleted: int  # Deleted from FlowPilot, so never imported again.
    skipped: int  # Kinds of events FlowPilot does not import.
    more: bool
    stopped: Stopped | None


@dataclass
class _Reading:
    """What Google said: each event to store, or None when it is canceled or declined."""

    changes: dict[str, Event | None] = field(default_factory=dict)
    listed: set[str] = field(default_factory=set)
    looked_up: set[str] = field(default_factory=set)
    skipped: int = 0
    more: bool = False
    stopped: Stopped | None = None

    def add(self, item: dict[str, Any], zone: str | None, *, listed: bool = True) -> None:
        event = to_event(item, zone)
        self.listed.add(item["id"])
        if event is None:
            self.skipped += listed
        else:
            self.changes[item["id"]] = None if event == "gone" else event


def _details(event: Event) -> dict[str, Any]:
    return {
        "title": event.title,
        "description": event.description,
        "starts_at": event.starts_at.astimezone(UTC),
        "ends_at": event.ends_at.astimezone(UTC),
        "time_zone": event.time_zone,
        "start_date": event.start_date,
        "end_date": event.end_date,
    }


class CalendarImportService:
    def __init__(
        self,
        connections: CalendarConnectionService,
        work: WorkService,
        *,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.connections = connections
        self.work = work
        self.engine = work.engine
        self.clock = clock

    def _member(self, c: Connection, principal: Principal, workspace_id: UUID):
        return resolve_member(
            c,
            issuer=principal.issuer,
            subject=principal.subject,
            workspace_id=workspace_id,
            write=True,
        )

    def _read(self, claim: Claim, workspace_id: UUID) -> _Reading:
        deadline = self.clock() + BUDGET_SECONDS
        start = datetime.now(UTC)
        reading = _Reading()
        try:
            client, token = self.connections.access_token(claim)
            page = client.list_events(token, start, start + WINDOW, None)
        except (GoogleUnavailable, GoogleRejected) as exc:
            raise ProviderUnavailable from exc
        try:
            zone = self._list(reading, client, token, start, page, deadline)
            if not reading.more:
                # Only a complete list proves that an event is missing from it.
                self._look_up_missing(
                    reading, claim, workspace_id, client, token, zone, start, deadline
                )
        except GoogleRateLimited:
            reading.stopped = "busy"
        except (GoogleUnavailable, GoogleRejected):
            reading.stopped = "unavailable"
        reading.more = reading.more or reading.stopped is not None
        return reading

    def _list(
        self,
        reading: _Reading,
        client: CalendarClient,
        token: str,
        start: datetime,
        page: EventPage,
        deadline: float,
    ) -> str | None:
        zone = page.time_zone
        for number in range(LIST_PAGES):
            for item in page.items:
                reading.add(item, zone)
            if page.next_page_token is None:
                return zone
            reading.more = True
            if number == LIST_PAGES - 1:
                break
            if self.clock() > deadline:
                reading.stopped = "deadline"
                break
            page = client.list_events(token, start, start + WINDOW, page.next_page_token)
            reading.more = False
        return zone

    def _look_up_missing(
        self,
        reading: _Reading,
        claim: Claim,
        workspace_id: UUID,
        client: CalendarClient,
        token: str,
        zone: str | None,
        start: datetime,
        deadline: float,
    ) -> None:
        """Ask about imported events the window no longer lists: canceled, or moved away.

        The ones asked about longest ago come first, so events Google cannot find never
        use up every click. ``more`` means some have not been asked about for an hour.
        """
        with self.engine.connect() as c:
            missing = c.execute(
                text("""SELECT l.event_id, l.looked_up_at FROM calendar_imported_events l
                    JOIN work_items w ON w.id=l.work_id AND w.version=l.work_version
                    WHERE l.user_id=:user AND w.creator_id=:user AND w.workspace_id=:workspace
                    AND w.visibility='private' AND w.status='scheduled'
                    AND w.ends_at > :start AND w.starts_at < :end
                    AND l.event_id <> ALL(:listed)
                    ORDER BY l.looked_up_at NULLS FIRST, w.starts_at, l.event_id
                    LIMIT :limit"""),
                {
                    "user": claim.user_id,
                    "workspace": workspace_id,
                    "start": start,
                    "end": start + WINDOW,
                    "listed": list(reading.listed),
                    "limit": LOOKUP_LIMIT + 1,
                },
            ).all()
        reading.more = any(
            asked is None or asked < start - LOOKUP_AGAIN for _, asked in missing[LOOKUP_LIMIT:]
        )
        for event_id, _ in missing[:LOOKUP_LIMIT]:
            if self.clock() > deadline:
                reading.stopped = "deadline"
                return
            try:
                reading.add(client.get_event(token, event_id), zone, listed=False)
            except GoogleRejected:
                # Not found also happens after connecting a different Google account,
                # so it never cancels anything.
                pass
            reading.looked_up.add(event_id)

    def _store(
        self, principal: Principal, workspace_id: UUID, claim: Claim, reading: _Reading
    ) -> CalendarImportResult:
        counts = dict.fromkeys(("added", "updated", "canceled", "kept", "elsewhere", "deleted"), 0)
        more = reading.more
        with self.engine.begin() as c:
            self.connections.require_unchanged(c, claim)
            member = self._member(c, principal, workspace_id)
            known = {
                row["event_id"]: row
                for row in c.execute(
                    text("""SELECT l.event_id, l.work_id, l.work_version, w.workspace_id,
                        w.status, w.title, w.description, w.starts_at, w.ends_at, w.time_zone,
                        w.start_date, w.end_date
                    FROM calendar_imported_events l LEFT JOIN work_items w ON w.id=l.work_id
                    WHERE l.user_id=:user AND l.event_id = ANY(:ids)"""),
                    {"user": member.user_id, "ids": list(reading.changes)},
                ).mappings()
            }
            for event_id, event in reading.changes.items():
                full = counts["added"] + counts["updated"] + counts["canceled"] >= WRITE_LIMIT
                row = known.get(event_id)
                if row is None:
                    if event is not None and full:
                        more = True
                    elif event is not None:
                        counts["added"] += self._add(c, member, event_id, event)
                elif row["work_id"] is None:
                    counts["deleted"] += event is not None
                elif row["workspace_id"] != workspace_id:
                    counts["elsewhere"] += event is not None
                else:
                    outcome = self._refresh(c, member, event_id, row, event, full)
                    if outcome == "full":
                        more = True
                        reading.looked_up.discard(event_id)  # Ask again first next time.
                    elif outcome is not None:
                        counts[outcome] += 1
            c.execute(
                text("""UPDATE calendar_imported_events SET looked_up_at=clock_timestamp()
                WHERE user_id=:user AND event_id = ANY(:ids)"""),
                {"user": member.user_id, "ids": list(reading.looked_up)},
            )
        return CalendarImportResult(
            **counts, skipped=reading.skipped, more=more, stopped=reading.stopped
        )

    def _add(self, c: Connection, member, event_id: str, event: Event) -> bool:
        args = {"user": member.user_id, "event": event_id}
        claimed = c.execute(
            text("""INSERT INTO calendar_imported_events (user_id, event_id, work_version)
            VALUES (:user, :event, 1) ON CONFLICT DO NOTHING RETURNING event_id"""),
            args,
        ).first()
        if claimed is None:
            return False
        work = self.work.insert_authorized_work(c, member, event, visibility=Visibility.PRIVATE)
        self._record(c, member, event_id, work)
        return True

    @staticmethod
    def _record(c: Connection, member, event_id: str, work: StoredWork) -> None:
        c.execute(
            text("""UPDATE calendar_imported_events SET work_id=:work, work_version=:version
            WHERE user_id=:user AND event_id=:event"""),
            {
                "work": work.id,
                "version": work.version,
                "user": member.user_id,
                "event": event_id,
            },
        )

    def _refresh(
        self, c: Connection, member, event_id: str, row: Any, event: Event | None, full: bool
    ) -> Literal["added", "updated", "canceled", "kept", "full"] | None:
        same = event is not None and all(row[k] == v for k, v in _details(event).items())
        if same and row["status"] == "scheduled":
            return None
        try:
            # Lock the event before its ledger row, as deleting it does.
            current = self.work.lock_work(c, member, row["work_id"])
        except WorkNotFound:
            return None
        if not isinstance(current.data, Event):
            return None
        # An import that overlapped this one may have changed the event, or replaced it.
        version = c.execute(
            text("""SELECT work_version FROM calendar_imported_events
            WHERE user_id=:user AND event_id=:event AND work_id=:work FOR UPDATE"""),
            {"user": member.user_id, "event": event_id, "work": row["work_id"]},
        ).scalar_one_or_none()
        if version is None:
            return None
        untouched = (
            current.version == version
            and current.creator_id == member.user_id
            and current.visibility == Visibility.PRIVATE
        )
        if current.data.status != "scheduled":
            # Only an event that an import canceled is still at the ledger's version. One
            # that the person canceled stays canceled.
            if event is None or not untouched:
                return None
            if full:
                return "full"
            # A canceled event is final, so the meeting returns as a new event.
            work = self.work.insert_authorized_work(c, member, event, visibility=Visibility.PRIVATE)
            self._record(c, member, event_id, work)
            return "added"
        if not untouched:
            return "kept"
        if full:
            return "full"
        if event is None:
            self._record(c, member, event_id, self.work.cancel_event_row(c, member, current))
            return "canceled"
        changed = self.work.update_event_row(c, member, current, _details(event))
        self._record(c, member, event_id, changed)
        return "updated"

    def import_window(self, principal: Principal, workspace_id: UUID) -> CalendarImportResult:
        self.connections.require()
        try:
            with self.engine.begin() as c:
                member = self._member(c, principal, workspace_id)
                claim = self.connections.claim_import(c, member.user_id)
            return self._store(principal, workspace_id, claim, self._read(claim, workspace_id))
        except SQLAlchemyError as exc:
            raise ConnectionStorageUnavailable from exc


def export_imported(connection: Connection, user_id: UUID, limit: int) -> list[dict[str, Any]]:
    """The newest ledger rows. The events themselves are exported as work."""
    return [
        dict(row)
        for row in connection.execute(
            text("""SELECT event_id, work_id, imported_at FROM calendar_imported_events
            WHERE user_id=:user ORDER BY imported_at DESC, event_id LIMIT :limit"""),
            {"user": user_id, "limit": limit},
        ).mappings()
    ]


def purge_calendar_imports(engine: Engine) -> int:
    """Operator helper: forget events deleted from FlowPilot and imported a year ago."""
    with engine.begin() as c:
        return c.execute(
            text("""DELETE FROM calendar_imported_events WHERE work_id IS NULL
            AND imported_at < statement_timestamp() - interval '365 days'""")
        ).rowcount
