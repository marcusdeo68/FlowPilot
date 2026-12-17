"""Background reminder notifications while a FlowPilot tab is open (0103)."""

import json
import time
from datetime import UTC, datetime, timedelta

import pytest
import test_login_browser as lb
from test_reminder_persistence_browser import PREFIX, is_poll, open_controls, saved, seed_event

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout


@pytest.fixture
def login_browser_context():
    """Run in a time zone where it is about midday, so the hidden tab's midnight wake
    (0103) never falls inside these tests' fake-clock waits unless a test moves there."""
    offset = (12 - datetime.now(UTC).hour + 12) % 24 - 12  # in -12..+11 hours
    # Etc/GMT names invert the sign: Etc/GMT-3 is UTC+3.
    zone = "Etc/GMT" if offset == 0 else f"Etc/GMT{-offset:+d}"
    return {"timezone_id": zone}


TITLE = "FlowPilot"
BODY = "You have a reminder. Open FlowPilot to see it."
TAG = "flowpilot-reminder"
SCOPE = "/api/v2/workspace"

# Headless Chromium denies notification permission whatever the context grants, so
# the page sees "granted" and each notification is recorded instead of displayed.
RECORD = """
window.__notices = [];
if (window.Notification) {
  Object.defineProperty(Notification, "permission", { configurable: true, get: () => "granted" });
  Notification.requestPermission = async () => "granted";
}
if (window.ServiceWorkerRegistration) {
  const show = ServiceWorkerRegistration.prototype.showNotification;
  ServiceWorkerRegistration.prototype.showNotification = function (title, options) {
    window.__notices.push({ title, ...options });
    return show.call(this, title, options).catch(() => {});
  };
}
"""


def extend_session(route):
    """Test identity tokens last 5 minutes. Let the page believe the session lasts an
    hour so fake-clock waits can pass; the server still checks the real credential."""
    if route.request.method != "GET":
        route.continue_()
        return
    response = route.fetch()
    try:
        body = response.json() if response.ok else None
    except ValueError:
        body = None
    if isinstance(body, dict) and isinstance(body.get("expires_at"), int):
        body["expires_at"] += 86_400
        route.fulfill(response=response, json=body)
    else:
        route.fulfill(response=response)


def start(page, origin, provider, name, skew=0):
    """Sign in on a fake clock that starts at the real time, so the server agrees on
    'now'. A skew in seconds puts the device clock ahead of the server's."""
    page.add_init_script(RECORD)
    page.route("**/api/v2/session", extend_session)
    page.clock.install(time=datetime.now(UTC) + timedelta(seconds=skew))
    lb.open_workspace(page, origin, provider)
    return lb.create_workspace_in_browser(page, origin, name)


def focus(page, focused):
    page.evaluate("focused => { document.hasFocus = () => focused; }", focused)


def hide(page):
    page.evaluate(
        """() => {
          Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
          Object.defineProperty(document, "visibilityState", {
            configurable: true, get: () => "hidden",
          });
          document.dispatchEvent(new Event("visibilitychange"));
        }"""
    )


def notices(page):
    return page.evaluate("() => window.__notices")


def opt_in(page):
    """Turn on reminders and background notifications; wait for the worker."""
    from playwright.sync_api import expect

    c = open_controls(page)
    focus(page, True)
    with page.expect_response(is_poll):
        c["toggle"].click()
    c["settings"].click()
    notify = page.get_by_role("button", name="Background notifications", exact=True)
    expect(notify).to_be_enabled()
    notify.click()
    expect(notify).to_have_attribute("aria-pressed", "true")
    page.evaluate("() => navigator.serviceWorker.ready")
    return c, notify


def requests_to(page, fragment):
    seen = []
    page.on("request", lambda request: fragment in request.url and seen.append(request.url))
    return seen


