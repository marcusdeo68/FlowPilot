"""Google Calendar events as FlowPilot events, and the HTTP client (0117). No network."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import test_google_client as tgc
from flowpilot_api.calendar_client import (
    CALENDAR_READONLY,
    MAX_EVENTS_RESPONSE,
    HttpCalendarClient,
)
from flowpilot_api.calendar_connections import CALENDAR, CalendarSettings
from flowpilot_api.calendar_events import to_event
from flowpilot_api.google_client import (
    GoogleNotFound,
    GoogleRateLimited,
    GoogleRejected,
    GoogleTooLarge,
    GoogleUnavailable,
)
from flowpilot_api.work import Event

no_network = tgc.no_network
START = datetime(2026, 12, 14, 9, tzinfo=UTC)


def item(**changes):
    base = {
        "id": "abc123",
        "status": "confirmed",
        "eventType": "default",
        "summary": "Planning",
        "start": {"dateTime": "2026-12-15T09:00:00-08:00", "timeZone": "America/Los_Angeles"},
        "end": {"dateTime": "2026-12-15T10:00:00-08:00", "timeZone": "America/Los_Angeles"},
    }
    return {k: v for k, v in (base | changes).items() if v is not None}


def day(first, last, **changes):
    return item(start={"date": first}, end={"date": last}, **changes)


def event(value, zone="UTC"):
    found = to_event(value, zone)
    assert isinstance(found, Event), found
    return found


def test_a_timed_event_keeps_its_instant_zone_title_and_place():
    found = event(item(location=" Room 4\n Building B "))
    assert found.starts_at == datetime(2026, 12, 15, 17, tzinfo=UTC)
    assert found.ends_at - found.starts_at == timedelta(hours=1)
    assert found.time_zone == "America/Los_Angeles"
    assert (found.title, found.status) == ("Planning", "scheduled")
    assert found.description == "Imported from Google Calendar.\nLocation: Room 4 Building B"


@pytest.mark.parametrize(
    ("own", "calendar", "expected"),
    [
        (None, "Europe/Paris", "Europe/Paris"),
        ("Not/AZone", "Europe/Paris", "Europe/Paris"),
        ("America", None, "UTC"),  # A folder of the zone database.
        ("../../etc/passwd", "", "UTC"),
        ("x" * 101, 5, "UTC"),
        (7, None, "UTC"),
    ],
)
def test_an_unusable_zone_falls_back_without_moving_the_event(own, calendar, expected):
    start = {"dateTime": "2026-12-15T17:00:00Z", "timeZone": own}
    found = event(item(start=start), calendar)
    assert found.time_zone == expected
    assert found.starts_at == datetime(2026, 12, 15, 17, tzinfo=UTC)


def test_all_day_events_run_from_local_midnight_to_the_exclusive_end():
    found = event(day("2026-12-15", "2026-12-17"), "America/Los_Angeles")
    assert found.starts_at == datetime(2026, 12, 15, 8, tzinfo=UTC)
    assert found.ends_at == datetime(2026, 12, 17, 8, tzinfo=UTC)
    assert found.description == "Imported from Google Calendar. All day."
    # Days with a clock change are 23 and 25 hours long.
    for first, last, hours in (("2026-03-08", "2026-03-09", 23), ("2026-11-01", "2026-11-02", 25)):
        found = event(day(first, last), "America/Los_Angeles")
        length = found.ends_at.astimezone(UTC) - found.starts_at.astimezone(UTC)
        assert length == timedelta(hours=hours)
    # In Beirut, midnight itself does not exist on this day.
    skipped = event(day("2026-03-29", "2026-03-30"), "Asia/Beirut")
    assert skipped.starts_at < skipped.ends_at


def test_titles_and_places_are_plain_bounded_text():
    assert event(item(summary=None)).title == "(No title)"
    assert event(item(summary=" ‮\x00 ")).title == "(No title)"
    assert event(item(summary=["x"])).title == "(No title)"
    assert event(item(summary="<b>a</b>\r\nb‮")).title == "<b>a</b> b"
    long = event(item(summary="t" * 5000, location="p" * 5000))
    assert len(long.title) == 200 and len(long.description or "") < 600


def test_canceled_and_declined_events_are_gone():
    assert to_event({"id": "x", "status": "cancelled"}, None) == "gone"
    for answer, gone in (("declined", True), ("needsAction", False), ("tentative", False)):
        people = [{"responseStatus": "declined"}, {"self": True, "responseStatus": answer}]
        assert (to_event(item(attendees=people), None) == "gone") is gone
    assert isinstance(to_event(item(attendees="x"), None), Event)


@pytest.mark.parametrize(
    "changes",
    [
        {"eventType": "birthday"},
        {"eventType": "focusTime"},
        {"eventType": "outOfOffice"},
        {"eventType": "workingLocation"},
        {"eventType": ["default"]},
        {"start": None},
        {"start": "2026-12-15"},
        {"start": {"dateTime": "2026-12-15T09:00:00"}},  # No offset.
        {"start": {"dateTime": "soon"}},
        {"start": {"dateTime": 5, "date": 5}},
        {"start": {"date": "2026-02-30"}},
        {"end": {"dateTime": "2026-12-15T09:00:00-08:00"}},  # Zero length.
        {"end": {"dateTime": "2026-12-14T09:00:00-08:00"}},  # Backwards.
        {"start": {"dateTime": "0001-01-01T00:00:00+14:00"}},
        {"end": {"dateTime": "9999-12-31T23:59:59-12:00"}},
    ],
)
def test_events_that_cannot_be_imported_are_skipped(changes):
    assert to_event(item(**changes), "UTC") is None


def client_with(handler):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request)

    transport = httpx2.MockTransport(record)
    return HttpCalendarClient(tgc.CLIENT_ID, tgc.SECRET, transport=transport), seen


def test_the_list_request_is_exact_and_never_asks_for_private_details():
    page = {"summary": "ana@example.com", "timeZone": "UTC", "nextPageToken": "n/2=", "items": []}
    client, seen = client_with(lambda request: httpx2.Response(200, json=page))
    found = client.list_events("ya29.token", START, START + timedelta(days=14), "p/1=")
    assert (found.items, found.next_page_token, found.name) == ((), "n/2=", "ana@example.com")
    (request,) = seen
    url = urlsplit(str(request.url))
    assert request.method == "GET"
    assert f"{url.scheme}://{url.netloc}{url.path}" == (
        "https://www.googleapis.com/calendar/v3/calendars/primary/events"
    )
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    fields = query.pop("fields")
    assert query == {
        "singleEvents": "true",
        "orderBy": "startTime",
        "timeMin": "2026-12-14T09:00:00Z",
        "timeMax": "2026-12-28T09:00:00Z",
        "maxResults": "250",
        "maxAttendees": "1",
        "pageToken": "p/1=",
    }
    for private in ("description", "email", "displayName", "hangoutLink", "conferenceData"):
        assert private not in fields
    assert request.headers["authorization"] == "Bearer ya29.token"
    assert repr(client) == "HttpCalendarClient()"


def test_a_lookup_quotes_the_id_and_checks_the_answer():
    client, seen = client_with(lambda request: httpx2.Response(200, json=item(id="a/../b?c")))
    assert client.get_event("t", "a/../b?c")["summary"] == "Planning"
    assert "/events/a%2F..%2Fb%3Fc?" in str(seen[0].url)
    with pytest.raises(GoogleRejected):
        client.get_event("t", "other")


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, GoogleUnavailable),
        (403, GoogleRateLimited),
        (404, GoogleNotFound),
        (410, GoogleNotFound),
        (429, GoogleRateLimited),
        (400, GoogleRejected),
        (503, GoogleUnavailable),
    ],
)
def test_refusals_are_classified_by_status_only(status, error):
    body = {"error": {"message": "private text"}}
    client, _ = client_with(lambda request: httpx2.Response(status, json=body))
    for call in (
        lambda: client.get_event("t", "abc"),
        lambda: client.list_events("t", START, START, None),
    ):
        with pytest.raises(error) as caught:
            call()
        assert type(caught.value) is error and "private" not in str(caught.value)


@pytest.mark.parametrize(
    "payload",
    [
        {"items": {}},
        {"items": ["x"]},
        {"items": [{"summary": "no id"}]},
        {"items": [{"id": "has space"}]},
        {"items": [{"id": "x" * 1025}]},
        {"items": [item()] * 251},
        {"nextPageToken": ""},
        {"nextPageToken": 5},
        [],
    ],
)
def test_malformed_lists_are_refused(payload):
    client, _ = client_with(lambda request: httpx2.Response(200, json=payload))
    with pytest.raises(GoogleRejected):
        client.list_events("t", START, START, None)


def test_an_oversized_list_is_refused():
    body = b" " * (MAX_EVENTS_RESPONSE + 1)
    client, _ = client_with(lambda request: httpx2.Response(200, content=body))
    with pytest.raises(GoogleTooLarge):
        client.list_events("t", START, START, None)


def test_calendar_needs_its_own_google_project():
    env = {
        "FLOWPILOT_CALENDAR": "1",
        "FLOWPILOT_CALENDAR_CLIENT_ID": "456-synthetic.apps.googleusercontent.com",
        "FLOWPILOT_CALENDAR_CLIENT_SECRET": tgc.SECRET,
        "FLOWPILOT_TOKEN_KEYS": "k1:" + "A" * 43,
        "FLOWPILOT_GOOGLE_CLIENT_ID": tgc.CLIENT_ID,
    }
    assert CalendarSettings.from_environment(env).enabled
    assert not CalendarSettings.from_environment(env | {"FLOWPILOT_CALENDAR": "0"}).enabled
    same_project = "123-another.apps.googleusercontent.com"
    for name, value in (
        ("FLOWPILOT_CALENDAR_CLIENT_ID", same_project),
        ("FLOWPILOT_CALENDAR_CLIENT_ID", "123.apps.googleusercontent.com"),  # The old form.
        ("FLOWPILOT_CALENDAR_CLIENT_ID", ""),
        ("FLOWPILOT_CALENDAR_CLIENT_SECRET", ""),
        ("FLOWPILOT_TOKEN_KEYS", ""),
        ("FLOWPILOT_CALENDAR", "yes"),
    ):
        with pytest.raises(ValueError) as caught:
            CalendarSettings.from_environment(env | {name: value})
        assert tgc.SECRET not in str(caught.value)
    assert CALENDAR.scope == CALENDAR_READONLY and CALENDAR.path.endswith("/calendar")
