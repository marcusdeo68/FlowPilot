"""All-day events show their own date, in zones on both sides of UTC (0150, FP-096)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
import test_event_times_browser as times
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
import test_month_calendar_browser as month
import test_reminder_notifications_browser as notifications
from flowpilot_api.calendar_events import to_event
from flowpilot_api.work_service import Principal, WorkService
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def named(day):
    return f"{day:%a}, {day:%b} {day.day}"


def short(day):
    return f"{day:%b} {day.day}"


DRAW = """dates => dates.map(([start_date, end_date]) => {
    const row = document.createElement("li");
    renderEventTimes(row, { start_date, end_date });
    document.body.append(row);
    return row.textContent;
})"""


@pytest.mark.parametrize(
    "login_browser_context",
    [{"locale": "en-US", "timezone_id": zone} for zone in ("America/Los_Angeles", "Asia/Tokyo")],
    ids=["west", "east"],
)
def test_every_view_shows_the_calendar_date(login_browser, login_browser_context, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "All day")
    today = datetime.now(ZoneInfo(login_browser_context["timezone_id"])).date()
    first = today + timedelta(days=3)
    second, after = first + timedelta(days=1), first + timedelta(days=2)
    with pg[0].connect() as c:
        issuer = c.execute(text("SELECT issuer FROM users LIMIT 1")).scalar_one()
    for title, end in (("Conference", after), ("Holiday", second)):
        event = to_event(
            {"summary": title, "start": {"date": str(first)}, "end": {"date": str(end)}},
            "Europe/London",
        )
        WorkService(pg[0]).create_work(
            Principal(issuer, "new-browser-user"), UUID(workspace), event
        )
    lines = {
        "Conference": f"All day, {named(first)} to {named(second)}",
        "Holiday": f"All day, {named(first)}",
    }

    mobile.view(page, "Today")
    for title, line in lines.items():
        row = page.locator("#today-event-items li").filter(has_text=title)
        expect(row.locator("span")).to_have_text([line])

    mobile.view(page, "Work items")
    for title, line in lines.items():
        row = page.locator("#work-items > li").filter(has_text=title)
        expect(row.locator(".row-date")).to_have_text(f"{short(first)} all day")
        lb.open_entry(row)
        expect(row.locator(".entry-details .event-time")).to_have_text(line)
        expect(row).not_to_contain_text("12:00")

    # Sharing shows the date that the others will see, and no midnight.
    row = page.locator("#work-items > li").filter(has_text="Holiday")
    lb.open_more_actions(row)
    row.get_by_role("button", name="Share with workspace", exact=True).click()
    review = page.get_by_role("form", name="Review workspace sharing")
    expect(review.locator("dt").filter(has_text="Date").locator("+ dd")).to_have_text(
        lines["Holiday"]
    )
    expect(review).not_to_contain_text("T00:00")
    review.get_by_role("button", name="Close sharing review", exact=True).click()

    # Only the title and description can be edited; the dates stay.
    lb.open_more_actions(row)
    row.get_by_role("button", name="Edit event", exact=True).click()
    editor = page.locator("#event-editor")
    expect(editor.get_by_text("This event lasts all day.", exact=False)).to_be_visible()
    for label in ("Time zone", "Start date and time", "End date and time"):
        expect(editor.get_by_label(label, exact=True)).to_be_hidden()
    editor.get_by_label("Event title", exact=True).fill("Day off")
    editor.get_by_role("button", name="Save event changes", exact=True).click()
    expect(page.get_by_text("Event updated.", exact=True)).to_be_visible()
    row = page.locator("#work-items > li").filter(has_text="Day off")
    expect(row.locator(".row-date")).to_have_text(f"{short(first)} all day")
    # A new event still offers its times.
    page.get_by_role("button", name="New event", exact=True).click()
    expect(editor.get_by_label("Start date and time", exact=True)).to_be_visible()
    editor.get_by_role("button", name="Close event editor", exact=True).click()

    month.open_calendar(page)
    for date_, titles in (
        (first - timedelta(days=1), []),
        (first, ["Conference", "Day off"]),
        (second, ["Conference"]),
        (after, []),
    ):
        if date_.month != today.month:
            page.goto(origin + "/api/v2/workspace")
            mobile.view(page, "Calendar")
            page.locator("#next-month").click()
        month.day(page, date_).click()
        entries = page.locator("#month-agenda ul li")
        expect(entries).to_have_count(len(titles))
        for title in titles:
            expect(entries.filter(has_text=title)).to_contain_text("Event · All day")

    page.get_by_role("button", name="Week", exact=True).click()
    heading = page.locator(f"#week-day-{first}")
    expect(page.locator("#schedule-week-days > li").first).to_be_visible()
    if not heading.count():
        page.locator("#next-week").click()
    listed = page.locator("#schedule-week-days > li").filter(has=heading).locator("ul li")
    expect(listed).to_have_count(2)
    expect(listed.first).to_contain_text("Event · All day")

    page.get_by_role("button", name="List", exact=True).click()
    row = page.locator("#work-items > li").filter(has_text="Day off")
    expect(row.locator(".row-date")).to_have_text(f"{short(first)} all day")


@pytest.mark.parametrize(
    "login_browser_context",
    [
        {"locale": "en-US", "timezone_id": zone}
        for zone in ("Pacific/Kiritimati", "Etc/GMT+12", "America/Los_Angeles")
    ],
    ids=["plus14", "minus12", "clock-change"],
)
def test_the_date_is_the_same_in_every_zone(login_browser, login_browser_context):
    page, _, origin, _, _, _ = login_browser
    page.goto(origin + "/api/v2/workspace")
    zone = ZoneInfo(login_browser_context["timezone_id"])
    # The clocks change in Los Angeles on 1 November 2026. Start just before midnight.
    page.clock.install(time=datetime(2026, 10, 31, 23, 58, tzinfo=zone).astimezone(UTC))
    page.goto(origin + "/api/v2/workspace")
    dates = [
        ("2026-10-31", "2026-11-01"),
        ("2026-11-01", "2026-11-02"),
        ("2026-10-31", "2026-11-03"),
        ("2026-11-01", "2026-11-04"),
        ("2026-12-31", "2027-01-02"),
        ("2028-02-28", "2028-03-01"),
    ]
    assert page.evaluate(DRAW, dates) == [
        "All day, today",
        "All day, tomorrow",
        "All day, today to Mon, Nov 2",
        "All day, tomorrow to Tue, Nov 3",
        "All day, Thu, Dec 31 to Fri, Jan 1, 2027",
        "All day, Mon, Feb 28, 2028 to Tue, Feb 29, 2028",
    ]
    # A page left open past midnight corrects itself.
    page.clock.run_for(4 * 60_000)
    assert page.locator("body > li .event-time").all_text_contents()[:4] == [
        "All day, Sat, Oct 31",
        "All day, today",
        "All day, Sat, Oct 31 to tomorrow",
        "All day, today to Tue, Nov 3",
    ]


@pytest.mark.parametrize(
    "login_browser_context",
    [{"locale": "en-US", "timezone_id": times.midday_zone()}],
    ids=["midday"],
)
def test_an_all_day_event_neither_reminds_nor_wakes_a_hidden_tab(
    login_browser, login_browser_context, pg
):
    page, _, origin, provider, _, _ = login_browser
    workspace = notifications.start(page, origin, provider, "Quiet day")
    # Its midnight is 40 minutes away, as it can be in the calendar's own zone.
    notifications.seed_event(page, workspace, "Synthetic holiday", 40)
    with pg[0].begin() as c:
        c.execute(
            text("""UPDATE work_items SET start_date=CURRENT_DATE + 1, end_date=CURRENT_DATE + 2
            WHERE kind='event'""")
        )
    notifications.opt_in(page)
    polls = notifications.requests_to(page, "/reminders?")
    with page.expect_response(lambda response: "/work-events?" in response.url):
        notifications.hide(page)
    page.clock.fast_forward(45 * 60_000)
    page.wait_for_timeout(500)
    assert polls == [] and notifications.notices(page) == []
