"""Chromium workflows against a real loopback server and disposable SQLite data."""

import os
import socket
import threading
import time

import pytest
import uvicorn
from browser_routing import keep_interception_on
from flowpilot_api.main import app

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def chromium():
    if os.environ.get("FLOWPILOT_BROWSER_TESTS") != "1":
        pytest.skip("Enable FLOWPILOT_BROWSER_TESTS=1 and install Playwright Chromium")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(chromium, tmp_path, monkeypatch):
    monkeypatch.setenv("FLOWPILOT_DB_PATH", str(tmp_path / "browser.sqlite3"))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    context = None
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                pytest.fail("Loopback test server failed to start")
            time.sleep(0.02)
        context = chromium.new_context(
            viewport={"width": 1280, "height": 900}, timezone_id="America/Los_Angeles"
        )
        keep_interception_on(context)
        tab = context.new_page()
        tab.goto(f"http://127.0.0.1:{port}")
        tab.get_by_text("No tasks yet. Add one to get started.", exact=True).wait_for()
        yield tab
    finally:
        if context:
            context.close()
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive(), "Test server did not shut down"


def capture(page, title):
    page.get_by_role("button", name="New task").click()
    page.get_by_label("Task title").fill(title)
    page.get_by_role("button", name="Add task", exact=True).click()
    row = page.locator(".task-row").filter(has=page.locator(".task-title", has_text=title))
    row.wait_for()
    return row


def test_capture_review_and_completion_are_explicit(page):
    from playwright.sync_api import expect

    row = capture(page, "Synthetic browser commitment")
    expect(row.locator(".task-check")).to_be_disabled()
    expect(row.locator(".task-detail")).to_contain_text("detected")
    row.get_by_role("button", name="Confirm:").click()
    expect(row.locator(".task-detail")).to_contain_text("confirmed")
    expect(row.locator(".task-check")).to_be_disabled()
    row.get_by_role("button", name="Start:").click()
    expect(row.locator(".task-detail")).to_contain_text("active")
    row.locator(".task-check").check()
    expect(row.locator(".task-detail")).to_contain_text("completed")
    page.reload()
    expect(
        page.locator(".task-row")
        .filter(has_text="Synthetic browser commitment")
        .locator(".task-check")
    ).to_be_checked()
    records = page.request.get(page.url + "api/v1/commitments").json()["items"]
    history = page.request.get(page.url + f"api/v1/commitments/{records[0]['id']}/events").json()
    assert [event["to_status"] for event in history] == [
        "detected",
        "confirmed",
        "active",
        "completed",
    ]


def test_capture_renders_untrusted_text_literally(page):
    from playwright.sync_api import expect

    title = '<img src=x onerror="window.injected=true">'
    row = capture(page, title)
    expect(row.locator(".task-title")).to_have_text(title)
    expect(row.locator("img")).to_have_count(0)
    assert page.evaluate("window.injected === undefined")


def test_conflict_reloads_state_and_keeps_server_authoritative(page):
    from playwright.sync_api import expect

    row = capture(page, "Concurrent browser task")
    item = page.request.get(page.url + "api/v1/commitments").json()["items"][0]
    response = page.request.post(
        page.url + f"api/v1/commitments/{item['id']}/transitions",
        data={"target_status": "confirmed", "expected_version": 1},
    )
    assert response.status == 200
    # The browser still has version 1; its action must fail and then reload version 2.
    row.get_by_role("button", name="Confirm:").click()
    expect(page.locator("#toast")).to_contain_text("Task changed")
    expect(row.locator(".task-detail")).to_contain_text("confirmed")
    expect(row.get_by_role("button", name="Start:")).to_be_enabled()


def test_dialog_cancel_and_keyboard_focus(page):
    from playwright.sync_api import expect

    page.get_by_role("button", name="New task").click()
    expect(page.get_by_label("Task title")).to_be_focused()
    page.get_by_label("Task title").fill("Do not save")
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.locator("#task-dialog")).not_to_be_visible()
    assert page.request.get(page.url + "api/v1/commitments").json()["count"] == 0


def test_empty_dialog_can_be_cancelled(page):
    from playwright.sync_api import expect

    page.get_by_role("button", name="New task").click()
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.locator("#task-dialog")).not_to_be_visible()


def test_empty_database_has_no_due_tasks(page):
    from playwright.sync_api import expect

    expect(page.locator("#due-count")).to_have_text("0")
    expect(page.locator("#task-list")).to_contain_text("No tasks yet")


