"""Turn one untrusted Google Calendar event into a FlowPilot event (0117). Pure."""

from collections.abc import Mapping
from datetime import date, datetime, time
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flowpilot_api.plain_text import one_line
from flowpilot_api.work import Event

IMPORTED = "Imported from Google Calendar."
# Ordinary events, and reservations Google creates from Gmail. Birthdays, focus time,
# out of office and working location are not things to attend.
_TYPES = ("default", "fromGmail")


def _zone(*names: Any) -> str:
    """The first usable IANA zone, or UTC. The offset already fixes a timed event."""
    for name in names:
        if isinstance(name, str) and 1 <= len(name) <= 100:
            try:
                ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError, OSError):
                continue
            return name
    return "UTC"


def _time(value: Any, zone: str) -> tuple[datetime, date | None] | None:
    """A start or end as an instant, with its calendar date if it is all day."""
    if not isinstance(value, Mapping):
        return None
    timed, day = value.get("dateTime"), value.get("date")
    try:
        if isinstance(timed, str):
            instant = datetime.fromisoformat(timed)
            return None if instant.tzinfo is None else (instant, None)
        if isinstance(day, str):
            whole = date.fromisoformat(day)
            return datetime.combine(whole, time.min, ZoneInfo(zone)), whole
    except ValueError:
        pass
    return None


def to_event(item: Mapping[str, Any], calendar_zone: str | None) -> Event | Literal["gone"] | None:
    """The event to store; "gone" if canceled or declined; None if it can't be imported."""
    if item.get("status") == "cancelled":
        return "gone"
    attendees = item.get("attendees")
    for attendee in attendees if isinstance(attendees, list) else []:
        if isinstance(attendee, Mapping) and attendee.get("self") is True:
            if attendee.get("responseStatus") == "declined":
                return "gone"
    if item.get("eventType", "default") not in _TYPES:
        return None
    start, end = item.get("start"), item.get("end")
    own_zone = start.get("timeZone") if isinstance(start, Mapping) else None
    zone = _zone(own_zone, calendar_zone)
    first, last = _time(start, zone), _time(end, zone)
    if first is None or last is None:
        return None
    title, place = item.get("summary"), item.get("location")
    description = IMPORTED + (" All day." if first[1] else "")
    if isinstance(place, str) and (place := one_line(place, 500)):
        description += f"\nLocation: {place}"
    try:
        return Event(
            title=(one_line(title, 200) if isinstance(title, str) else "") or "(No title)",
            description=description,
            starts_at=first[0],
            ends_at=last[0],
            time_zone=zone,
            start_date=first[1],
            end_date=last[1],
        )
    except ValueError:  # Zero length, backwards, half all-day, or outside the supported dates.
        return None
