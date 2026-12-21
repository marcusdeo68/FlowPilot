"""Reminder choices, snoozes and dismissals persist in this browser (0089)."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import test_login_browser as lb

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

PREFIX = "flowpilot.reminders.v1."
UNSAVED = "Reminders work on this page, but this browser isn't saving your reminder choices."


def utc_page(context, page):
    context.new_cdp_session(page).send("Emulation.setTimezoneOverride", {"timezoneId": "UTC"})


def start(page, context, origin, provider, name):
    """Sign in on a fixed fake clock and create a workspace."""
    utc_page(context, page)
    noon = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    page.clock.install(time=noon - timedelta(days=1))
    lb.open_workspace(page, origin, provider)
    return lb.create_workspace_in_browser(page, origin, name)


def seed_event(page, workspace, title, minutes):
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    starts = datetime.now(UTC) + timedelta(minutes=minutes)
    saved = lb.fetch(
        page,
        f"/api/v2/workspaces/{workspace}/work",
        method="POST",
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body=json.dumps(
            {
                "item": {
                    "title": title,
                    "kind": "event",
                    "time_zone": "UTC",
                    "starts_at": starts.isoformat(),
                    "ends_at": (starts + timedelta(hours=1)).isoformat(),
                }
            }
        ),
    )
    assert saved["status"] == 201, saved


def own_id(page):
    return json.loads(lb.fetch(page, "/api/v2/me")["text"])["id"]


def saved(page):
    return page.evaluate(
        "prefix => Object.fromEntries(Object.keys(localStorage)"
        ".filter(key => key.startsWith(prefix)).map(key => [key, localStorage.getItem(key)]))",
        PREFIX,
    )


def open_controls(page):
    lb.open_settings(page)
    return {
        "toggle": page.get_by_role("button", name="In-app reminders"),
        "settings": page.get_by_text("Reminder settings", exact=True),
        "category": page.get_by_label("Remind me about"),
        "priority": page.get_by_label("Due task priority"),
        "lead": page.get_by_label("Before an event starts"),
        "duration": page.get_by_label("Snooze for"),
        "taskLead": page.get_by_label("Remind about due tasks"),
        "popup": page.get_by_role("complementary", name="Reminders"),
    }


def is_poll(response):
    return "/reminders?" in response.url and response.request.method == "GET"


@pytest.mark.parametrize(("width", "close_menu"), [(320, False), (320, True), (1280, False)])
def test_sidebar_settings_and_collapsed_popup_focus(login_browser, width, close_menu):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.set_viewport_size({"width": width, "height": 900})
    lb.open_workspace(page, origin, provider)
    lb.wait_for_workspace_list(page)
    summary = page.locator(".app-sidebar #sidebar-settings > summary")
    expect(summary).to_be_hidden()
    workspace = lb.create_workspace_in_browser(page, origin, "Sidebar reminders")
    lb.seed_browser_work(page, workspace, ["Collect books"], due_date=page.evaluate("localDate()"))
    lb.open_navigation(page)
    expect(summary).to_be_visible()
    expect(summary).to_have_text("Settings")
    expect(page.locator("#toggle-reminders")).to_be_hidden()
    summary.press("Enter")
    expect(page.locator(".app-sidebar")).to_have_css(
        "position", "sticky" if width > 640 else "static"
    )
    page.locator("#reminder-settings > summary").press("Space")
    expect(page.get_by_label("Remind me about")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="In-app reminders").click()
    summary.press("Enter")
    menu = page.locator("#workspace-menu")
    if close_menu:
        menu.press("Enter")
        expect(summary).to_be_hidden()
    dismiss = page.get_by_role("button", name="Dismiss reminders", exact=True)
    dismiss.press("Enter")
    expect(page.locator("#reminder-popup")).to_be_hidden()
    focus_target = menu if close_menu else summary
    expect(focus_target).to_be_focused()
    expect(focus_target).to_be_in_viewport()
    expect(page.locator("#toggle-reminders")).to_be_hidden()


def test_reminder_choices_and_acknowledgements_survive_reload(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace = start(page, context, origin, provider, "Saved reminders")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Water plants", "Call the plumber"], due_date=day)
    seed_event(page, workspace, "Standup soon", 10)
    c = open_controls(page)
    popup = c["popup"]
    c["settings"].click()
    c["duration"].select_option("15")
    c["lead"].select_option("30")
    with page.expect_response(is_poll):
        c["toggle"].click()
    expect(popup.get_by_text("Water plants", exact=True)).to_be_visible()
    expect(popup.get_by_text("Standup soon", exact=True)).to_be_visible()
    popup.get_by_role("button", name="Dismiss Water plants").click()
    popup.get_by_role("button", name="Snooze Standup soon").click()
    expect(popup.get_by_text("Call the plumber", exact=True)).to_be_visible()

    stored = saved(page)
    assert list(stored) == [PREFIX + own_id(page)]
    text = next(iter(stored.values()))
    for secret in ("Water plants", "Call the plumber", "Standup soon", "new-browser-user"):
        assert secret not in text
    assert "csrf" not in text.lower()

    with page.expect_response(is_poll):
        page.reload()
    c = open_controls(page)
    popup = c["popup"]
    expect(c["toggle"]).to_have_attribute("aria-pressed", "true")
    c["settings"].click()
    expect(c["duration"]).to_have_value("15")
    expect(c["lead"]).to_have_value("30")
    expect(popup.get_by_text("Call the plumber", exact=True)).to_be_visible()
    expect(popup.get_by_text("Water plants", exact=True)).to_have_count(0)
    expect(popup.get_by_text("Standup soon", exact=True)).to_have_count(0)
    # The snooze ends on time after the reload too.
    with page.expect_response(is_poll):
        page.clock.fast_forward(15 * 60_000 + 31_000)
    expect(popup.get_by_text("Standup soon", exact=True)).to_be_visible()
    expect(popup.get_by_text("Water plants", exact=True)).to_have_count(0)


def test_dismiss_snooze_and_settings_sync_across_tabs(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace = start(page, context, origin, provider, "Two tab reminders")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Pay rent", "Book flights"], due_date=day)
    seed_event(page, workspace, "Team lunch", 10)
    other = context.new_page()
    utc_page(context, other)
    other.goto(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(other)
    other.get_by_label("Workspace", exact=True).select_option(workspace)
    assert page.evaluate("() => document.hidden") is False
    assert other.evaluate("() => document.hidden") is False
    first, second = open_controls(page), open_controls(other)

    # Turning reminders on in one tab turns them on in the other.
    with other.expect_response(is_poll):
        with page.expect_response(is_poll):
            first["toggle"].click()
    expect(second["toggle"]).to_have_attribute("aria-pressed", "true")
    for c in (first, second):
        expect(c["popup"].get_by_text("Pay rent", exact=True)).to_be_visible()

    # A dismissal hides the row in the other tab without a request.
    other_polls = []
    other.on("request", lambda r: other_polls.append(r.url) if "/reminders?" in r.url else None)
    first["popup"].get_by_role("button", name="Dismiss Pay rent").click()
    expect(second["popup"].get_by_text("Pay rent", exact=True)).to_have_count(0)
    expect(second["popup"].get_by_text("Book flights", exact=True)).to_be_visible()
    assert other_polls == []

    # Snoozing everything in the second tab hides the first tab's popup.
    second["popup"].get_by_role("button", name="Snooze 5 minutes").click()
    expect(second["popup"]).to_be_hidden()
    expect(first["popup"]).to_be_hidden()

    # A settings change in one tab restarts the other's polling with the new query.
    second["settings"].click()
    with page.expect_response(lambda r: is_poll(r) and "category=events" in r.url):
        second["category"].select_option("events")
    first["settings"].click()
    expect(first["category"]).to_have_value("events")

    # Turning reminders off in one tab turns them off in the other.
    first["toggle"].click()
    expect(second["toggle"]).to_have_attribute("aria-pressed", "false")
    expect(second["popup"]).to_be_hidden()
    other.close()


def test_sign_out_forgets_reminder_storage_but_expiry_keeps_it(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace = start(page, context, origin, provider, "Sign out reminders")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Renew passport", "Buy stamps"], due_date=day)
    c = open_controls(page)
    with page.expect_response(is_poll):
        c["toggle"].click()
    c["popup"].get_by_role("button", name="Dismiss Renew passport").click()
    key = PREFIX + own_id(page)
    assert key in saved(page)

    # An expired session keeps the saved choices for the next sign-in.
    page.route(
        f"{origin}/api/v2/workspaces/{workspace}/reminders?*",
        lambda route: route.fulfill(status=401, json={"detail": "Unauthorized"}),
        times=1,
    )
    page.clock.fast_forward(31_000)
    expect(page.get_by_text("Your session is unavailable.", exact=False)).to_be_visible()
    assert key in saved(page)
    with page.expect_response(is_poll):
        page.reload()
    c = open_controls(page)
    expect(c["toggle"]).to_have_attribute("aria-pressed", "true")
    expect(c["popup"].get_by_text("Buy stamps", exact=True)).to_be_visible()
    expect(c["popup"].get_by_text("Renew passport", exact=True)).to_have_count(0)

    # Signing out removes them.
    with page.expect_response(
        lambda r: r.url == origin + "/api/v2/session" and r.request.method == "DELETE"
    ) as logout:
        page.get_by_role("button", name="Sign out", exact=True).click()
    assert logout.value.status == 204
    sign_in = page.get_by_role("link", name="Sign in", exact=True)
    expect(sign_in).to_be_visible()
    assert saved(page) == {}
    sign_in.click()
    lb.open_workspace(page, origin, provider)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    c = open_controls(page)
    expect(c["toggle"]).to_have_attribute("aria-pressed", "false")
    with page.expect_response(is_poll):
        c["toggle"].click()
    expect(c["popup"].get_by_text("Renew passport", exact=True)).to_be_visible()


@pytest.mark.parametrize("case", ["not-json", "hostile", "oversized", "many-workspaces"])
def test_untrusted_reminder_storage_fails_safe(login_browser, case):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    workspace = start(page, context, origin, provider, "Untrusted storage")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Feed the cat"], due_date=day)
    key = PREFIX + own_id(page)
    others = [str(uuid4()) for _ in range(25)]
    value = {
        "not-json": "{not json",
        "hostile": json.dumps(
            {
                "workspaces": {
                    workspace: {
                        "enabled": "yes",
                        "preferences": {
                            "category": "<img src=x>",
                            "priority": 3,
                            "lead": "999",
                            "duration": "5",
                            "taskLead": "999",
                        },
                        "dismissed": [
                            "<script>alert(1)</script>",
                            {"x": 1},
                            f"task:{uuid4()}:2999-01-01:after",
                        ],
                        "snoozed": {"task:not-a-key": 9e15},
                        "touched": "soon",
                    }
                }
            }
        ),
        "oversized": json.dumps(
            {"workspaces": {workspace: {"enabled": True}}, "pad": "x" * 40_000}
        ),
        "many-workspaces": json.dumps(
            {"workspaces": {id: {"enabled": True, "touched": 1} for id in others}}
        ),
    }[case]
    page.evaluate("([key, value]) => localStorage.setItem(key, value)", [key, value])
    page.reload()
    lb.wait_for_workspace_list(page)
    c = open_controls(page)
    expect(c["toggle"]).to_have_attribute("aria-pressed", "false")
    c["settings"].click()
    expect(c["category"]).to_have_value("both")
    expect(c["priority"]).to_have_value("all")
    expect(c["lead"]).to_have_value("15")
    expect(c["taskLead"]).to_have_value("0")
    with page.expect_response(is_poll):
        c["toggle"].click()
    expect(c["popup"].get_by_text("Feed the cat", exact=True)).to_be_visible()
    # The page rewrote the entry in its own shape.
    entry = json.loads(saved(page)[key])
    assert set(entry) == {"workspaces"}
    stored = entry["workspaces"]
    assert stored[workspace]["enabled"] is True
    assert len(stored) <= 20
    assert set(stored) <= {workspace, *others}
    assert stored[workspace]["dismissed"] == []
    assert stored[workspace]["preferences"]["taskLead"] == "0"
    assert errors == []


def test_far_future_snooze_is_clamped(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace = start(page, context, origin, provider, "Clamped snooze")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Return library books"], due_date=day)
    c = open_controls(page)
    with page.expect_response(is_poll):
        c["toggle"].click()
    row = c["popup"].locator("li").filter(has_text="Return library books")
    occurrence = row.get_attribute("data-key")
    key = PREFIX + own_id(page)
    stored = json.loads(saved(page)[key])
    stored["workspaces"][workspace]["snoozed"] = {occurrence: 9e15}
    page.evaluate("([key, value]) => localStorage.setItem(key, value)", [key, json.dumps(stored)])
    with page.expect_response(is_poll):
        page.reload()
    c = open_controls(page)
    expect(c["popup"].get_by_text("Return library books", exact=True)).to_have_count(0)
    # A snooze never lasts longer than the longest choice, 30 minutes.
    with page.expect_response(is_poll):
        page.clock.fast_forward(30 * 60_000 + 31_000)
    expect(c["popup"].get_by_text("Return library books", exact=True)).to_be_visible()


def test_reminders_work_when_browser_storage_fails(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    context.add_init_script(
        "Storage.prototype.setItem = function () {"
        " throw new DOMException('full', 'QuotaExceededError'); };"
    )
    workspace = start(page, context, origin, provider, "No storage")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Water the garden", "Sweep the porch"], due_date=day)
    c = open_controls(page)
    with page.expect_response(is_poll):
        c["toggle"].click()
    expect(c["popup"].get_by_text("Water the garden", exact=True)).to_be_visible()
    status = page.locator("#reminders-status")
    expect(status).to_contain_text(UNSAVED)
    c["popup"].get_by_role("button", name="Dismiss Water the garden").click()
    expect(c["popup"].get_by_text("Water the garden", exact=True)).to_have_count(0)
    expect(c["popup"].get_by_text("Sweep the porch", exact=True)).to_be_visible()
    expect(status).to_contain_text(UNSAVED)
    assert errors == []


def test_other_tab_sign_out_stops_saving_and_keeps_focus(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    workspace = start(page, context, origin, provider, "Other tab sign out")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Check the mail"], due_date=day)
    other = context.new_page()
    utc_page(context, other)
    other.goto(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(other)
    other.get_by_label("Workspace", exact=True).select_option(workspace)
    first = open_controls(page)
    with page.expect_response(is_poll):
        first["toggle"].click()
    dismiss = first["popup"].get_by_role("button", name="Dismiss Check the mail")
    dismiss.focus()
    expect(dismiss).to_be_focused()

    # Sign out in the other tab: this tab hides its reminders and keeps focus usable.
    with other.expect_response(
        lambda r: r.url == origin + "/api/v2/session" and r.request.method == "DELETE"
    ):
        other.get_by_role("button", name="Sign out", exact=True).click()
    expect(first["toggle"]).to_have_attribute("aria-pressed", "false")
    expect(first["popup"]).to_be_hidden()
    expect(first["toggle"]).to_be_focused()
    assert saved(page) == {}

    # This stale page must not write the removed entry back.
    first["toggle"].click()
    expect(page.get_by_text("Your session is unavailable.", exact=False)).to_be_visible()
    assert saved(page) == {}
    other.close()
