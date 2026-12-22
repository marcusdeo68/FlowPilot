"""Calendar navigation, local dates, partial failures and phone accessibility."""

from datetime import UTC, datetime

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
import test_week_agenda_browser as week

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def open_calendar(page):
    from playwright.sync_api import expect

    lb.open_navigation(page)
    button = page.locator("#workspace-views #show-calendar")
    expect(button).to_have_accessible_name("Calendar")
    button.click()
    expect(page.locator("#schedule-month")).to_be_visible()


def day(page, date):
    return page.locator(f'#schedule-month button[data-date="{date}"]')


@pytest.mark.parametrize("login_browser_context", [week.GB], ids=["en-GB"])
def test_month_opens_tasks_and_events_on_local_dates(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    # March in UTC but still leap day in Los Angeles.
    base = week.start(
        page,
        context,
        origin,
        provider,
        "Leap day",
        "America/Los_Angeles",
        datetime(2028, 3, 1, 7, 30, tzinfo=UTC),
    )
    week.task(page, base, "<b>Leap day</b>", "2028-02-29")
    week.event(page, base, "Night shift", "2028-03-01T07:00:00Z", "2028-03-01T09:00:00Z")
    week.event(page, base, "Ends at midnight", "2028-02-29T06:00:00Z", "2028-02-29T08:00:00Z")
    open_calendar(page)
    expect(page.locator('#schedule-month button[data-date^="2028-02-"]')).to_have_count(29)
    today = day(page, "2028-02-29")
    expect(today).to_have_attribute("aria-current", "date")
    expect(today).to_have_attribute("aria-pressed", "true")
    expect(today.locator("small")).to_be_visible()
    agenda = page.locator("#month-agenda")
    titles = agenda.get_by_role("button")
    expect(titles).to_have_text(["Night shift", "<b>Leap day</b>"])
    expect(agenda.locator("b")).to_have_count(0)
    day(page, "2028-02-28").click()
    expect(today).to_have_attribute("aria-pressed", "false")
    expect(titles).to_have_text(["Ends at midnight"])
    today.click()
    agenda.get_by_role("button", name="<b>Leap day</b>", exact=True).click()
    selected = page.get_by_label("Work view", exact=True).locator("option:checked")
    expect(selected).to_have_text("Saved task")
    expect(page.locator("#work-items > li")).to_contain_text("Due 2028-02-29")

    # A truncated answer only affects dates at or after its cutoff in that week.
    def truncate(route):
        response = route.fetch()
        route.fulfill(response=response, json={**response.json(), "more_tasks": True})

    page.route("**/work-week?*start_date=2028-02-28*", truncate, times=1)
    open_calendar(page)
    expect(agenda.locator(".week-note")).to_be_visible()
    day(page, "2028-02-28").click()
    expect(agenda.locator(".week-note")).to_have_count(0)
    page.locator("#next-month").click()
    day(page, "2028-03-01").click()
    expect(titles).to_have_text(["Night shift"])
    titles.click()
    expect(selected).to_have_text("Saved event")
    expect(page.locator("#work-items > li")).to_contain_text("Night shift")


@pytest.mark.parametrize("login_browser_context", [week.US], ids=["en-US"])
def test_month_creates_event_for_selected_day(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    base = week.start(
        page,
        context,
        origin,
        provider,
        "Choose event day",
        "America/New_York",
        datetime(2030, 11, 1, 12, tzinfo=UTC),
    )
    open_calendar(page)
    day(page, "2030-11-03").click()
    page.locator("#new-event").click()
    expect(page.locator("#event-zone")).to_have_value("America/New_York")
    expect(page.locator("#event-start")).to_have_value("2030-11-03T09:00")
    expect(page.locator("#event-end")).to_have_value("2030-11-03T10:00")
    page.locator("#event-title").fill("Planning session")
    with page.expect_response(origin + base + "/work-events") as created:
        page.locator("#save-event").click()
    assert created.value.status == 201
    agenda = page.locator("#month-agenda")
    expect(agenda.get_by_role("button", name="Planning session")).to_be_visible()
    assert "9:00 AM" in week.text(agenda) and "10:00 AM" in week.text(agenda)


@pytest.mark.parametrize("login_browser_context", [week.US], ids=["en-US"])
def test_month_retries_and_discards_late_responses(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    base = week.start(
        page,
        context,
        origin,
        provider,
        "Year boundary",
        "UTC",
        datetime(2029, 12, 31, 12, tzinfo=UTC),
    )
    week.task(page, base, "End of year", "2029-12-31")
    week.task(page, base, "New year", "2030-01-01")
    # December spans six Sunday-first rows. Fail one interior week of January.
    page.route(
        "**/work-week?*start_date=2030-01-13*", lambda route: route.fulfill(status=503), times=1
    )
    open_calendar(page)
    agenda = page.locator("#month-agenda")
    expect(agenda).to_contain_text("End of year")
    page.locator("#next-month").click()
    retry = page.locator("#retry-month")
    expect(retry).to_be_visible()
    expect(agenda.get_by_text("End of year")).to_be_hidden()
    retry.click()
    day(page, "2030-01-01").click()
    expect(agenda).to_contain_text("New year")
    expect(retry).to_be_hidden()

    page.evaluate(week.HOLD, "start_date=2029-12-09")
    page.locator("#previous-month").click()
    page.wait_for_function("() => typeof window.releaseWeek === 'function'")
    page.locator("#next-month").click()
    day(page, "2030-01-01").click()
    expect(agenda).to_contain_text("New year")
    page.evaluate("() => window.releaseWeek()")
    page.wait_for_function("() => window.weekReleased === true")
    expect(agenda).to_contain_text("New year")
    page.locator("#this-month").click()
    expect(agenda).to_contain_text("End of year")


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE["414"], mobile.MOBILE_DARK],
    ids=["360", "414", "360-dark"],
)
def test_month_fits_phones_and_passes_axe(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    base = week.start(
        page,
        context,
        origin,
        provider,
        "Mobile calendar",
        "America/New_York",
        datetime(2030, 11, 1, 12, tzinfo=UTC),
    )
    week.task(page, base, mobile.LONG, "2030-11-03")
    week.event(page, base, "y" * 200, "2030-11-03T06:30:00Z", "2030-11-03T06:45:00Z")
    open_calendar(page)
    day(page, "2030-11-03").press("Enter")
    agenda = page.locator("#month-agenda")
    expect(agenda).to_contain_text(mobile.LONG)
    expect(agenda).to_contain_text("y" * 200)
    assert "1:30 AM" in week.text(agenda)
    mobile.check(page, "month agenda", login_browser_context["viewport"]["width"])


@pytest.mark.parametrize("login_browser_context", [week.US], ids=["en-US"])
@pytest.mark.parametrize("status", [401, 403])
def test_month_prioritizes_lost_access_over_transient_failures(login_browser, status):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    week.start(
        page,
        context,
        origin,
        provider,
        "Access changes",
        "UTC",
        datetime(2030, 1, 1, 12, tzinfo=UTC),
    )
    held = []
    page.route("**/work-week?*start_date=2030-01-06*", lambda route: held.append(route))
    page.route("**/work-week?*start_date=2030-01-13*", lambda route: route.fulfill(status=503))
    with page.expect_response(lambda r: "/work-week?" in r.url and r.status == 503):
        open_calendar(page)
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1
    held[0].fulfill(status=status)
    expect(page.locator("#schedule-month")).to_be_hidden()
    expect(page.locator("#month-agenda")).to_be_empty()
    if status == 401:
        expect(page.locator("#session-status")).to_contain_text("session is unavailable")
    else:
        expect(page.locator("#work-status")).to_contain_text("Schedule is unavailable")
