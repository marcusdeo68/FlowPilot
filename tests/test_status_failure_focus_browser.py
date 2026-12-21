"""Focus after a status change that conflicts or is not confirmed (0096, FP-072)."""

import pytest
import test_login_browser as lb
from test_task_checklist_browser import api
from test_task_reopen_browser import click_status, move, row, seeded, task
from test_work_deletion_browser import event, setup_work

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

TASK_CONFLICT = "This task changed. Refresh the work list to see its current status."
TASK_UNCONFIRMED = "Could not confirm the update. Refresh the work list before trying again."
EVENT_CONFLICT = "This event changed. Refresh the work list before trying again."
EVENT_UNCONFIRMED = "Could not confirm the save. Refresh the work list before trying again."
TRANSITIONS = "**/work/*/transitions"


def fail(page, outcome):
    """Answer the next status change with a 503, or apply it and lose the response."""
    if outcome == 503:
        page.route(TRANSITIONS, lambda route: route.fulfill(status=503), times=1)
    elif outcome == "lost":

        def lose(route):
            route.fetch()
            route.abort()

        page.route(TRANSITIONS, lose, times=1)


def retry(page):
    return page.get_by_role("button", name="Retry work list", exact=True)


@pytest.mark.parametrize("outcome", [409, 503, "lost"], ids=["409", "503", "lost"])
@pytest.mark.parametrize("action", ["Start task", "Undo completion"])
def test_failed_status_change_focuses_retry(login_browser, action, outcome):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (created,) = seeded(
        page, origin, provider, "Failed status", task("Fold laundry"), any_status=True
    )
    laundry = row(page, "Fold laundry")
    lb.open_more_actions(laundry)
    start = laundry.get_by_role("button", name="Start task", exact=True)
    if action == "Undo completion":
        click_status(page, laundry, "Start task")
        done = click_status(page, laundry, "Complete task").json()
        control = page.get_by_role("button", name="Undo completion", exact=True)
        expect(control).to_be_focused()
        if outcome == 409:
            # Someone else reopens it first, so the undo's version is stale.
            move(page, workspace, done, "open")
    else:
        control = start
        control.focus()
        if outcome == 409:
            move(page, workspace, created, "active")
    fail(page, outcome)
    page.keyboard.press("Enter")
    expect(page.get_by_text(TASK_CONFLICT if outcome == 409 else TASK_UNCONFIRMED)).to_be_visible()
    expect(retry(page)).to_be_visible()
    expect(retry(page)).to_be_focused()
    if action == "Start task":
        expect(start).to_be_disabled()
    else:
        expect(control).to_be_hidden()
    # Retry shows the server's state: a 503 changed nothing; a conflict or a lost
    # response leaves the change someone (or this request) made.
    page.keyboard.press("Enter")
    after = {"Start task": ("open", "active"), "Undo completion": ("completed", "open")}[action]
    expect(laundry).to_contain_text(after[0] if outcome == 503 else after[1])
    expect(page.get_by_role("heading", name="Work items", exact=True)).to_be_focused()
    page.unroute(TRANSITIONS)


