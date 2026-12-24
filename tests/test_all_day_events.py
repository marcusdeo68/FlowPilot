"""All-day Google Calendar events keep their calendar date (0150, FP-096). No network."""

from datetime import UTC, date, datetime, timedelta

import pytest
import test_calendar_events as ce
import test_calendar_import as ci
from alembic import command
from flowpilot_api.calendar_events import to_event
from flowpilot_api.work_service import Principal, WorkService
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

env = ci.env
connected = ci.connected
postgres = pytest.mark.postgres


def all_day(number, first, days=1, **changes):
    """A Google all-day event: its end date is the day after the last day."""
    return (
        ci.google_event(number)
        | {
            "start": {"date": first.isoformat()},
            "end": {"date": (first + timedelta(days=days)).isoformat()},
        }
        | changes
    )


def dates(row):
    return row["start_date"], row["end_date"]


@pytest.mark.parametrize(
    ("first", "last", "zone"),
    [
        ("2026-12-23", "2026-12-24", "Europe/London"),
        ("2026-12-23", "2026-12-26", "America/Los_Angeles"),
        ("2026-12-23", "2026-12-24", "Pacific/Kiritimati"),
        ("2026-12-23", "2026-12-24", "Etc/GMT+12"),
        ("2026-03-08", "2026-03-09", "America/Los_Angeles"),  # Clocks go forward.
        ("2026-11-01", "2026-11-02", "America/Los_Angeles"),  # Clocks go back.
        ("2026-03-29", "2026-03-30", "Asia/Beirut"),  # Midnight does not exist.
    ],
)
def test_the_calendar_date_is_kept_in_every_zone(first, last, zone):
    found = ce.event(ce.day(first, last), zone)
    assert (found.start_date, found.end_date) == (
        date.fromisoformat(first),
        date.fromisoformat(last),
    )
    assert found.starts_at < found.ends_at


def test_a_timed_midnight_event_is_not_all_day():
    start = {"dateTime": "2026-12-23T00:00:00-08:00", "timeZone": "America/Los_Angeles"}
    found = ce.event(ce.item(start=start, end={"dateTime": "2026-12-24T00:00:00-08:00"}))
    assert found.start_date is None and found.end_date is None


@pytest.mark.parametrize(
    "value",
    [
        ce.day("2026-12-23", "2026-12-23"),
        ce.day("2026-12-24", "2026-12-23"),
        ce.item(start={"date": "2026-12-15"}),  # A date with a timed end.
        ce.item(end={"date": "2026-12-16"}),
    ],
)
def test_impossible_date_ranges_are_skipped(value):
    assert to_event(value, "UTC") is None


@postgres
def test_import_follows_an_event_between_timed_and_all_day(env, connected):
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    env.fake.listing = [all_day(1, tomorrow, 3)]
    assert ci.counts(ci.run(env, connected)) == {"added": 1}
    (stored,) = ci.work(env)
    assert dates(stored) == (tomorrow, tomorrow + timedelta(days=3))
    assert ci.counts(ci.run(env, connected)) == {}

    env.fake.listing = [ci.google_event(1)]
    assert ci.counts(ci.run(env, connected)) == {"updated": 1}
    (stored,) = ci.work(env)
    assert dates(stored) == (None, None) and stored["version"] == 2

    env.fake.listing = [all_day(1, tomorrow)]
    assert ci.counts(ci.run(env, connected)) == {"updated": 1}
    (stored,) = ci.work(env)
    assert dates(stored) == (tomorrow, tomorrow + timedelta(days=1))
    assert stored["version"] == 3


