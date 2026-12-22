"""The week agenda in Chromium: local days, DST, stale answers, errors, items, phones (0067)."""

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

GB = {"locale": "en-GB"}
US = {"locale": "en-US"}


def start(page, context, origin, provider, name, zone, now):
    """Sign in and create a workspace, then fix the browser's zone and clock.

    The page is never reloaded after the clock moves, because the session's expiry
    timer is computed from the browser clock on load.
    """
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    context.new_cdp_session(page).send("Emulation.setTimezoneOverride", {"timezoneId": zone})
    page.clock.set_fixed_time(now)
    return f"/api/v2/workspaces/{workspace}"


def task(page, base, title, due, **extra):
    return api(
        page, base + "/work", {"item": {"kind": "task", "title": title, "due_date": due}, **extra}
    )


def event(page, base, title, starts, ends):
    item = {
        "kind": "event",
        "title": title,
        "starts_at": starts,
        "ends_at": ends,
        "time_zone": "UTC",
    }
    return api(page, base + "/work", {"item": item})


def move(page, base, item, target):
    return api(
        page,
        f"{base}/work/{item['id']}/transitions",
        {"expected_version": item["version"], "target": target},
    )


def open_week(page):
    """Open Schedule and switch to Week, returning the week request's query."""
    page.get_by_label("Work view", exact=True).select_option("schedule")
    with page.expect_request("**/work-week?**") as requested:
        page.get_by_role("button", name="Week", exact=True).click()
    return parse_qs(urlsplit(requested.value.url).query)


def days(page):
    return page.locator("#schedule-week-days > li")


def text(locator):
    """Visible text with ICU's narrow and ordinary no-break spaces made plain."""
    return locator.inner_text().replace(" ", " ").replace(" ", " ")


