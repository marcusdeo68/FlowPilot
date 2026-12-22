"""Today shows View blocked tasks only when a visible task is blocked (0087)."""

from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
import test_login_browser as lb
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

SHORTCUT = "View blocked tasks"
UNAVAILABLE = "Today is unavailable. Refresh your workspaces to try again."


def is_check(request):
    url = urlsplit(request.url)
    return url.path.endswith("/work-page") and parse_qs(url.query) == {
        "limit": ["1"],
        "task_status": ["blocked"],
    }


def check_url(origin, workspace):
    return origin + f"/api/v2/workspaces/{workspace}/work-page?limit=1&task_status=blocked"


def shortcut(page):
    return page.locator("#open-blocked-tasks")


def row(page, text):
    return page.locator("#work-items > li").filter(has_text=text)


def create(page, workspace, title, due=None):
    body = {"item": {"kind": "task", "title": title, "due_date": due}}
    return api(page, f"/api/v2/workspaces/{workspace}/work", body)


def move(page, workspace, work, *targets):
    for target in targets:
        work = api(
            page,
            f"/api/v2/workspaces/{workspace}/work/{work['id']}/transitions",
            {"expected_version": work["version"], "target": target},
        )
    return work


def open_today(page):
    with page.expect_response(lambda r: is_check(r.request)) as checked:
        page.get_by_role("button", name="Today", exact=True).click()
    assert checked.value.status == 200
    return checked.value.json()


def settle(page, held_url):
    """Let a released response's handlers run before asserting nothing changed."""
    page.wait_for_function(
        "url => performance.getEntriesByType('resource').some(e => e.name === url)", arg=held_url
    )
    page.wait_for_timeout(300)