def test_worker_is_served_with_no_permissions_and_no_cache(login_browser):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    response = page.request.get(origin + "/api/v2/workspace-sw.js")
    assert response.status == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["content-security-policy"] == "default-src 'none'"
    assert response.headers["cache-control"] == "no-store"
    source = response.text()
    # The worker must never intercept or store FlowPilot's private responses.
    for forbidden in ('"fetch"', "caches", "importScripts", '"push"'):
        assert forbidden not in source


def test_opt_in_notifies_new_reminders_only_while_unfocused(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Background reminders")
    seed_event(page, workspace, "Seen synthetic standup", 10)
    c, notify = opt_in(page)
    popup = c["popup"]
    expect(popup.get_by_text("Seen synthetic standup", exact=True)).to_be_visible()
    worker = page.evaluate(
        "scope => navigator.serviceWorker.getRegistration(scope)"
        ".then(found => found?.active?.scriptURL)",
        SCOPE,
    )
    assert worker == origin + "/api/v2/workspace-sw.js"
    stored = json.dumps(saved(page))
    assert '"notify": true' in stored or '\\"notify\\":true' in stored
    assert "Seen synthetic standup" not in stored

    # A new reminder that appears while the page has focus is shown, not announced.
    seed_event(page, workspace, "Focused synthetic check-in", 11)
    with page.expect_response(is_poll):
        page.clock.fast_forward(31_000)
    expect(popup.get_by_text("Focused synthetic check-in", exact=True)).to_be_visible()
    assert notices(page) == []
    # A reminder already on screen is never announced; a new one is, once.
    seed_event(page, workspace, "New synthetic review", 12)
    focus(page, False)
    with page.expect_response(is_poll):
        page.clock.fast_forward(31_000)
    expect(popup.get_by_text("New synthetic review", exact=True)).to_be_visible()
    shown = notices(page)
    assert len(shown) == 1
    assert shown[0]["title"] == TITLE
    assert shown[0]["body"] == BODY
    assert shown[0]["tag"] == TAG
    assert "synthetic" not in json.dumps(shown).lower()
    with page.expect_response(is_poll):
        page.clock.fast_forward(31_000)
    assert len(notices(page)) == 1

    # Turning it off closes it; the stored choice follows.
    notify.click()
    expect(notify).to_have_attribute("aria-pressed", "false")
    expect(page.get_by_text("Background notifications off.", exact=False)).to_be_visible()
    seed_event(page, workspace, "Later synthetic call", 13)
    with page.expect_response(is_poll):
        page.clock.fast_forward(31_000)
    expect(popup.get_by_text("Later synthetic call", exact=True)).to_be_visible()
    assert len(notices(page)) == 1


def test_hidden_tab_wakes_once_when_an_event_enters_its_lead_time(login_browser):
    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Hidden wake")
    seed_event(page, workspace, "Distant synthetic meeting", 40)
    opt_in(page)
    polls = requests_to(page, "/reminders?")
    events = requests_to(page, "/work-events?")
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    # A hidden tab does not poll while it waits (0042).
    page.clock.fast_forward(20 * 60_000)
    assert polls == []
    assert len(events) == 1
    # The event's 15-minute lead time opens 25 minutes after it was seeded.
    with page.expect_response(is_poll):
        page.clock.fast_forward(6 * 60_000)
    assert len(polls) == 1
    # After its wake the tab waits again instead of polling.
    page.clock.fast_forward(5 * 60_000)
    page.wait_for_timeout(500)
    assert len(polls) == 1


def test_snooze_ending_in_a_hidden_tab_notifies_once(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Snooze wake")
    seed_event(page, workspace, "Synthetic dentist", 10)
    c, _ = opt_in(page)
    popup = c["popup"]
    popup.get_by_role("button", name="Snooze Synthetic dentist").click()
    expect(popup.get_by_text("Synthetic dentist", exact=True)).to_have_count(0)
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    assert notices(page) == []
    with page.expect_response(is_poll):
        page.clock.fast_forward(5 * 60_000 + 2_000)
    expect(page.get_by_text("Synthetic dentist", exact=True)).to_have_count(1)
    shown = notices(page)
    assert [notice["body"] for notice in shown] == [BODY]


def test_dismissed_reminder_never_wakes_or_notifies(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Dismissed wake")
    seed_event(page, workspace, "Synthetic plumber", 10)
    c, _ = opt_in(page)
    c["popup"].get_by_role("button", name="Dismiss Synthetic plumber").click()
    expect(c["popup"]).to_be_hidden()
    polls = requests_to(page, "/reminders?")
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    page.clock.fast_forward(15 * 60_000)
    assert polls == []
    assert notices(page) == []


def test_sign_out_unregisters_the_worker(login_browser):
    page, _, origin, provider, _, _ = login_browser
    start(page, origin, provider, "Sign out worker")
    opt_in(page)
    page.get_by_role("button", name="Sign out", exact=True).click()
    page.wait_for_function(
        "scope => navigator.serviceWorker.getRegistration(scope).then(found => !found)",
        arg=SCOPE,
        polling=200,
    )
    assert not any(PREFIX in key for key in saved(page))


def test_blocked_or_missing_notifications_keep_in_app_reminders(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Blocked notifications")
    seed_event(page, workspace, "Synthetic yoga", 10)
    page.evaluate(
        """() => {
          Object.defineProperty(Notification, "permission", { get: () => "default" });
          Notification.requestPermission = async () => "denied";
        }"""
    )
    c = open_controls(page)
    with page.expect_response(is_poll):
        c["toggle"].click()
    c["settings"].click()
    notify = page.get_by_role("button", name="Background notifications", exact=True)
    notify.click()
    expect(notify).to_have_attribute("aria-pressed", "false")
    expect(
        page.get_by_text("Your browser blocks FlowPilot notifications.", exact=False)
    ).to_be_visible()
    expect(c["popup"].get_by_text("Synthetic yoga", exact=True)).to_be_visible()

    page.add_init_script("delete window.Notification;")
    with page.expect_response(is_poll):
        page.reload()
    lb.open_settings(page)
    page.get_by_text("Reminder settings", exact=True).click()
    notify = page.get_by_role("button", name="Background notifications", exact=True)
    expect(notify).to_be_disabled()
    expect(c["popup"].get_by_text("Synthetic yoga", exact=True)).to_be_visible()


def test_hidden_tab_wakes_past_events_already_under_way(login_browser):
    """The event list starts with events already under way (#107 audit F1)."""
    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Busy wake")
    for index in range(5):
        seed_event(page, workspace, f"Ongoing synthetic block {index}", -10)
    seed_event(page, workspace, "Later synthetic review", 40)
    opt_in(page)
    polls = requests_to(page, "/reminders?")
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    page.clock.fast_forward(20 * 60_000)
    assert polls == []
    with page.expect_response(is_poll):
        page.clock.fast_forward(6 * 60_000)
    assert len(polls) == 1


def test_cut_off_event_list_still_wakes_within_15_minutes(login_browser):
    """When more events exist than one page holds, the tab wakes to look again."""

    def more(route):
        response = route.fetch()
        body = response.json()
        body["has_more"] = True
        route.fulfill(response=response, json=body)

    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Cut off wake")
    seed_event(page, workspace, "Ongoing synthetic shift", -10)
    opt_in(page)
    page.route("**/work-events?*", more)
    polls = requests_to(page, "/reminders?")
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    page.clock.fast_forward(14 * 60_000)
    assert polls == []
    with page.expect_response(is_poll):
        page.clock.fast_forward(2 * 60_000)
    assert len(polls) == 1


def test_withdrawn_permission_asks_again_instead_of_turning_off(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    start(page, origin, provider, "Withdrawn permission")
    _, notify = opt_in(page)
    page.evaluate(
        """() => Object.defineProperty(Notification, "permission", {
          configurable: true, get: () => "denied",
        })"""
    )
    notify.click()
    expect(
        page.get_by_text("Your browser blocks FlowPilot notifications.", exact=False)
    ).to_be_visible()
    expect(notify).to_have_attribute("aria-pressed", "false")
    assert '"notify": true' not in json.dumps(saved(page))
    assert '\\"notify\\":true' not in json.dumps(saved(page))


HIDDEN = """
Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
"""


def wait_for_notice(page, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if notices(page):
            return notices(page)
        page.wait_for_timeout(1_000)
    return notices(page)


def test_device_clock_ahead_of_the_server_still_notifies(login_browser):
    """A wake that reaches the server before it lists the event retries (#107 audit F1)."""
    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Skewed wake", skew=5)
    # The 15-minute lead time opens about 25 real seconds from now.
    seed_event(page, workspace, "Synthetic skewed call", 15 + 25 / 60)
    opt_in(page)
    focus(page, False)
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    # The retry normally lands about 40 s after hiding; allow for a slow machine.
    shown = wait_for_notice(page, 115)
    assert [notice["body"] for notice in shown] == [BODY]


def test_hidden_tab_wakes_at_midnight_for_tasks_due_tomorrow(login_browser):
    """Tasks become due at local midnight; a hidden tab wakes for them (#107 audit F2)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Midnight wake")
    tomorrow = page.evaluate(
        "() => { const d = new Date(); d.setDate(d.getDate() + 1);"
        " return d.toLocaleDateString('en-CA'); }"
    )
    lb.seed_browser_work(page, workspace, ["Synthetic rent"], due_date=tomorrow)
    opt_in(page)
    polls = requests_to(page, "/reminders?")
    hide(page)
    until_midnight = page.evaluate(
        "() => { const d = new Date(); d.setHours(24, 0, 0, 0); return d - Date.now(); }"
    )
    page.clock.fast_forward(until_midnight - 60_000)
    page.wait_for_timeout(500)
    assert polls == []
    with page.expect_response(is_poll):
        page.clock.fast_forward(2 * 60_000)
    assert len(polls) == 1
    expect(page.get_by_text("Synthetic rent", exact=True)).to_have_count(1)
    assert [notice["body"] for notice in notices(page)] == [BODY]


def test_tab_opened_hidden_announces_reminders_already_due(login_browser):
    """A tab restored in the background checks once before it waits (#107 audit F2)."""
    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Opened hidden")
    opt_in(page)
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Synthetic pharmacy pickup"], due_date=day)
    page.add_init_script(HIDDEN)
    with page.expect_response(is_poll):
        page.reload()
    assert [notice["body"] for notice in wait_for_notice(page, 10)] == [BODY]


def test_overlapping_wakes_leave_no_timer_after_notifications_turn_off(login_browser):
    """Two wakes armed at once must not leak a timer (#107 audit F3)."""
    page, _, origin, provider, _, _ = login_browser
    workspace = start(page, origin, provider, "Overlapping wakes")
    seed_event(page, workspace, "Synthetic later meeting", 40)
    opt_in(page)
    with page.expect_response(lambda response: "/work-events?" in response.url):
        hide(page)
    polls = requests_to(page, "/reminders?")
    owner_key = next(iter(saved(page)))
    page.evaluate(
        """key => {
          const fire = () => window.dispatchEvent(new StorageEvent("storage", {
            key, newValue: localStorage.getItem(key), storageArea: localStorage,
          }));
          fire();
          fire();
        }""",
        owner_key,
    )
    page.wait_for_timeout(1_000)
    # Another tab turns background notifications off.
    page.evaluate(
        """key => {
          const off = value => {
            if (value && typeof value === "object") {
              if ("notify" in value) value.notify = false;
              Object.values(value).forEach(off);
            }
          };
          const stored = JSON.parse(localStorage.getItem(key));
          off(stored);
          localStorage.setItem(key, JSON.stringify(stored));
          window.dispatchEvent(new StorageEvent("storage", {
            key, newValue: localStorage.getItem(key), storageArea: localStorage,
          }));
        }""",
        owner_key,
    )
    page.clock.fast_forward(26 * 60_000)
    page.wait_for_timeout(500)
    assert polls == []
