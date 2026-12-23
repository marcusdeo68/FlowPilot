"""Event times read the same in every view: the viewer's own time first (0138, FP-091)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
import test_month_calendar_browser as month
from test_reminder_persistence_browser import open_controls
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

DRAW = """event => {
    const row = document.createElement("li");
    renderEventTimes(row, event);
    return {
        lines: [...row.children].map(line => line.textContent),
        times: [...row.querySelectorAll("time")].map(time => time.dateTime),
    };
}"""


def midday_zone():
    """A zone where it is about noon, so "today" cannot change while a test runs."""
    offset = (12 - datetime.now(UTC).hour + 12) % 24 - 12
    # Etc/GMT names invert the sign: Etc/GMT-3 is UTC+3.
    return "Etc/GMT" if offset == 0 else f"Etc/GMT{-offset:+d}"


def clock(moment):
    return f"{moment.hour % 12 or 12}:{moment:%M} {'AM' if moment.hour < 12 else 'PM'}"


def draw(page, starts, ends, zone):
    result = page.evaluate(DRAW, {"starts_at": starts, "ends_at": ends, "time_zone": zone})
    assert result["times"] == [starts, ends]
    return [" ".join(line.split()) for line in result["lines"]]


def check(page, now, own_zone, cases):
    """Draw each (start, end, event zone, line, note) at a fixed moment. A zone of None
    is the viewer's own, and a note of None means that no second line may appear."""
    page.clock.set_fixed_time(now)
    expected = {
        (starts, ends, zone or own_zone): [line, note] if note else [line]
        for starts, ends, zone, line, note in cases
    }
    assert len(expected) == len(cases)
    assert {key: draw(page, *key) for key in expected} == expected


