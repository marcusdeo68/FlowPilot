"""Delete a canceled private task or event from the Work view (0092)."""

import json
from datetime import UTC, datetime, timedelta

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api.write_limits import WRITE_LIMIT_DETAIL
from sqlalchemy import text
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

TASK_PROMPT = (
    "Delete this task permanently? This cannot be undone. Its checklist and history are "
    "deleted. Sources stay in your Private inbox."
)
EVENT_PROMPT = "Delete this event permanently? This cannot be undone."


def make(page, workspace, item, cancel=True, visibility="private"):
    base = f"/api/v2/workspaces/{workspace}/work"
    created = api(page, base, {"item": item, "visibility": visibility})
    if not cancel:
        return created
    return api(
        page,
        f"{base}/{created['id']}/transitions",
        {"target": "canceled", "expected_version": created["version"]},
    )


def task(title):
    return {"kind": "task", "title": title}


def event(title):
    starts = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)
    return {
        "kind": "event",
        "title": title,
        "time_zone": "UTC",
        "starts_at": starts.isoformat(),
        "ends_at": (starts + timedelta(hours=1)).isoformat(),
    }


def setup_work(page, origin, provider, items, name="Work deletion", any_status=True):
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    made = [make(page, workspace, *args) for args in items]
    page.reload()
    lb.wait_for_workspace_list(page)
    lb.open_navigation(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    if any_status:
        # Canceled work is listed under Any status, not the Unfinished default (0105a).
        show_any_status(page)
    return workspace, made


def show_any_status(page):
    lb.open_work_tools(page)
    with page.expect_response(lambda response: "/work-page" in response.url):
        page.get_by_label("Task status", exact=True).select_option("")


def row(page, title):
    return page.locator("#work-items > li").filter(has_text=title)


def test_delete_canceled_task_with_confirmation_and_focus(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    hostile = '<img src=x onerror="window.injected=1">Mistake'
    workspace, (gone, _, _, _) = setup_work(
        page,
        origin,
        provider,
        [
            ({"kind": "task", "title": hostile},),
            (task("Kept canceled"),),
            (task("Still open"), False),
            (task("Team canceled"), True, "workspace"),
        ],
    )
    removes = page.locator("#work-items").get_by_text("Delete permanently…", exact=True)
    expect(row(page, "Kept canceled")).to_be_visible()
    # Only canceled private items offer deletion; open and shared ones do not.
    expect(removes).to_have_count(2)
    for title in ("Still open", "Team canceled"):
        expect(row(page, title).get_by_text("Delete permanently…", exact=True)).to_have_count(0)
    expect(page.locator("#work-items img")).to_have_count(0)

    target = row(page, hostile)
    lb.open_more_actions(row(page, "Kept canceled"))
    lb.open_more_actions(target)
    opener = target.get_by_role("button", name="Delete permanently…", exact=True)
    opener.focus()
    page.keyboard.press("Enter")
    group = target.get_by_role("group", name=TASK_PROMPT)
    expect(group).to_be_visible()
    keep = group.get_by_role("button", name="Keep task", exact=True)
    confirm = group.get_by_role("button", name="Delete task", exact=True)
    expect(keep).to_be_focused()
    expect(confirm).to_have_accessible_description(TASK_PROMPT)
    assert hostile not in group.inner_text()
    expect(target.get_by_role("button", name="Reopen task", exact=True)).to_be_disabled()
    # The rest of the list waits while the confirmation is open.
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_disabled()
    expect(
        row(page, "Kept canceled").get_by_role(
            "button", include_hidden=True, name="Delete permanently…"
        )
    ).to_be_disabled()

    keep.click()
    expect(group).to_have_count(0)
    expect(opener).to_be_focused()
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_enabled()
    page.keyboard.press("Enter")
    expect(keep).to_be_focused()
    page.keyboard.press("Escape")
    expect(group).to_have_count(0)
    expect(opener).to_be_focused()

    # Closing the row must release the confirmation lock and discard the prompt.
    page.keyboard.press("Enter")
    expect(keep).to_be_focused()
    target.locator("details.work-entry > summary").click()
    expect(target.locator("details.work-entry")).to_have_js_property("open", False)
    expect(target.get_by_text("Keep task", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_enabled()
    lb.open_more_actions(target)
    opener.focus()
    page.keyboard.press("Enter")
    expect(keep).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(confirm).to_be_focused()
    url = origin + f"/api/v2/workspaces/{workspace}/work/{gone['id']}/delete"
    with page.expect_response(url) as deleted:
        page.keyboard.press("Enter")
    assert deleted.value.status == 204
    assert deleted.value.request.post_data_json == {"expected_version": gone["version"]}
    expect(page.get_by_text("Task deleted.", exact=True)).to_be_visible()
    expect(page.get_by_label("Work view", exact=True)).to_be_focused()
    expect(row(page, "Kept canceled")).to_be_visible()
    expect(page.locator("#work-items > li")).to_have_count(3)
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_enabled()
    assert page.evaluate("window.injected") is None
    assert errors == []


def test_delete_canceled_event(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (gone,) = setup_work(page, origin, provider, [(event("Wrong day"),)])
    target = row(page, "Wrong day")
    lb.open_more_actions(target)
    target.get_by_role("button", name="Delete permanently…", exact=True).click()
    group = target.get_by_role("group", name=EVENT_PROMPT)
    expect(group.get_by_role("button", name="Keep event", exact=True)).to_be_focused()
    url = origin + f"/api/v2/workspaces/{workspace}/work/{gone['id']}/delete"
    with page.expect_response(url) as deleted:
        group.get_by_role("button", name="Delete event", exact=True).click()
    assert deleted.value.status == 204
    expect(page.get_by_text("Event deleted.", exact=True)).to_be_visible()
    expect(row(page, "Wrong day")).to_have_count(0)


def test_stale_delete_asks_for_refresh(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (item,) = setup_work(page, origin, provider, [(task("Changed elsewhere"),)])
    base = f"/api/v2/workspaces/{workspace}/work/{item['id']}"
    reopened = api(
        page, base + "/transitions", {"target": "open", "expected_version": item["version"]}
    )
    canceled = api(
        page, base + "/transitions", {"target": "canceled", "expected_version": reopened["version"]}
    )
    lb.open_more_actions(row(page, "Changed elsewhere"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    with page.expect_response(origin + base + "/delete") as stale:
        page.get_by_role("button", name="Delete task", exact=True).click()
    assert stale.value.status == 409
    expect(
        page.get_by_text(
            "This task changed. Refresh the work list to see its current state.", exact=True
        )
    ).to_be_visible()
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_focused()
    expect(page.get_by_role("button", name="Delete task", exact=True)).to_have_count(0)
    retry.click()
    lb.open_more_actions(row(page, "Changed elsewhere"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    with page.expect_response(origin + base + "/delete") as retried:
        page.get_by_role("button", name="Delete task", exact=True).click()
    assert retried.value.status == 204
    assert retried.value.request.post_data_json == {"expected_version": canceled["version"]}
    expect(row(page, "Changed elsewhere")).to_have_count(0)


def test_lost_delete_response_locks_navigation_then_refreshes(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (item,) = setup_work(page, origin, provider, [(task("Lost response"),)])
    url = origin + f"/api/v2/workspaces/{workspace}/work/{item['id']}/delete"
    held = []
    page.route(url, lambda route: held.append(route))
    lb.open_more_actions(row(page, "Lost response"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    page.get_by_role("button", name="Delete task", exact=True).click()
    expect(page.get_by_text("Deleting task…", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Notes", exact=True)).to_be_disabled()
    expect(page.get_by_label("Work view", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Delete task", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Keep task", exact=True)).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="Keep task", exact=True)).to_be_visible()
    route = held.pop()
    assert route.fetch().status == 204
    route.fulfill(status=503)
    page.unroute(url)
    expect(
        page.get_by_text(
            "Could not confirm the deletion. Refresh the work list before trying again.",
            exact=True,
        )
    ).to_be_visible()
    expect(page.get_by_role("button", name="Notes", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Retry work list", exact=True).click()
    expect(row(page, "Lost response")).to_have_count(0)


def reject_at_write_limit(route):
    route.fulfill(
        status=429,
        headers={"Retry-After": "30", "Content-Type": "application/json"},
        body=json.dumps({"detail": WRITE_LIMIT_DETAIL}),
    )


def test_limited_delete_can_be_retried(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (item,) = setup_work(page, origin, provider, [(task("Limited delete"),)])
    url = origin + f"/api/v2/workspaces/{workspace}/work/{item['id']}/delete"
    page.route(url, reject_at_write_limit, times=1)
    lb.open_more_actions(row(page, "Limited delete"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    confirm = page.get_by_role("button", name="Delete task", exact=True)
    confirm.click()
    expect(
        page.get_by_text("Not deleted yet. Wait a moment, then try again.", exact=True)
    ).to_be_visible()
    expect(page.locator("#write-limit-status")).to_contain_text("faster than FlowPilot allows")
    expect(confirm).to_be_enabled()
    expect(confirm).to_be_focused()
    with page.expect_response(url) as retried:
        confirm.click()
    assert retried.value.status == 204
    expect(row(page, "Limited delete")).to_have_count(0)


def test_collapsed_pending_delete_releases_lock_after_rate_limit(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (item,) = setup_work(page, origin, provider, [(task("Delayed refusal"),)])
    url = origin + f"/api/v2/workspaces/{workspace}/work/{item['id']}/delete"
    held = []
    page.route(url, lambda route: held.append(route), times=1)
    target = row(page, "Delayed refusal")
    lb.open_more_actions(target)
    opener = target.get_by_role("button", name="Delete permanently…", exact=True)
    opener.click()
    confirm = target.get_by_role("button", name="Delete task", exact=True)
    with page.expect_request(url):
        confirm.click()
    summary = target.locator("details.work-entry > summary")
    summary.click()
    expect(target.locator("details.work-entry")).to_have_js_property("open", False)
    new_task = page.get_by_role("button", name="New task", exact=True)
    expect(new_task).to_be_disabled()
    reject_at_write_limit(held.pop())
    expect(
        page.get_by_text("Not deleted yet. Wait a moment, then try again.", exact=True)
    ).to_be_visible()
    expect(summary).to_be_focused()
    expect(new_task).to_be_enabled()
    expect(target.locator(".delete-confirm")).to_have_count(0)
    expect(target).to_be_visible()

    lb.open_more_actions(target)
    opener.click()
    expect(target.get_by_role("button", name="Keep task", exact=True)).to_be_focused()
    with page.expect_response(url) as retried:
        confirm.click()
    assert retried.value.status == 204
    expect(target).to_have_count(0)


def test_read_only_member_sees_no_delete(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _ = setup_work(page, origin, provider, [(task("Read only canceled"),)])
    with pg[0].begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=CAST(:ws AS uuid)"),
            {"ws": workspace},
        )
    page.reload()
    lb.wait_for_workspace_list(page)
    lb.open_navigation(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    show_any_status(page)
    expect(row(page, "Read only canceled")).to_be_visible()
    expect(
        page.locator("#work-items").get_by_text("Delete permanently…", exact=True)
    ).to_have_count(0)


def test_inbox_shows_accepted_suggestion_whose_task_was_deleted(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Deleted suggestion task")
    base = f"/api/v2/workspaces/{workspace}"
    note = api(page, base + "/notes", {"body": "Book the venue"})
    proposal = api(
        page,
        f"{base}/notes/{note['id']}/task-proposal",
        {"expected_version": note["version"]},
        method="PUT",
    )
    accepted = api(
        page,
        f"{base}/proposals/{proposal['id']}/review",
        {"decision": "accept", "expected_version": proposal["version"]},
    )
    work = f"{base}/work/{accepted['work_id']}"
    created = json.loads(lb.fetch(page, work)["text"])
    canceled = api(
        page, work + "/transitions", {"target": "canceled", "expected_version": created["version"]}
    )
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    deleted = lb.fetch(
        page,
        work + "/delete",
        method="POST",
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body=json.dumps({"expected_version": canceled["version"]}),
    )
    assert deleted["status"] == 204
    page.reload()
    lb.wait_for_workspace_list(page)
    lb.open_navigation(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    page.get_by_role("button", name="Notes", exact=True).click()
    page.get_by_role("button", name="Review as task", exact=True).click()
    expect(page.locator("#proposal-state")).to_have_text("Accepted. Its task was deleted.")
    expect(page.get_by_role("button", name="Open saved task", exact=True)).to_be_hidden()


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_delete_confirmation_fits_phones_and_passes_axe(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup_work(page, origin, provider, [(task("Phone mistake " + "word " * 30),)])
    lb.open_more_actions(row(page, "Phone mistake"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    expect(page.get_by_role("button", name="Keep task", exact=True)).to_be_focused()
    mobile.check(page, "work delete confirmation", 360)


DENIED = {
    403: "You no longer have permission to delete this item.",
    404: "This item is no longer available. Refresh the work list.",
}


@pytest.mark.parametrize("status", [403, 404])
def test_denied_delete_explains_and_focuses_retry(login_browser, status):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (item,) = setup_work(page, origin, provider, [(task("Denied delete"),)])
    path = f"/api/v2/workspaces/{workspace}/work/{item['id']}/delete"
    lb.open_more_actions(row(page, "Denied delete"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    if status == 403:
        page.route(origin + path, lambda route: route.fulfill(status=403), times=1)
    else:
        # Delete it behind the page's back, so the real server answers 404.
        csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
        gone = lb.fetch(
            page,
            path,
            method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            body=json.dumps({"expected_version": item["version"]}),
        )
        assert gone["status"] == 204
    page.keyboard.press("Shift+Tab")
    expect(page.get_by_role("button", name="Delete task", exact=True)).to_be_focused()
    with page.expect_response(origin + path) as denied:
        page.keyboard.press("Enter")
    assert denied.value.status == status
    expect(page.get_by_text(DENIED[status], exact=True)).to_be_visible()
    expect(row(page, "Denied delete")).to_have_count(0)
    expect(page.get_by_role("button", name="Keep task", exact=True)).to_have_count(0)
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_focused()
    expect(page.get_by_role("button", name="Notes", exact=True)).to_be_enabled()
    retry.click()
    if status == 403:
        # The write hint is cleared, so the row returns without write controls.
        expect(row(page, "Denied delete")).to_be_visible()
        expect(
            page.locator("#work-items").get_by_text("Delete permanently…", exact=True)
        ).to_have_count(0)
    else:
        expect(page.get_by_text("No work items yet.", exact=True)).to_be_visible()


def test_denied_delete_leaves_focus_moved_elsewhere(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (item,) = setup_work(page, origin, provider, [(task("Moved away"),)])
    url = origin + f"/api/v2/workspaces/{workspace}/work/{item['id']}/delete"
    held = []
    page.route(url, lambda route: held.append(route))
    lb.open_more_actions(row(page, "Moved away"))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    page.get_by_role("button", name="Delete task", exact=True).click()
    expect(page.get_by_text("Deleting task…", exact=True)).to_be_visible()
    page.get_by_role("button", name="New workspace", exact=True).click()
    name = page.get_by_label("Workspace name", exact=True)
    name.focus()
    expect(name).to_be_focused()
    held.pop().fulfill(status=403)
    page.unroute(url)
    expect(page.get_by_text(DENIED[403], exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Retry work list", exact=True)).to_be_visible()
    expect(name).to_be_focused()
