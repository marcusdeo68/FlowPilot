"""Google Calendar calls for the read-only import (0117).

Two GET requests on the person's own primary calendar, and nothing else. The field
list never asks for descriptions, guest lists, meeting links or organizers.
``FakeCalendarClient`` stands in for it in tests; configuration can never choose it.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote

from flowpilot_api.google_client import (
    GoogleRejected,
    HttpGoogleOAuth,
    TokenGrant,
    bounded_text,
    items,
)

CALENDAR_API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
CALENDAR_READONLY = "https://www.googleapis.com/auth/calendar.events.owned.readonly"
PAGE_SIZE = 250
MAX_EVENTS_RESPONSE = 2 * 1024 * 1024
MAX_EVENT_RESPONSE = 64 * 1024
_TIMES = "(date,dateTime,timeZone)"
_EVENT = (
    f"id,status,eventType,summary,location,start{_TIMES},end{_TIMES},attendees(self,responseStatus)"
)
_EVENT_ID = re.compile(r"[!-~]{1,1024}")


@dataclass(frozen=True)
class EventPage:
    items: tuple[dict[str, Any], ...]
    next_page_token: str | None
    time_zone: str | None
    name: str | None  # The calendar's title; for a primary calendar usually its address.


class CalendarClient(Protocol):
    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant: ...

    def refresh(self, refresh_token: str) -> TokenGrant: ...

    def revoke(self, token: str) -> bool: ...

    def list_events(
        self, access_token: str, start: datetime, end: datetime, page_token: str | None
    ) -> EventPage: ...

    def get_event(self, access_token: str, event_id: str) -> dict[str, Any]: ...


def _instant(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _event(value: dict[str, Any]) -> dict[str, Any]:
    identifier = value.get("id")
    if not isinstance(identifier, str) or not _EVENT_ID.fullmatch(identifier):
        raise ValueError("Invalid event")
    return value


class HttpCalendarClient(HttpGoogleOAuth):
    def list_events(
        self, access_token: str, start: datetime, end: datetime, page_token: str | None
    ) -> EventPage:
        """Events that overlap the window, with recurring ones expanded, earliest first."""
        params = [
            ("singleEvents", "true"),
            ("orderBy", "startTime"),
            ("timeMin", _instant(start)),
            ("timeMax", _instant(end)),
            ("maxResults", str(PAGE_SIZE)),
            ("maxAttendees", "1"),  # Only the person's own answer to an invitation.
            ("fields", f"summary,timeZone,nextPageToken,items({_EVENT})"),
        ]
        if page_token is not None:
            params.append(("pageToken", page_token))
        payload = self._get(access_token, CALENDAR_API, MAX_EVENTS_RESPONSE, params)
        token, zone, name = (payload.get(k) for k in ("nextPageToken", "timeZone", "summary"))
        try:
            return EventPage(
                tuple(_event(item) for item in items(payload, "items", PAGE_SIZE)),
                None if token is None else bounded_text(token, 2048),
                zone if isinstance(zone, str) else None,
                name if isinstance(name, str) else None,
            )
        except ValueError:
            raise GoogleRejected("invalid_response") from None

    def get_event(self, access_token: str, event_id: str) -> dict[str, Any]:
        """One event, also when it was canceled. ``GoogleNotFound`` proves nothing more."""
        event = self._get(
            access_token,
            CALENDAR_API + "/" + quote(event_id, safe=""),
            MAX_EVENT_RESPONSE,
            [("maxAttendees", "1"), ("fields", _EVENT)],
        )
        if event.get("id") != event_id:
            raise GoogleRejected("invalid_response")
        return event


class FakeCalendarClient:
    """Synthetic Google Calendar for tests: scripted events, errors and call logs."""

    def __init__(self, *, name: str = "calendar-test@example.com", time_zone: str = "UTC"):
        self.name, self.time_zone = name, time_zone
        self.scopes = frozenset({CALENDAR_READONLY})
        self.refresh_token: str | None = "1//synthetic-calendar-token"
        self.revoke_result = True
        self.listing: list[dict[str, Any]] = []  # What the window contains.
        self.single: dict[str, dict[str, Any] | Exception] = {}  # What a lookup answers.
        self.page_size = PAGE_SIZE
        self.refresh_error: Exception | None = None
        self.list_errors: dict[int, Exception] = {}  # By page number, from 0.
        self.on_list: Callable[[], None] | None = None
        self.revoked: list[str] = []
        self.windows: list[tuple[datetime, datetime]] = []
        self.looked_up: list[str] = []
        self.issued = 0

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenGrant:
        self.issued += 1
        refresh = None if self.refresh_token is None else f"{self.refresh_token}-{self.issued}"
        return TokenGrant(refresh, "ya29.synthetic-calendar", "Bearer", self.scopes)

    def refresh(self, refresh_token: str) -> TokenGrant:
        if self.refresh_error is not None:
            raise self.refresh_error
        return TokenGrant(None, "ya29.synthetic-calendar", "Bearer", self.scopes)

    def revoke(self, token: str) -> bool:
        self.revoked.append(token)
        return self.revoke_result

    def list_events(
        self, access_token: str, start: datetime, end: datetime, page_token: str | None
    ) -> EventPage:
        first = int(page_token or 0)
        self.windows.append((start, end))
        if self.on_list is not None:
            self.on_list()
        if first // self.page_size in self.list_errors:
            raise self.list_errors[first // self.page_size]
        last = first + self.page_size
        return EventPage(
            tuple(self.listing[first:last]),
            str(last) if last < len(self.listing) else None,
            self.time_zone,
            self.name,
        )

    def get_event(self, access_token: str, event_id: str) -> dict[str, Any]:
        self.looked_up.append(event_id)
        answer = self.single.get(event_id)
        if answer is None:
            raise GoogleRejected("status_404")
        if isinstance(answer, Exception):
            raise answer
        return answer