def test_failed_status_change_in_today_focuses_retry(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Failed today")
    today = page.evaluate("() => localDate()")
    api(page, f"/api/v2/workspaces/{workspace}/work", task("Water synthetic fern", today))
    page.reload()
    page.get_by_role("button", name="Today", exact=True).click()
    fern = row(page, "Water synthetic fern")
    click_status(page, fern, "Start task")
    complete = fern.get_by_role("button", name="Complete task", exact=True)
    complete.focus()
    fail(page, 503)
    page.keyboard.press("Enter")
    expect(page.get_by_text(TASK_UNCONFIRMED, exact=True)).to_be_visible()
    expect(complete).to_be_disabled()
    expect(retry(page)).to_be_focused()


@pytest.mark.parametrize(
    ("view", "outcome"),
    [("schedule", 409), ("events", "lost")],
    ids=["schedule-409", "events-lost"],
)
def test_failed_cancel_event_focuses_retry(login_browser, view, outcome):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (created,) = setup_work(
        page, origin, provider, [(event("Synthetic recital"), False)], name="Failed cancel"
    )
    page.get_by_label("Work view", exact=True).select_option(view)
    recital = row(page, "Synthetic recital")
    lb.open_more_actions(recital)
    cancel = recital.get_by_role("button", name="Cancel event", exact=True)
    expect(cancel).to_be_enabled()
    if outcome == 409:
        # The event changes behind the page's back, so its version is stale.
        api(
            page,
            f"/api/v2/workspaces/{workspace}/work/{created['id']}/event-details",
            {
                "expected_version": created["version"],
                "details": {"title": "Synthetic recital moved", "description": None},
            },
            method="PATCH",
        )
    fail(page, outcome)
    cancel.focus()
    page.once("dialog", lambda dialog: dialog.accept())
    page.keyboard.press("Enter")
    expect(
        page.get_by_text(EVENT_CONFLICT if outcome == 409 else EVENT_UNCONFIRMED, exact=True)
    ).to_be_visible()
    expect(cancel).to_be_disabled()
    expect(retry(page)).to_be_focused()
    page.keyboard.press("Enter")
    if outcome == 409:
        expect(row(page, "Synthetic recital moved")).to_be_visible()
        lb.open_more_actions(row(page, "Synthetic recital moved"))
        expect(
            row(page, "Synthetic recital moved").get_by_role("button", name="Cancel event")
        ).to_be_enabled()
    else:
        expect(recital).to_contain_text("canceled")
    page.unroute(TRANSITIONS)


def test_failed_status_change_leaves_focus_moved_elsewhere(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    seeded(page, origin, provider, "Moved focus", task("Iron synthetic shirts"))
    held = []
    page.route(TRANSITIONS, lambda route: held.append(route))
    lb.open_more_actions(row(page, "Iron synthetic shirts"))
    row(page, "Iron synthetic shirts").get_by_role("button", name="Start task", exact=True).click()
    expect(page.get_by_text("Updating task…", exact=True)).to_be_visible()
    page.get_by_role("button", name="New workspace", exact=True).click()
    name = page.get_by_label("Workspace name", exact=True)
    name.focus()
    expect(name).to_be_focused()
    held.pop().fulfill(status=503)
    page.unroute(TRANSITIONS)
    expect(page.get_by_text(TASK_UNCONFIRMED, exact=True)).to_be_visible()
    expect(retry(page)).to_be_visible()
    expect(name).to_be_focused()


def test_retry_load_failure_focuses_retry_again(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _ = seeded(page, origin, provider, "Retry twice", task("File synthetic notes"))
    lb.open_more_actions(row(page, "File synthetic notes"))
    # After a retry the fresh row starts closed. Check its control without moving focus.
    start = row(page, "File synthetic notes").get_by_role(
        "button", name="Start task", exact=True, include_hidden=True
    )
    expect(start).to_be_enabled()
    fail(page, 503)
    start.press("Enter")
    expect(retry(page)).to_be_focused()
    listing = (
        origin + f"/api/v2/workspaces/{workspace}/work-page?limit=20&task_status=unfinished_work"
    )
    page.route(listing, lambda route: route.fulfill(status=503), times=1)
    page.keyboard.press("Enter")
    expect(page.get_by_text("Could not load work items.", exact=True)).to_be_visible()
    expect(retry(page)).to_be_focused()
    page.keyboard.press("Enter")
    expect(row(page, "File synthetic notes")).to_be_visible()
    expect(start).to_be_hidden()
    expect(start).to_be_enabled()
    expect(page.get_by_role("heading", name="Work items", exact=True)).to_be_focused()


def test_retry_load_preserves_focus_moved_elsewhere(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _ = seeded(page, origin, provider, "Retry focus elsewhere", task("Fold paper"))
    lb.open_more_actions(row(page, "Fold paper"))
    # After a retry the fresh row starts closed. Check its control without moving focus.
    start = row(page, "Fold paper").get_by_role(
        "button", name="Start task", exact=True, include_hidden=True
    )
    expect(start).to_be_enabled()
    fail(page, 503)
    start.press("Enter")
    expect(retry(page)).to_be_focused()
    held = []
    listing = (
        origin + f"/api/v2/workspaces/{workspace}/work-page?limit=20&task_status=unfinished_work"
    )
    page.route(listing, lambda route: held.append(route))
    with page.expect_request(listing):
        page.keyboard.press("Enter")
    expect(page.get_by_text("Loading work items…", exact=True)).to_be_visible()
    page.get_by_role("button", name="New workspace", exact=True).click()
    name = page.get_by_label("Workspace name", exact=True)
    name.focus()
    held.pop().continue_()
    page.unroute(listing)
    expect(row(page, "Fold paper")).to_be_visible()
    expect(start).to_be_hidden()
    expect(start).to_be_enabled()
    expect(name).to_be_focused()


@pytest.mark.parametrize("collapsed", [False, True])
def test_today_retry_focuses_refresh_when_blocked_shortcut_is_denied_first(
    login_browser, collapsed
):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Denied Today retry")
    today = page.evaluate("() => localDate()")
    api(page, f"/api/v2/workspaces/{workspace}/work", task("Water synthetic basil", today))
    page.reload()
    page.get_by_role("button", name="Today", exact=True).click()
    if collapsed:
        page.locator("#toggle-rail").click()
    lb.open_more_actions(row(page, "Water synthetic basil"))
    start = row(page, "Water synthetic basil").get_by_role("button", name="Start task", exact=True)
    expect(start).to_be_enabled()
    fail(page, 503)
    start.press("Enter")
    expect(retry(page)).to_be_focused()

    held = []
    path = origin + f"/api/v2/workspaces/{workspace}"
    listing = path + "/work-due?limit=21"
    page.route(listing, lambda route: held.append(route))
    page.route(
        path + "/work-page?limit=1&task_status=blocked",
        lambda route: route.fulfill(status=403),
        times=1,
    )
    with page.expect_request(listing):
        page.keyboard.press("Enter")
    expect(page.get_by_text("Today is unavailable.", exact=False)).to_be_visible()
    held.pop().fulfill(status=403)
    page.unroute(listing)
    if collapsed:
        expect(page.get_by_role("button", name="Expand sidebar")).to_be_focused()
    else:
        expect(page.get_by_role("button", name="Refresh workspaces", exact=True)).to_be_focused()


@pytest.mark.parametrize("view", ["schedule", "events"])
def test_successful_event_cancel_focuses_heading(login_browser, view):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup_work(page, origin, provider, [(event("Synthetic recital"), False)], name="Cancel event")
    page.get_by_label("Work view", exact=True).select_option(view)
    recital = row(page, "Synthetic recital")
    lb.open_more_actions(recital)
    cancel = recital.get_by_role("button", name="Cancel event", exact=True)
    expect(cancel).to_be_enabled()
    page.once("dialog", lambda dialog: dialog.accept())
    cancel.press("Enter")
    expect(page.get_by_text("Event canceled.", exact=True)).to_be_visible()
    if view == "schedule":
        expect(recital).to_have_count(0)
    else:
        expect(recital).to_contain_text("canceled")
    expect(page.get_by_role("heading", name="Work items", exact=True)).to_be_focused()