@postgres
def test_rows_from_before_0150_stay_readable_and_untouched_ones_get_dates(env, connected):
    client, headers = connected
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    env.fake.listing = [all_day(1, tomorrow), all_day(2, tomorrow)]
    ci.run(env, connected)
    kept = ci.by_title(env)["Meeting 2"]
    path = f"/api/v2/workspaces/{env.workspace}/work"
    edited = client.patch(
        f"{path}/{kept['id']}/event-details",
        json={"details": {"title": "Mine", "description": None}, "expected_version": 1},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    with env.engine.begin() as c:  # As the import stored them before the migration.
        c.execute(text("UPDATE work_items SET start_date=NULL, end_date=NULL"))
    listed = client.get(path, headers=headers).json()
    assert [item["data"]["start_date"] for item in listed] == [None, None]
    assert ci.counts(ci.run(env, connected)) == {"updated": 1, "kept": 1}
    stored = ci.by_title(env)
    assert dates(stored["Meeting 1"]) == (tomorrow, tomorrow + timedelta(days=1))
    assert dates(stored["Mine"]) == (None, None)


@postgres
def test_editing_keeps_the_dates_and_refuses_times(env, connected):
    client, headers = connected
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    env.fake.listing = [all_day(1, tomorrow)]
    ci.run(env, connected)
    (stored,) = ci.work(env)
    path = f"/api/v2/workspaces/{env.workspace}/work/{stored['id']}/event-details"
    body = {"details": {"title": "Renamed", "description": None}, "expected_version": 1}
    times = {
        "time_zone": "Europe/London",
        "starts_at": f"{tomorrow}T09:00",
        "ends_at": f"{tomorrow}T10:00",
    }
    refused = client.patch(path, json=body | {"schedule": times}, headers=headers)
    assert refused.status_code == 422
    assert refused.json()["detail"] == "The dates of an all-day event cannot be changed here"
    changed = client.patch(path, json=body, headers=headers)
    assert changed.status_code == 200, changed.text
    data = changed.json()["data"]
    assert (data["title"], data["start_date"]) == ("Renamed", tomorrow.isoformat())
    assert data["end_date"] == (tomorrow + timedelta(days=1)).isoformat()


@postgres
@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
def test_lists_follow_the_viewers_date_not_the_calendars_zone(env, connected, zone):
    client, headers = connected
    today = datetime.now(UTC).date()
    day = timedelta(days=1)
    env.fake.time_zone = zone
    env.fake.listing = [
        all_day(1, today - day, summary="Yesterday"),
        all_day(2, today + day, summary="Tomorrow"),
    ]
    ci.run(env, connected)
    base = f"/api/v2/workspaces/{env.workspace}"
    for route in ("work-events", "work-schedule"):

        def titles(value, url=f"{base}/{route}"):
            page = client.get(url, params={"local_date": str(value)}, headers=headers)
            assert page.status_code == 200, page.text
            return [item["data"]["title"] for item in page.json()["items"]]

        assert titles(today - day) == ["Yesterday", "Tomorrow"]
        assert titles(today) == ["Tomorrow"]
        # A wrong device clock counts as at most one day away.
        assert titles("1999-01-01") == ["Yesterday", "Tomorrow"]
        assert titles("9999-12-31") == ["Tomorrow"]
        # Without a date, the event ends when its own zone's day does.
        assert "Tomorrow" in client.get(f"{base}/{route}", headers=headers).text
        for bad in ("2026-02-30", "today", "2026-1-1"):
            refused = client.get(f"{base}/{route}", params={"local_date": bad}, headers=headers)
            assert refused.status_code == 422
    # A week compares dates too, whatever the event's instants are.
    for start, expected in ((today + day, 1), (today + 2 * day, 0)):
        begins = datetime(start.year, start.month, start.day, tzinfo=UTC)
        week = WorkService(env.engine).list_week(
            Principal(env.issuer, "member"),
            env.workspace,
            start_date=start,
            window_start=begins,
            window_end=begins + timedelta(days=7),
        )
        assert len(week.events) == expected


@postgres
def test_the_viewers_date_never_grants_access(env, connected):
    env.fake.listing = [all_day(1, datetime.now(UTC).date())]
    ci.run(env, connected)
    other, headers = ci.gc.browser(env, "owner")
    for route in ("work-events", "work-schedule"):
        page = other.get(
            f"/api/v2/workspaces/{env.workspace}/{route}",
            params={"local_date": str(datetime.now(UTC).date())},
            headers=headers,
        )
        assert page.status_code == 200 and page.json()["items"] == []


@postgres
def test_all_day_events_never_become_reminders(env, connected):
    # A zone whose next midnight is within the hour, when a reminder used to fire.
    now = datetime.now(UTC)
    offset = (24 - now.hour - 1 + 12) % 24 - 12
    env.fake.time_zone = "Etc/GMT" if offset == 0 else f"Etc/GMT{-offset:+d}"
    tomorrow = (now + timedelta(hours=offset)).date() + timedelta(days=1)
    timed = now + timedelta(minutes=2)
    env.fake.listing = [
        all_day(1, tomorrow),
        ci.google_event(2)
        | {
            "start": {"dateTime": timed.isoformat()},
            "end": {"dateTime": (timed + timedelta(hours=1)).isoformat()},
        },
    ]
    assert ci.counts(ci.run(env, connected)) == {"added": 2}
    stored = ci.by_title(env)["Meeting 1"]
    assert timedelta(0) < stored["starts_at"] - now <= timedelta(hours=1)
    found = WorkService(env.engine).reminder_candidates(
        Principal(env.issuer, "member"),
        env.workspace,
        local_date=tomorrow,
        event_lead_minutes=60,
    )
    assert [event.title for event in found.events] == ["Meeting 2"]


@postgres
def test_the_export_has_the_dates(env, connected):
    client, headers = connected
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    env.fake.listing = [all_day(1, tomorrow)]
    ci.run(env, connected)
    exported = client.get(f"/api/v2/workspaces/{env.workspace}/export", headers=headers)
    assert exported.status_code == 200, exported.text
    assert f'"start_date":"{tomorrow}"' in exported.text.replace(": ", ":")


@postgres
def test_the_create_api_takes_no_all_day_dates(env, connected):
    client, headers = connected
    item = {
        "kind": "event",
        "title": "Holiday",
        "time_zone": "Europe/Paris",
        "starts_at": "2030-01-02T00:00:00+01:00",
        "ends_at": "2030-01-03T00:00:00+01:00",
        "start_date": "2030-01-02",
        "end_date": "2030-01-03",
    }
    path = f"/api/v2/workspaces/{env.workspace}/work"
    refused = client.post(path, json={"item": item}, headers=headers)
    assert refused.status_code == 422 and "only from Google Calendar" in refused.text
    assert ci.work(env) == []


@postgres
def test_migration_checks_dates_and_refuses_to_lose_them(env, connected, pg):
    env.fake.listing = [all_day(1, datetime.now(UTC).date()), ci.google_event(2)]
    ci.run(env, connected)
    for change in ("end_date=NULL", "start_date=NULL", "end_date=start_date"):
        with pytest.raises(DBAPIError), env.engine.begin() as c:
            c.execute(text(f"UPDATE work_items SET {change} WHERE start_date IS NOT NULL"))
    # The previous version names neither column when it adds work, and tasks take no dates.
    insert = """INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
        status {columns}) SELECT gen_random_uuid(), workspace_id, creator_id, owner_id, 'task',
        'Old code', 'open' {values} FROM work_items LIMIT 1"""
    with env.engine.begin() as c:
        c.execute(text(insert.format(columns="", values="")))
    with pytest.raises(DBAPIError), env.engine.begin() as c:
        c.execute(
            text(
                insert.format(
                    columns=", start_date, end_date",
                    values=", DATE '2030-01-01', DATE '2030-01-02'",
                )
            )
        )
    engine, config = pg
    with pytest.raises(DBAPIError, match="all-day events exist"), engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0035_ai_usage_candidates")
    with engine.begin() as c:
        c.execute(text("UPDATE work_items SET start_date=NULL, end_date=NULL"))
        config.attributes["connection"] = c
        command.downgrade(config, "0035_ai_usage_candidates")
        assert (
            c.execute(text("SELECT * FROM work_items"))
            .keys()
            .isdisjoint({"start_date", "end_date"})
        )
        command.upgrade(config, "head")
    assert [dates(row) for row in ci.work(env)] == [(None, None)] * 2