@pytest.mark.parametrize("login_browser_context", [GB], ids=["en-GB"])
def test_week_groups_items_by_local_day_in_los_angeles(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    # Wednesday 2 January 2030, 22:30 in Los Angeles (already 3 January in UTC).
    base = start(
        page,
        context,
        origin,
        provider,
        "LA week",
        "America/Los_Angeles",
        datetime(2030, 1, 3, 6, 30, tzinfo=UTC),
    )
    task(page, base, "Monday overdue", "2029-12-31")
    task(page, base, "Wednesday normal", "2030-01-02")
    high = task(
        page,
        base,
        "<b>Wednesday high</b>",
        "2030-01-02",
        priority="high",
        repeat={"unit": "weekly", "interval": 1},
    )
    api(page, f"{base}/work/{high['id']}/checklist", {"expected_version": 1, "text": "Step"})
    task(page, base, "Before the week", "2029-12-30")
    done = move(
        page,
        base,
        move(page, base, task(page, base, "Finished", "2030-01-01"), "active"),
        "completed",
    )
    assert done["data"]["status"] == "completed"
    late = event(page, base, "Late night", "2030-01-03T07:30:00Z", "2030-01-03T08:30:00Z")
    multi = event(page, base, "Retreat", "2029-12-31T18:00:00Z", "2030-01-02T20:00:00Z")
    event(page, base, "Standup", "2030-01-03T17:00:00Z", "2030-01-03T17:30:00Z")
    move(
        page,
        base,
        event(page, base, "Canceled meeting", "2030-01-03T18:00:00Z", "2030-01-03T19:00:00Z"),
        "canceled",
    )

    page.get_by_label("Work view", exact=True).select_option("schedule")
    list_button = page.get_by_role("button", name="List", exact=True)
    week_button = page.get_by_role("button", name="Week", exact=True)
    expect(page.get_by_role("group", name="Show schedule as")).to_be_visible()
    expect(list_button).to_have_attribute("aria-pressed", "true")
    expect(week_button).to_have_attribute("aria-pressed", "false")
    deadlines = page.get_by_role("list", name="Task deadlines", exact=True)
    expect(deadlines.get_by_text("Wednesday normal", exact=True)).to_be_visible()
    expect(page.locator("#work-items").get_by_text("Standup", exact=True)).to_be_visible()
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    with page.expect_request("**/work-week?**") as requested:
        week_button.click()
    query = parse_qs(urlsplit(requested.value.url).query)
    assert query == {
        "start_date": ["2029-12-31"],
        "window_start": ["2029-12-31T08:00:00.000Z"],
        "window_end": ["2030-01-07T08:00:00.000Z"],
    }
    expect(week_button).to_have_attribute("aria-pressed", "true")
    expect(list_button).to_have_attribute("aria-pressed", "false")
    expect(week_button).to_be_focused()
    expect(page.get_by_role("list", name="Task deadlines", exact=True)).to_be_hidden()
    expect(page.locator("#schedule-events-heading")).to_be_hidden()
    heading = page.locator("#schedule-week-heading")
    expect(heading).to_have_text("Week of Monday, 31 December 2029")
    expect(page.locator("#schedule-week-zone")).to_have_text(
        "Times are in your time zone: America/Los_Angeles"
    )
    expect(page.locator("#schedule-week-status")).to_have_text(
        "Week of Monday, 31 December 2029: 3 events, 3 tasks."
    )
    expect(days(page)).to_have_count(7)
    expect(page.locator("#schedule-week-days h4")).to_have_count(7)
    monday, tuesday, wednesday, thursday = (days(page).nth(index) for index in range(4))
    expect(monday.locator("h4")).to_have_text("Monday 31 December")
    expect(wednesday.locator("h4")).to_have_text("Wednesday 2 January · Today")
    expect(page.locator('#schedule-week-days > li[aria-current="date"]')).to_have_count(1)
    expect(wednesday).to_have_attribute("aria-current", "date")
    expect(days(page).nth(6).get_by_text("Nothing scheduled.", exact=True)).to_be_visible()

    assert "Monday overdue" in text(monday)
    assert "Task · Overdue" in text(monday)
    assert "Retreat" in text(monday) and "From 10:00, continues" in text(monday)
    assert "All day (continues)" in text(tuesday)
    # Events first, then tasks by priority (high before normal).
    expect(wednesday.locator("ul > li > button")).to_have_text(
        ["Retreat", "Late night", "<b>Wednesday high</b>", "Wednesday normal"]
    )
    wednesday_text = text(wednesday)
    assert "Until 12:00" in wednesday_text
    assert "From 23:30, continues" in wednesday_text
    assert "Task · High priority · Repeats weekly · Checklist 0/1" in wednesday_text
    assert "Overdue" not in wednesday_text
    expect(wednesday.locator("b")).to_have_count(0)
    expect(thursday.locator("ul > li > button")).to_have_text(["Late night", "Standup"])
    assert "Until 0:30" in text(thursday)
    assert "Event · 9:00 – 9:30" in text(thursday)
    expect(thursday.locator("time").first).to_have_attribute("datetime", late["data"]["ends_at"])
    expect(monday.locator("time")).to_have_attribute("datetime", multi["data"]["starts_at"])
    for absent in ("Before the week", "Finished", "Canceled meeting"):
        expect(page.locator("#schedule-week-days").get_by_text(absent)).to_have_count(0)
    assert not [url for url in requests if "/work-schedule" in url or "/work-due-page" in url]

    # List stays the default behaviour and comes back unchanged.
    with page.expect_request("**/work-schedule?**"):
        list_button.click()
    expect(page.locator("#schedule-week")).to_be_hidden()
    expect(page.get_by_role("list", name="Task deadlines", exact=True)).to_be_visible()
    expect(page.locator("#work-items").get_by_text("Standup", exact=True)).to_be_visible()


@pytest.mark.parametrize("login_browser_context", [US], ids=["en-US"])
def test_week_starts_on_the_locale_first_day(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    start(
        page,
        context,
        origin,
        provider,
        "US week",
        "America/Los_Angeles",
        datetime(2030, 1, 3, 6, 30, tzinfo=UTC),
    )
    assert open_week(page)["start_date"] == ["2029-12-30"]
    expect(days(page).first.locator("h4")).to_have_text("Sunday, December 30")
    # Without week information the browser falls back to Monday.
    page.evaluate(
        """() => {
            delete Intl.Locale.prototype.getWeekInfo;
            delete Intl.Locale.prototype.weekInfo;
        }"""
    )
    assert page.evaluate("() => new Intl.Locale('en-US').weekInfo === undefined")
    with page.expect_request("**/work-week?**") as requested:
        page.get_by_role("button", name="This week", exact=True).click()
    assert parse_qs(urlsplit(requested.value.url).query)["start_date"] == ["2029-12-31"]
    expect(days(page).first.locator("h4")).to_have_text("Monday, December 31")


@pytest.mark.parametrize("login_browser_context", [US], ids=["en-US"])
def test_week_across_new_york_fall_back(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    base = start(
        page,
        context,
        origin,
        provider,
        "DST week",
        "America/New_York",
        datetime(2030, 11, 5, 15, tzinfo=UTC),
    )
    # 01:30-01:45 EST, the second (repeated) 01:30 that night.
    event(page, base, "Repeated hour", "2030-11-03T06:30:00Z", "2030-11-03T06:45:00Z")
    event(page, base, "Late Sunday", "2030-11-04T04:30:00Z", "2030-11-04T05:30:00Z")
    query = open_week(page)
    assert query == {
        "start_date": ["2030-11-03"],
        "window_start": ["2030-11-03T04:00:00.000Z"],
        "window_end": ["2030-11-10T05:00:00.000Z"],
    }
    sunday, monday = days(page).nth(0), days(page).nth(1)
    expect(sunday.locator("h4")).to_have_text("Sunday, November 3")
    expect(sunday.locator("ul > li > button")).to_have_text(["Repeated hour", "Late Sunday"])
    assert "Event · 1:30 AM – 1:45 AM" in text(sunday)
    assert "From 11:30 PM, continues" in text(sunday)
    expect(monday.locator("ul > li > button")).to_have_text(["Late Sunday"])
    assert "Until 12:30 AM" in text(monday)
    for index in range(2, 7):
        expect(days(page).nth(index).get_by_text("Nothing scheduled.", exact=True)).to_be_visible()


# Hold the first matching response until the test releases it.
HOLD = """key => {
    const originalFetch = window.fetch.bind(window);
    let held = false;
    window.fetch = async (url, options) => {
        const response = await originalFetch(url, options);
        if (held || !String(url).includes(key)) return response;
        held = true;
        await new Promise(resolve => { window.releaseWeek = resolve; });
        setTimeout(() => { window.weekReleased = true; }, 0);
        return response;
    };
}"""


@pytest.mark.parametrize("login_browser_context", [GB], ids=["en-GB"])
def test_week_discards_stale_answers_and_handles_errors(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    base = start(
        page, context, origin, provider, "Stale weeks", "UTC", datetime(2030, 1, 2, 12, tzinfo=UTC)
    )
    task(page, base, "Next week task", "2030-01-08")
    task(page, base, "Third week task", "2030-01-15")
    open_week(page)
    heading = page.locator("#schedule-week-heading")
    status = page.locator("#schedule-week-status")
    expect(heading).to_have_text("Week of Monday, 31 December 2029")
    next_week = page.get_by_role("button", name="Next week", exact=True)

    page.evaluate(HOLD, "start_date=2030-01-07")
    next_week.click()
    page.wait_for_function("() => typeof window.releaseWeek === 'function'")
    expect(next_week).to_be_enabled()
    next_week.click()
    expect(heading).to_have_text("Week of Monday, 14 January 2030")
    expect(status).to_have_text("Week of Monday, 14 January 2030: 0 events, 1 task.")
    page.evaluate("() => window.releaseWeek()")
    page.wait_for_function("() => window.weekReleased === true")
    expect(heading).to_have_text("Week of Monday, 14 January 2030")
    expect(page.get_by_text("Third week task", exact=True)).to_be_visible()
    expect(page.get_by_text("Next week task", exact=True)).to_have_count(0)
    expect(next_week).to_be_focused()
    this_week = page.get_by_role("button", name="This week", exact=True)
    this_week.click()
    expect(status).to_have_text("Week of Monday, 31 December 2029: 0 events, 0 tasks.")
    expect(this_week).to_be_focused()
    page.get_by_role("button", name="Previous week", exact=True).click()
    expect(heading).to_have_text("Week of Monday, 24 December 2029")

    # A temporary failure offers Retry week.
    page.route("**/work-week?**", lambda route: route.fulfill(status=503), times=1)
    next_week.click()
    expect(page.get_by_text("Could not load this week.", exact=True)).to_be_visible()
    retry = page.get_by_role("button", name="Retry week", exact=True)
    retry.click()
    expect(status).to_have_text("Week of Monday, 31 December 2029: 0 events, 0 tasks.")
    expect(retry).to_be_hidden()
    expect(heading).to_be_focused()

    # Access denial clears Schedule; refreshing workspaces restores it.
    page.route("**/work-week?**", lambda route: route.fulfill(status=403), times=1)
    next_week.click()
    expect(
        page.get_by_text(
            "Schedule is unavailable. Refresh your workspaces to try again.", exact=True
        )
    ).to_be_visible()
    expect(page.locator("#schedule-week")).to_be_hidden()
    page.get_by_role("button", name="Refresh workspaces", exact=True).click()
    expect(page.get_by_text("Next week task", exact=True)).to_be_visible()

    # A workspace switch while a week is loading discards the old answer.
    page.evaluate("() => { delete window.releaseWeek; window.weekReleased = false; }")
    page.evaluate(HOLD, "start_date=2030-01-14")
    next_week.click()
    page.wait_for_function("() => typeof window.releaseWeek === 'function'")
    second = lb.create_workspace_in_browser(page, origin, "Empty weeks")
    expect(page.get_by_label("Workspace", exact=True)).to_have_value(second)
    expect(status).to_have_text("Week of Monday, 31 December 2029: 0 events, 0 tasks.")
    page.evaluate("() => window.releaseWeek()")
    page.wait_for_function("() => window.weekReleased === true")
    expect(status).to_have_text("Week of Monday, 31 December 2029: 0 events, 0 tasks.")
    expect(page.get_by_text("Third week task", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Week", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )

    # An expired session signs out.
    page.route("**/work-week?**", lambda route: route.fulfill(status=401), times=1)
    next_week.click()
    expect(
        page.get_by_text("Your session is unavailable. Sign in to open a workspace.", exact=True)
    ).to_be_visible()
    expect(page.locator("#schedule-week")).to_be_hidden()


@pytest.mark.parametrize("login_browser_context", [GB], ids=["en-GB"])
def test_week_opens_items_and_reports_truncation(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    base = start(
        page,
        context,
        origin,
        provider,
        "Open from week",
        "UTC",
        datetime(2030, 1, 2, 12, tzinfo=UTC),
    )
    task(page, base, "Next week task", "2030-01-09")
    event(page, base, "Next week meeting", "2030-01-08T09:00:00Z", "2030-01-08T10:00:00Z")
    open_week(page)
    page.get_by_role("button", name="Next week", exact=True).click()
    heading = page.locator("#schedule-week-heading")
    expect(heading).to_have_text("Week of Monday, 7 January 2030")
    work_view = page.get_by_label("Work view", exact=True)
    rows = page.locator("#work-items > li")

    page.get_by_role("button", name="Next week task", exact=True).click()
    expect(work_view).to_have_value("saved-task")
    expect(work_view.locator("option:checked")).to_have_text("Saved task")
    expect(work_view).to_be_focused()
    expect(page.locator("#schedule-week")).to_be_hidden()
    expect(rows).to_have_count(1)
    lb.open_more_actions(rows.first)
    expect(rows.first.get_by_role("button", name="Start task", exact=True)).to_be_visible()
    expect(rows.first).to_contain_text("Due 2030-01-09")

    work_view.select_option("schedule")
    expect(heading).to_have_text("Week of Monday, 7 January 2030")
    expect(page.get_by_role("button", name="Week", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    page.get_by_role("button", name="Next week meeting", exact=True).click()
    expect(work_view.locator("option:checked")).to_have_text("Saved event")
    lb.open_more_actions(rows.first)
    expect(rows.first.get_by_role("button", name="Cancel event", exact=True)).to_be_visible()
    work_view.select_option("schedule")
    expect(heading).to_have_text("Week of Monday, 7 January 2030")

    def truncated(route):
        response = route.fetch()
        body = response.json()
        body["more_tasks"] = True
        route.fulfill(response=response, body=json.dumps(body))

    page.get_by_role("button", name="This week", exact=True).click()
    expect(heading).to_have_text("Week of Monday, 31 December 2029")
    page.route("**/work-week?**", truncated, times=1)
    page.get_by_role("button", name="Next week", exact=True).click()
    status = page.locator("#schedule-week-status")
    expect(status).to_have_text(
        "Week of Monday, 7 January 2030: 1 event, 1 task. "
        "Days from 9 January 2030 onward may be incomplete."
    )
    notes = page.locator("#schedule-week-days .week-note")
    expect(notes).to_have_count(5)
    expect(days(page).nth(2).locator(".week-note")).to_have_text(
        "This day may have more items than shown."
    )
    expect(days(page).nth(1).locator(".week-note")).to_have_count(0)
    with page.expect_request("**/work-due-page?**") as due:
        page.get_by_role("button", name="Open due tasks", exact=True).click()
    assert parse_qs(urlsplit(due.value.url).query)["from_date"] == ["2030-01-09"]
    expect(work_view).to_have_value("due")
    expect(page.get_by_label("Show due tasks from", exact=True)).to_have_value("2030-01-09")
    expect(rows.get_by_text("Next week task", exact=True)).to_be_visible()


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE["414"], mobile.MOBILE_DARK],
    ids=["360", "414", "360-dark"],
)
def test_week_fits_phones_and_passes_axe(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    csp = []
    page.on(
        "console", lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None
    )
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, mobile.LONG)
    base = f"/api/v2/workspaces/{workspace}"
    today = page.evaluate("() => localDate()")
    task(page, base, mobile.LONG, today, priority="high")
    now = datetime.now(UTC).replace(microsecond=0)
    # Spans every day of the current week, whichever day the test runs.
    event(
        page,
        base,
        "y" * 200,
        (now - timedelta(days=8)).isoformat(),
        (now + timedelta(days=30)).isoformat(),
    )
    open_week(page)
    page.locator("#schedule-week-days").get_by_text(mobile.LONG, exact=True).wait_for()
    expect(
        page.locator("#schedule-week-days").get_by_text("All day (continues)").first
    ).to_be_visible()
    mobile.check(page, "week agenda", width)
    next_week = page.get_by_role("button", name="Next week", exact=True)
    heading = page.locator("#schedule-week-heading")
    before = heading.inner_text()
    mobile.tab_to(page, next_week)
    page.keyboard.press("Enter")
    expect(heading).not_to_have_text(before)
    expect(next_week).to_be_focused()
    mobile.check(page, "next week", width)
    assert csp == []
