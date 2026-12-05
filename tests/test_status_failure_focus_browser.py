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
    workspace, (created,) = seeded(page, origin, provider, "Failed status", task("Fold laundry"))
    laundry = row(page, "Fold laundry")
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
    row(page, "Iron synthetic shirts").get_by_role("button", name="Start task", exact=True).click()
    expect(page.get_by_text("Updating task…", exact=True)).to_be_visible()
    name = page.get_by_label("Workspace name", exact=True)
    name.focus()
    expect(name).to_be_focused()
    held.pop().fulfill(status=503)
    page.unroute(TRANSITIONS)
    expect(page.get_by_text(TASK_UNCONFIRMED, exact=True)).to_be_visible()
    expect(retry(page)).to_be_visible()
    expect(name).to_be_focused()