def test_failed_focus_is_unknown_then_recoverable(page):
    from playwright.sync_api import expect

    capture(page, "Saved before read outage")
    page.route("**/api/v1/focus?*", lambda route: route.fulfill(status=503))
    page.reload()
    expect(page.locator("#task-list")).to_contain_text("Could not load")
    expect(page.locator("#due-count")).to_have_text("—")
    expect(page.locator(".task-row")).to_have_count(0)
    page.unroute("**/api/v1/focus?*")
    page.get_by_role("button", name="Retry loading").click()
    expect(page.locator(".task-title")).to_have_text("Saved before read outage")


def test_expand_recent_rows_without_synthetic_tasks(page):
    from playwright.sync_api import expect

    for number in range(6):
        assert (
            page.request.post(
                page.url + "api/v1/commitments", data={"title": f"Saved {number}"}
            ).status
            == 201
        )
    page.reload()
    expect(page.locator(".task-row")).to_have_count(4)
    page.get_by_role("button", name="Show recent (6)").click()
    expect(page.locator(".task-row")).to_have_count(6)
    page.get_by_role("button", name="Show fewer").click()
    expect(page.locator(".task-row")).to_have_count(4)


HOLD_FOCUS = """(() => {
    window.holdNextFocus = true;
    const realFetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
        if (!String(args[0]).startsWith('/api/v1/focus?') || !window.holdNextFocus)
            return realFetch(...args);
        window.holdNextFocus = false;
        const response = await realFetch(...args);
        return new Promise(resolve => {
            window.releaseFocus = () => { window.releaseFocus = null; resolve(response); };
        });
    };
})()"""


def test_initial_loading_and_delayed_retry_are_distinct(page):
    from playwright.sync_api import expect

    page.add_init_script(HOLD_FOCUS)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function("() => typeof window.releaseFocus === 'function'")
    expect(page.locator("#task-list")).to_have_attribute("aria-busy", "true")
    expect(page.locator("#task-list")).to_contain_text("Loading local commitments")
    expect(page.locator("#due-count")).to_have_text("—")
    page.evaluate("window.releaseFocus()")
    expect(page.locator("#task-list")).to_contain_text("No tasks yet")

    page.route("**/api/v1/focus?*", lambda route: route.fulfill(status=503))
    page.evaluate("loadTasks()")
    expect(page.get_by_role("button", name="Retry loading")).to_be_visible()
    page.unroute("**/api/v1/focus?*")
    page.evaluate("window.holdNextFocus = true")
    page.get_by_role("button", name="Retry loading").click()
    page.wait_for_function("() => typeof window.releaseFocus === 'function'")
    expect(page.locator("#task-list")).to_contain_text("Loading local commitments")
    expect(page.get_by_role("button", name="Retry loading")).to_have_count(0)
    page.evaluate("window.releaseFocus()")
    expect(page.locator("#task-list")).to_contain_text("No tasks yet")
    expect(page.locator("#task-list")).to_have_attribute("aria-busy", "false")


@pytest.mark.parametrize("old_failure", [False, True])
def test_older_focus_response_cannot_replace_newer_result(page, old_failure):
    from playwright.sync_api import expect

    page.evaluate(HOLD_FOCUS)
    if old_failure:
        page.route("**/api/v1/focus?*", lambda route: route.fulfill(status=503), times=1)
    page.evaluate("void loadTasks()")
    page.wait_for_function("() => typeof window.releaseFocus === 'function'")
    assert (
        page.request.post(
            page.url + "api/v1/commitments", data={"title": "Newest saved result"}
        ).status
        == 201
    )
    page.evaluate("loadTasks()")
    expect(page.locator(".task-title")).to_have_text("Newest saved result")
    page.evaluate("window.releaseFocus()")
    expect(page.locator(".task-title")).to_have_text("Newest saved result")
    expect(page.locator("#task-list")).to_have_attribute("aria-busy", "false")


def test_focus_uses_browser_calendar_day_across_utc_midnight(page):
    from datetime import UTC, datetime

    from playwright.sync_api import expect

    page.clock.install(time=datetime(2027, 2, 18, 0, 30, tzinfo=UTC))
    for day in ("2027-02-17", "2027-02-18"):
        assert (
            page.request.post(
                page.url + "api/v1/commitments", data={"title": day, "due_date": day}
            ).status
            == 201
        )
    with page.expect_request("**/api/v1/focus?day=2027-02-17"):
        page.reload()
    expect(page.locator("#due-count")).to_have_text("1")


def test_server_validation_is_readable_and_form_stays_open(page):
    from playwright.sync_api import expect

    page.get_by_role("button", name="New task").click()
    page.get_by_label("Task title").fill("   ")
    page.get_by_role("button", name="Add task", exact=True).click()
    expect(page.locator("#task-dialog")).to_be_visible()
    expect(page.locator("#toast")).to_contain_text("Text fields cannot contain only whitespace")
    expect(page.locator("#save-task")).to_be_enabled()