@pytest.mark.parametrize(
    "login_browser_context",
    [{"locale": "en-US", "timezone_id": midday_zone()}],
    ids=["midday"],
)
def test_every_view_shows_the_viewers_time(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Event times")
    # Kolkata is on a half hour, so its clock differs from any Etc/GMT zone.
    starts = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(minutes=10)
    ends = starts + timedelta(minutes=30)
    title = "Imported standup"
    item = {
        "kind": "event",
        "title": title,
        "starts_at": starts.isoformat(),
        "ends_at": ends.isoformat(),
        "time_zone": "Asia/Kolkata",
    }
    api(page, f"/api/v2/workspaces/{workspace}/work", {"item": item})
    here, there = (
        starts.astimezone(ZoneInfo(name))
        for name in (login_browser_context["timezone_id"], "Asia/Kolkata")
    )
    first, last = clock(here), clock(here + timedelta(minutes=30))
    line = f"Today, {first.removesuffix(last[-3:])} to {last}"
    note = f"{clock(there)} in Kolkata"
    if there.date() != here.date():
        note = f"{there:%a}, {there:%b} {there.day}, {note}"

    mobile.view(page, "Today")
    today = page.locator("#today-event-items li")
    expect(today.locator("span")).to_have_text([line, note])

    mobile.view(page, "Work items")
    row = page.locator("#work-items > li").filter(has_text=title)
    expect(row.locator(".row-date")).to_have_text(f"Today {first}")
    lb.open_entry(row)
    facts = row.locator(".entry-details")
    expect(facts.locator("span:has(time)")).to_have_text([line])
    expect(facts.get_by_text(note, exact=True)).to_be_visible()

    lb.open_more_actions(row)
    row.get_by_role("button", name="Share with workspace", exact=True).click()
    review = page.get_by_role("form", name="Review workspace sharing")
    own_time = review.locator("dt").filter(has_text="Your time").locator("+ dd")
    expect(own_time).to_have_text(line)
    review.get_by_role("button", name="Close sharing review", exact=True).click()

    month.open_calendar(page)
    agenda = f"Event · {first} – {last}"
    expect(page.locator("#month-agenda ul li")).to_contain_text(agenda)
    page.get_by_role("button", name="Week", exact=True).click()
    expect(page.locator('#schedule-week-days [aria-current="date"] ul li')).to_contain_text(agenda)

    open_controls(page)["toggle"].click()
    popup = page.get_by_role("complementary", name="Reminders")
    expect(popup.locator("li")).to_contain_text(f"Starts {first}")


@pytest.mark.parametrize(
    "login_browser_context",
    [{"locale": "en-US", "timezone_id": "America/Los_Angeles"}],
    ids=["en-US-Los_Angeles"],
)
def test_dates_ranges_and_the_other_zones_time(login_browser, login_browser_context):
    page, _, origin, _, _, _ = login_browser
    page.goto(origin + "/api/v2/workspace")
    own = login_browser_context["timezone_id"]
    # Monday 21 December 2026, noon in Los Angeles.
    check(
        page,
        datetime(2026, 12, 21, 20, tzinfo=UTC),
        own,
        [
            ("2026-12-21T17:21:00Z", "2026-12-21T17:51:00Z", None, "Today, 9:21 to 9:51 AM", None),
            (
                "2026-12-22T19:30:00Z",
                "2026-12-22T20:30:00Z",
                None,
                "Tomorrow, 11:30 AM to 12:30 PM",
                None,
            ),
            (
                "2026-12-23T18:00:00Z",
                "2026-12-23T19:00:00Z",
                None,
                "Wed, Dec 23, 10:00 to 11:00 AM",
                None,
            ),
            # Across midnight, several days, the new year, and in another year.
            (
                "2026-12-22T07:30:00Z",
                "2026-12-22T08:30:00Z",
                None,
                "Today, 11:30 PM to tomorrow, 12:30 AM",
                None,
            ),
            (
                "2026-12-21T07:30:00Z",
                "2026-12-21T08:30:00Z",
                None,
                "Sun, Dec 20, 11:30 PM to today, 12:30 AM",
                None,
            ),
            (
                "2026-12-23T18:00:00Z",
                "2026-12-26T00:00:00Z",
                None,
                "Wed, Dec 23, 10:00 AM to Fri, Dec 25, 4:00 PM",
                None,
            ),
            (
                "2027-01-01T06:00:00Z",
                "2027-01-01T09:00:00Z",
                None,
                "Thu, Dec 31, 10:00 PM to Fri, Jan 1, 2027, 1:00 AM",
                None,
            ),
            (
                "2025-12-22T18:00:00Z",
                "2025-12-22T19:00:00Z",
                None,
                "Mon, Dec 22, 2025, 10:00 to 11:00 AM",
                None,
            ),
            # The other zone's time carries its date only when that differs too.
            (
                "2026-12-22T01:00:00Z",
                "2026-12-22T02:00:00Z",
                "Europe/London",
                "Today, 5:00 to 6:00 PM",
                "Tue, Dec 22, 1:00 AM in London",
            ),
            # Phoenix shares this clock in summer only: offsets count, not zone names.
            (
                "2026-07-01T17:00:00Z",
                "2026-07-01T18:00:00Z",
                "America/Phoenix",
                "Wed, Jul 1, 10:00 to 11:00 AM",
                None,
            ),
            *(
                (
                    "2026-12-21T18:00:00Z",
                    "2026-12-21T19:00:00Z",
                    zone,
                    "Today, 10:00 to 11:00 AM",
                    note,
                )
                for zone, note in (
                    ("Europe/London", "6:00 PM in London"),
                    ("America/Argentina/Buenos_Aires", "3:00 PM in Buenos Aires"),
                    ("America/Phoenix", "11:00 AM in Phoenix"),
                    ("US/Pacific", None),  # Another name for the viewer's own clock.
                    # Zones that are not places keep their short name.
                    ("UTC", "6:00 PM UTC"),
                    ("Etc/GMT+5", "1:00 PM GMT-5"),
                    ("US/Eastern", "1:00 PM EST"),
                    # A zone this browser does not know falls back to UTC.
                    ("Moon/Tranquility", "6:00 PM UTC"),
                )
            ),
        ],
    )


@pytest.mark.parametrize(
    "login_browser_context",
    [{"locale": "en-US", "timezone_id": "America/Los_Angeles"}],
    ids=["en-US-Los_Angeles"],
)
def test_clock_changes_name_the_zone(login_browser, login_browser_context):
    page, _, origin, _, _, _ = login_browser
    page.goto(origin + "/api/v2/workspace")
    # Los Angeles repeats 1:00 to 2:00 AM on 1 November 2026 and skips 2:00 to 3:00 AM
    # on 14 March 2027. London changes a week before, on 25 October.
    check(
        page,
        datetime(2026, 10, 26, 19, tzinfo=UTC),
        login_browser_context["timezone_id"],
        [
            (
                "2026-11-01T08:30:00Z",
                "2026-11-01T09:10:00Z",
                None,
                "Sun, Nov 1, 1:30 AM PDT to 1:10 AM PST",
                None,
            ),
            (
                "2026-11-01T08:30:00Z",
                "2026-11-01T09:30:00Z",
                None,
                "Sun, Nov 1, 1:30 AM PDT to 1:30 AM PST",
                None,
            ),
            (
                "2026-11-01T08:15:00Z",
                "2026-11-01T08:45:00Z",
                None,
                "Sun, Nov 1, 1:15 to 1:45 AM PDT",
                None,
            ),
            (
                "2026-11-01T09:30:00Z",
                "2026-11-01T10:30:00Z",
                None,
                "Sun, Nov 1, 1:30 to 2:30 AM PST",
                None,
            ),
            (
                "2026-11-02T18:00:00Z",
                "2026-11-02T19:00:00Z",
                None,
                "Mon, Nov 2, 10:00 to 11:00 AM",
                None,
            ),
            (
                "2027-03-14T09:30:00Z",
                "2027-03-14T10:30:00Z",
                None,
                "Sun, Mar 14, 2027, 1:30 AM PST to 3:30 AM PDT",
                None,
            ),
            # The offset on the day counts: seven hours to London this week, then eight.
            (
                "2026-10-28T17:00:00Z",
                "2026-10-28T18:00:00Z",
                "Europe/London",
                "Wed, Oct 28, 10:00 to 11:00 AM",
                "5:00 PM in London",
            ),
            (
                "2026-11-04T17:00:00Z",
                "2026-11-04T18:00:00Z",
                "Europe/London",
                "Wed, Nov 4, 9:00 to 10:00 AM",
                "5:00 PM in London",
            ),
            # Phoenix agrees at the start and, once Los Angeles changes, differs at the end.
            (
                "2026-11-01T08:30:00Z",
                "2026-11-01T10:30:00Z",
                "America/Phoenix",
                "Sun, Nov 1, 1:30 AM PDT to 2:30 AM PST",
                "ends 3:30 AM in Phoenix",
            ),
        ],
    )


# An imported 10:00 AM London meeting, seen from Paris, as in the original report.
LONDON = ("2026-07-03T09:00:00Z", "2026-07-03T09:30:00Z")


@pytest.mark.parametrize(
    ("login_browser_context", "lines"),
    [
        (
            {"locale": "en-US", "timezone_id": "Europe/Paris"},
            ["Today, 11:00 to 11:30 AM", "10:00 AM in London"],
        ),
        (
            {"locale": "en-GB", "timezone_id": "Europe/Paris"},
            ["Today, 11:00 to 11:30", "10:00 in London"],
        ),
        (
            {"locale": "de-DE", "timezone_id": "Europe/Paris"},
            ["Today, 11:00 to 11:30", "10:00 in London"],
        ),
        # Korean puts the day period first, so it stays on both times.
        (
            {"locale": "ko-KR", "timezone_id": "Europe/Paris"},
            ["Today, 오전 11:00 to 오전 11:30", "오전 10:00 in London"],
        ),
    ],
    ids=["en-US", "en-GB", "de-DE", "ko-KR"],
)
def test_locale_clocks(login_browser, login_browser_context, lines):
    page, _, origin, _, _, _ = login_browser
    page.goto(origin + "/api/v2/workspace")
    now = datetime(2026, 7, 3, 6, tzinfo=UTC)
    check(page, now, "Europe/Paris", [(*LONDON, "Europe/London", *lines)])
    # Dates follow the locale too, whatever its order and punctuation.
    page.clock.set_fixed_time(now - timedelta(days=7))
    shown = page.evaluate(
        """value => new Intl.DateTimeFormat(undefined, {
            weekday: "short", month: "short", day: "numeric",
        }).format(new Date(value))""",
        LONDON[0],
    )
    shown = " ".join(shown.split())
    assert draw(page, *LONDON, "Europe/Paris") == [lines[0].replace("Today", shown)]


@pytest.mark.parametrize(
    "login_browser_context",
    [{"locale": "en-US", "timezone_id": "America/Los_Angeles"}],
    ids=["en-US-Los_Angeles"],
)
def test_a_page_left_open_past_midnight_stops_saying_tomorrow(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, _, _, _ = login_browser
    # Monday 21 December 2026, 11:58 PM in Los Angeles.
    page.clock.install(time=datetime(2026, 12, 22, 7, 58, tzinfo=UTC))
    page.goto(origin + "/api/v2/workspace")
    event = {
        "starts_at": "2026-12-22T17:00:00Z",
        "ends_at": "2026-12-22T18:00:00Z",
        "time_zone": "UTC",
    }
    page.evaluate(
        """event => {
            const row = document.createElement("li");
            row.id = "left-open";
            renderEventTimes(row, event);
            document.body.append(row);
        }""",
        event,
    )
    lines = page.locator("#left-open > span")
    expect(lines).to_have_text(["Tomorrow, 9:00 to 10:00 AM", "5:00 PM UTC"])
    page.clock.run_for(5 * 60_000)
    expect(lines).to_have_text(["Today, 9:00 to 10:00 AM", "5:00 PM UTC"])
    stamps = page.locator("#left-open time")
    expect(stamps.first).to_have_attribute("datetime", event["starts_at"])
    expect(stamps.last).to_have_attribute("datetime", event["ends_at"])
