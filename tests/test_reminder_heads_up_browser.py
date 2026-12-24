"""Due-task reminders can start before the due day (0090)."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
import test_login_browser as lb
import test_reminder_persistence_browser as rp

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout


@pytest.fixture
def login_browser_context():
    # Pin the locale so weekday labels are known strings.
    return {"locale": "en-US"}


def weekday_label(day):
    return f"Due {day:%A}, {day:%B} {day.day}"


def before_midnight(page, context, origin, provider, name):
    """Sign in on a fake clock 20 seconds before local midnight (UTC)."""
    rp.utc_page(context, page)
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    page.clock.install(time=midnight - timedelta(minutes=2))
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    page.clock.pause_at(midnight - timedelta(seconds=20))
    return workspace, date.fromisoformat(page.evaluate("() => localDate()"))


def rows(popup):
    return popup.get_by_role("listitem")


def stored_entry(page, workspace):
    entry = json.loads(next(iter(rp.saved(page).values())))
    return entry["workspaces"][workspace]


def test_heads_up_labels_and_keys_cross_midnight(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace, day = before_midnight(page, context, origin, provider, "Heads-up labels")
    for title, days in (
        ("Due now", 0),
        ("Tomorrow task", 1),
        ("Two days task", 2),
        ("Next week task", 7),
        ("Too far task", 8),
    ):
        lb.seed_browser_work(page, workspace, [title], due_date=str(day + timedelta(days=days)))
    c = rp.open_controls(page)
    popup = c["popup"]
    c["settings"].click()
    c["taskLead"].select_option("7")
    base = f"/api/v2/workspaces/{workspace}/reminders?local_date="
    with page.expect_response(origin + base + f"{day}&task_lead_days=7"):
        c["toggle"].click()
    expected = [
        ("Due now", "Due today", ""),
        ("Tomorrow task", "Due tomorrow", ":before"),
        ("Two days task", weekday_label(day + timedelta(days=2)), ":before"),
        ("Next week task", weekday_label(day + timedelta(days=7)), ":before"),
    ]
    expect(rows(popup)).to_have_count(4)
    for index, (title, label, suffix) in enumerate(expected):
        row = rows(popup).nth(index)
        expect(row).to_contain_text(title)
        expect(row).to_contain_text(label)
        key = row.get_attribute("data-key")
        assert key is not None and key.startswith("task:")
        assert key.endswith(suffix) if suffix else not key.endswith(":before")
        # The yellow holder says "due today", so a heads-up does not get it.
        tone = row.locator(".strip-holder").get_attribute("data-tone")
        assert tone == (None if suffix else "due"), title
    expect(popup.get_by_text("Too far task", exact=True)).to_have_count(0)

    # At midnight the page relabels and rekeys before the next response arrives.
    held = []
    next_day = day + timedelta(days=1)
    page.route(f"**{base}{next_day}*", lambda route: held.append(route))
    with page.expect_request(lambda request: f"local_date={next_day}" in request.url):
        page.clock.run_for(25_000)
    expect(popup.get_by_text("Due now", exact=True)).to_have_count(0)
    expect(rows(popup)).to_have_count(3)
    expect(rows(popup).nth(0)).to_contain_text("Tomorrow task")
    expect(rows(popup).nth(0)).to_contain_text("Due today")
    assert not (rows(popup).nth(0).get_attribute("data-key") or "").endswith(":before")
    expect(rows(popup).nth(0).locator(".strip-holder")).to_have_attribute("data-tone", "due")
    expect(rows(popup).nth(1)).to_contain_text("Two days task")
    expect(rows(popup).nth(1)).to_contain_text("Due tomorrow")
    assert len(held) == 1
    held[0].continue_()
    page.unroute(f"**{base}{next_day}*")
    expect(popup.get_by_text("Too far task", exact=True)).to_be_visible()
    expect(rows(popup).nth(3)).to_contain_text(weekday_label(day + timedelta(days=8)))


def test_dismissing_heads_up_keeps_due_day_reminder(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace, day = before_midnight(page, context, origin, provider, "Heads-up dismissal")
    due = day + timedelta(days=1)
    lb.seed_browser_work(page, workspace, ["Pay rent", "Water plants"], due_date=str(due))
    c = rp.open_controls(page)
    popup = c["popup"]
    c["settings"].click()
    c["taskLead"].select_option("1")
    with page.expect_response(rp.is_poll):
        c["toggle"].click()
    expect(rows(popup)).to_have_count(2)
    rent = popup.get_by_role("listitem").filter(has_text="Pay rent")
    expect(rent).to_contain_text("Due tomorrow")
    heads_up = rent.get_attribute("data-key")
    assert heads_up is not None and heads_up.endswith(f":{due}:before")
    popup.get_by_role("button", name="Dismiss Pay rent").click()
    popup.get_by_role("button", name="Snooze Water plants").click()
    expect(popup).to_be_hidden()
    entry = stored_entry(page, workspace)
    assert entry["dismissed"] == [heads_up]
    assert len(entry["snoozed"]) == 1
    assert next(iter(entry["snoozed"])).endswith(f":{due}:before")

    # On the due day both tasks remind again under their due-day keys.
    with page.expect_response(lambda r: rp.is_poll(r) and f"local_date={due}" in r.url):
        page.clock.run_for(35_000)
    expect(rows(popup)).to_have_count(2)
    expect(rent).to_contain_text("Due today")
    expect(popup.get_by_role("listitem").filter(has_text="Water plants")).to_contain_text(
        "Due today"
    )
    due_key = heads_up.removesuffix(":before")
    assert rent.get_attribute("data-key") == due_key
    popup.get_by_role("button", name="Dismiss Pay rent").click()
    expect(rent).to_have_count(0)
    # The heads-up key ended at the start of the due day, so it is no longer saved.
    assert stored_entry(page, workspace)["dismissed"] == [due_key]


def test_task_lead_setting_persists_syncs_and_sends_param_only_when_needed(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace = rp.start(page, context, origin, provider, "Heads-up setting")
    day = page.evaluate("() => localDate()")
    url = origin + f"/api/v2/workspaces/{workspace}/reminders?local_date={day}"
    c = rp.open_controls(page)
    c["settings"].click()
    expect(c["taskLead"]).to_have_value("0")
    with page.expect_request(lambda r: "/reminders?" in r.url) as first:
        c["toggle"].click()
    assert first.value.url == url
    with page.expect_request(url + "&task_lead_days=1"):
        c["taskLead"].select_option("1")
    with page.expect_request(url + "&task_priority=high&task_lead_days=1"):
        c["priority"].select_option("high")
    with page.expect_request(url + "&task_priority=high&task_lead_days=7"):
        c["taskLead"].select_option("7")
    with page.expect_request(url + "&category=events"):
        c["category"].select_option("events")
    expect(c["taskLead"]).to_be_disabled()
    expect(c["taskLead"]).to_have_value("7")
    with page.expect_request(url + "&task_priority=high&task_lead_days=7"):
        c["category"].select_option("both")
    expect(c["taskLead"]).to_be_enabled()

    # A reload keeps the choice.
    with page.expect_request(url + "&task_priority=high&task_lead_days=7"):
        page.reload()
    c = rp.open_controls(page)
    expect(c["taskLead"]).to_have_value("7")

    # Another tab's change restarts this tab's polling with the new value.
    other = context.new_page()
    rp.utc_page(context, other)
    other.goto(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(other)
    other.get_by_label("Workspace", exact=True).select_option(workspace)
    theirs = rp.open_controls(other)
    theirs["settings"].click()
    expect(theirs["taskLead"]).to_have_value("7")
    with page.expect_request(url + "&task_priority=high&task_lead_days=2"):
        theirs["taskLead"].select_option("2")
    expect(c["taskLead"]).to_have_value("2")
    other.close()