def test_shortcut_follows_visible_blocked_tasks(login_browser, pg):
    from flowpilot_api.access import Role
    from flowpilot_api.membership_service import MembershipService
    from flowpilot_api.work import Task
    from flowpilot_api.work_service import Principal, WorkService
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    memberships, work = MembershipService(pg[0]), WorkService(pg[0])
    teammate = Principal(provider, "blocked-teammate")
    teammate_id = memberships.register_profile(teammate).id
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Blocked shortcut")
    memberships.add_member(
        Principal(provider, "new-browser-user"), UUID(workspace), teammate_id, role=Role.MEMBER
    )
    today = page.evaluate("() => localDate()")
    create(page, workspace, "Water plants", today)
    # The teammate's private blocked task never shows the shortcut to anyone else.
    hidden = work.create_work(teammate, UUID(workspace), Task(title="Teammate blocker"))
    for target in ("active", "blocked"):
        hidden = work.change_status(
            teammate, UUID(workspace), hidden.id, target=target, expected_version=hidden.version
        )

    page.reload()
    assert open_today(page)["items"] == []
    expect(shortcut(page)).to_be_hidden()

    plants = row(page, "Water plants")
    lb.open_more_actions(plants)
    plants.get_by_role("button", name="Start task", exact=True).click()
    expect(plants.get_by_role("button", name="Block task", exact=True)).to_be_visible()
    with page.expect_response(lambda r: is_check(r.request)) as blocked:
        plants.get_by_role("button", name="Block task", exact=True).click()
    assert len(blocked.value.json()["items"]) == 1
    expect(page.get_by_role("button", name=SHORTCUT, exact=True)).to_be_enabled()

    with page.expect_response(lambda r: is_check(r.request)) as resumed:
        plants.get_by_role("button", name="Resume task", exact=True).click()
    assert resumed.value.json()["items"] == []
    expect(shortcut(page)).to_be_hidden()

    # Once the teammate shares it, their blocked task is visible and so is the shortcut.
    work.share_work(teammate, UUID(workspace), hidden.id, expected_version=hidden.version)
    page.get_by_role("button", name="Work items", exact=True).click()
    assert len(open_today(page)["items"]) == 1
    page.get_by_role("button", name=SHORTCUT, exact=True).click()
    expect(page.get_by_role("button", name="Work items", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(row(page, "Teammate blocker")).to_be_visible()


def test_shortcut_waits_for_its_check_and_ignores_the_previous_workspace(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    first = lb.create_workspace_in_browser(page, origin, "A blocked workspace")
    move(page, first, create(page, first, "Undated blocker"), "active", "blocked")
    second = lb.create_workspace_in_browser(page, origin, "B clear workspace")
    page.get_by_label("Workspace", exact=True).select_option(first)
    expect(row(page, "Undated blocker")).to_be_visible()

    held = []
    page.route(check_url(origin, first), lambda route: held.append(route), times=1)
    page.get_by_role("button", name="Today", exact=True).click()
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1
    # No flash while the check is pending.
    expect(shortcut(page)).to_be_hidden()

    with page.expect_response(lambda r: is_check(r.request) and second in r.url) as cleared:
        page.get_by_label("Workspace", exact=True).select_option(second)
    assert cleared.value.json()["items"] == []
    held[0].continue_()
    settle(page, check_url(origin, first))
    expect(shortcut(page)).to_be_hidden()

    with page.expect_response(lambda r: is_check(r.request) and first in r.url):
        page.get_by_label("Workspace", exact=True).select_option(first)
    expect(page.get_by_role("button", name=SHORTCUT, exact=True)).to_be_visible()


def test_shortcut_check_failures(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Failing checks")
    move(page, workspace, create(page, workspace, "Stuck task"), "active", "blocked")
    page.reload()
    expect(row(page, "Stuck task")).to_be_visible()
    url = check_url(origin, workspace)

    # A failed check fails open, as before 0087; the list reports its own errors.
    page.route(url, lambda route: route.fulfill(status=503, json={"detail": "x"}), times=1)
    page.get_by_role("button", name="Today", exact=True).click()
    button = page.get_by_role("button", name=SHORTCUT, exact=True)
    expect(button).to_be_enabled()
    button.click()
    expect(row(page, "Stuck task")).to_be_visible()

    # A denied check clears Today, like its other lists.
    page.route(url, lambda route: route.fulfill(status=403, json={"detail": "x"}), times=1)
    page.get_by_role("button", name="Today", exact=True).click()
    expect(page.locator("#work-status")).to_have_text(UNAVAILABLE)
    expect(shortcut(page)).to_be_hidden()

    # A check that answers after Today was denied cannot bring the shortcut back.
    page.get_by_role("button", name="Work items", exact=True).click()
    expect(row(page, "Stuck task")).to_be_visible()
    held = []
    page.route(url, lambda route: held.append(route), times=1)
    # A persistent handler: an expiring (times=1) route here would make Playwright
    # release the held check on its own.
    denied = []

    def deny_once(route):
        if denied:
            route.continue_()
        else:
            denied.append(route)
            route.fulfill(status=403, json={"detail": "x"})

    page.route(origin + f"/api/v2/workspaces/{workspace}/work-due?limit=21", deny_once)
    page.get_by_role("button", name="Today", exact=True).click()
    expect(page.locator("#work-status")).to_have_text(UNAVAILABLE)
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1
    held[0].continue_()
    settle(page, url)
    expect(shortcut(page)).to_be_hidden()


def test_shortcut_moves_focus_to_today_when_it_disappears(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Focus workspace")
    today = page.evaluate("() => localDate()")
    blocker = move(page, workspace, create(page, workspace, "Old blocker"), "active", "blocked")
    create(page, workspace, "Due today", today)
    page.reload()
    expect(row(page, "Due today")).to_be_visible()
    assert len(open_today(page)["items"]) == 1
    button = page.get_by_role("button", name=SHORTCUT, exact=True)
    expect(button).to_be_visible()

    # Elsewhere, the last blocked task is resumed; the next Today reload notices.
    move(page, workspace, blocker, "active")
    held = []
    page.route(check_url(origin, workspace), lambda route: held.append(route), times=1)
    lb.open_more_actions(row(page, "Due today"))
    row(page, "Due today").get_by_role("button", name="Start task", exact=True).click()
    expect(page.get_by_text("Task status updated.", exact=False)).to_be_visible()
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1
    expect(button).to_be_enabled()
    button.focus()
    held[0].continue_()
    expect(shortcut(page)).to_be_hidden()
    expect(page.get_by_role("button", name="Today", exact=True)).to_be_focused()


def test_shortcut_check_401_signs_out_only_when_current(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    first = lb.create_workspace_in_browser(page, origin, "Expired first")
    move(page, first, create(page, first, "First blocker"), "active", "blocked")
    second = lb.create_workspace_in_browser(page, origin, "Expired second")
    move(page, second, create(page, second, "Second blocker"), "active", "blocked")
    page.get_by_label("Workspace", exact=True).select_option(first)
    expect(row(page, "First blocker")).to_be_visible()

    # A 401 from a check the page has moved past is ignored, like a late answer.
    held = []
    page.route(check_url(origin, first), lambda route: held.append(route), times=1)
    page.get_by_role("button", name="Today", exact=True).click()
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1
    with page.expect_response(lambda r: is_check(r.request) and second in r.url):
        page.get_by_label("Workspace", exact=True).select_option(second)
    button = page.get_by_role("button", name=SHORTCUT, exact=True)
    expect(button).to_be_visible()
    held[0].fulfill(status=401, json={"detail": "Unauthorized"})
    settle(page, check_url(origin, first))
    expect(button).to_be_visible()
    expect(page.get_by_text("Your session is unavailable.", exact=False)).to_have_count(0)

    # A 401 from the current check signs out, as every other list does.
    page.route(
        check_url(origin, second),
        lambda route: route.fulfill(status=401, json={"detail": "Unauthorized"}),
        times=1,
    )
    page.get_by_role("button", name="Work items", exact=True).click()
    page.get_by_role("button", name="Today", exact=True).click()
    expect(page.get_by_text("Your session is unavailable.", exact=False)).to_be_visible()
    expect(shortcut(page)).to_be_hidden()
