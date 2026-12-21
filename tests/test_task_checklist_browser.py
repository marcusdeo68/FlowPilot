"""Task checklists in Chromium: keyboard flow, conflicts, sharing, roles, and phones (0064a)."""

import json
from uuid import uuid4

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api.access import Visibility
from flowpilot_api.checklists import AddStep, ChecklistService
from flowpilot_api.work import Task
from flowpilot_api.work_service import Principal, WorkService
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def api(page, path, body=None, method="POST"):
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    result = lb.fetch(
        page,
        path,
        method=method,
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body=None if body is None else json.dumps(body),
    )
    assert result["status"] in (200, 201), result
    return json.loads(result["text"])


def own_task(page, origin, provider, title, steps=()):
    """Sign in, create a workspace and a private task with checklist steps."""
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Checklist workspace")
    base = f"/api/v2/workspaces/{workspace}/work"
    task = api(page, base, {"item": {"kind": "task", "title": title}})
    for step in steps:
        task = api(
            page,
            f"{base}/{task['id']}/checklist",
            {"expected_version": task["version"], "text": step},
        )["task"]
    page.reload()
    row = page.locator("#work-items > li").filter(has_text=title)
    row.wait_for()
    lb.open_more_actions(row)
    return workspace, task, row


def test_creator_builds_checklist_by_keyboard(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Keyboard checklist task")
    expect(row.get_by_role("button", name="Checklist", exact=True)).to_be_visible()
    # The toggle's name follows progress, so keep a structural handle on it.
    toggle = row.locator(".checklist-actions > button")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.focus()
    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(row.get_by_text("No steps yet.", exact=True)).to_be_visible()
    new_step = row.get_by_label("New step", exact=True)
    new_step.focus()
    for name in ("Book train", "Pack bag", "Water plants"):
        page.keyboard.type(name)
        with page.expect_response(lambda r: r.url.endswith("/checklist")) as added:
            page.keyboard.press("Enter")
        assert added.value.status == 201
        expect(new_step).to_have_value("")
        expect(new_step).to_be_focused()
    steps = row.get_by_role("list", name="Checklist steps")
    expect(steps.get_by_role("checkbox")).to_have_count(3)
    expect(toggle).to_have_text("Checklist 0/3")

    first = steps.get_by_role("checkbox", name="Book train")
    first.focus()
    with page.expect_response(lambda r: r.url.endswith("/check")):
        page.keyboard.press("Space")
    expect(first).to_be_checked()
    expect(first).to_be_focused()
    expect(row).to_contain_text("Checklist 1/3")
    expect(toggle).to_have_text("Checklist 1/3")

    rename = steps.get_by_role("button", name="Rename step 2", exact=True)
    rename.focus()
    page.keyboard.press("Enter")
    field = steps.get_by_label("Step 2 text", exact=True)
    expect(field).to_be_focused()
    expect(field).to_have_value("Pack bag")
    page.keyboard.press("Escape")
    expect(steps.get_by_role("button", name="Rename step 2", exact=True)).to_be_focused()
    page.keyboard.press("Enter")
    field.fill("Pack light")
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        page.keyboard.press("Enter")
    expect(steps.get_by_role("checkbox", name="Pack light")).to_be_visible()
    expect(steps.get_by_role("button", name="Rename step 2", exact=True)).to_be_focused()

    # Deleting the last step moves focus to the add field; otherwise to the next step.
    steps.get_by_role("button", name="Delete step 3", exact=True).click()
    expect(steps.get_by_role("checkbox")).to_have_count(2)
    expect(new_step).to_be_focused()
    steps.get_by_role("button", name="Delete step 1", exact=True).click()
    expect(steps.get_by_role("checkbox")).to_have_count(1)
    expect(steps.get_by_role("checkbox", name="Pack light")).to_be_focused()
    expect(toggle).to_have_text("Checklist 0/1")
    expect(row).to_contain_text("Checklist 0/1")

    # A blank step is refused before any request is sent.
    new_step.fill("   ")
    new_step.press("Enter")
    expect(row.get_by_text("Enter 1–200 characters on one line.", exact=True)).to_be_visible()
    # The updated version is reused: editing the task after checklist changes succeeds.
    row.get_by_role("button", name="Edit task", exact=True).click()
    page.get_by_label("Task title", exact=True).fill("Keyboard checklist task renamed")
    page.get_by_role("button", name="Save changes", exact=True).click()
    expect(page.get_by_text("Task updated.", exact=True)).to_be_visible()


def test_stale_checklist_offers_retry(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, task, row = own_task(page, origin, provider, "Stale checklist task", ["First"])
    row.get_by_role("button", name="Checklist 0/1", exact=True).click()
    first = row.get_by_role("checkbox", name="First")
    expect(first).to_be_enabled()
    # Another tab adds a step, so this row's version is stale.
    api(
        page,
        f"/api/v2/workspaces/{workspace}/work/{task['id']}/checklist",
        {"expected_version": task["version"], "text": "Second"},
    )
    with page.expect_response(lambda r: r.url.endswith("/check")) as conflict:
        first.click()
    assert conflict.value.status == 409
    expect(row.get_by_text("This checklist changed.", exact=False)).to_be_visible()
    expect(first).not_to_be_checked()
    expect(first).to_be_disabled()
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_visible()
    expect(retry).to_be_focused()
    page.keyboard.press("Enter")
    fresh = page.locator("#work-items > li").filter(has_text="Stale checklist task")
    lb.open_more_actions(fresh)
    fresh.get_by_role("button", name="Checklist 0/2", exact=True).click()
    fresh.get_by_role("checkbox", name="First").check()
    expect(fresh.get_by_role("button", name="Checklist 1/2", exact=True)).to_be_visible()


@pytest.mark.parametrize("action", ["add", "rename", "check", "delete"])
def test_rejected_checklist_write_focuses_correction(login_browser, action):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, task, row = own_task(page, origin, provider, "Rejected step", ["First"])
    row.get_by_role("button", name="Checklist 0/1", exact=True).click()
    checkbox = row.get_by_role("checkbox", name="First")
    expect(checkbox).to_be_enabled()
    if action == "add":
        target = row.get_by_label("New step", exact=True)
        target.fill("Another step")
        submit = row.get_by_role("button", name="Add step")
    elif action == "rename":
        row.get_by_role("button", name="Rename step 1").click()
        target = row.get_by_label("Step 1 text")
        target.fill("Revised step")
        submit = row.get_by_role("button", name="Save", exact=True)
    elif action == "check":
        submit = target = checkbox
    else:
        submit = target = row.get_by_role("button", name="Delete step 1")
    path = origin + f"/api/v2/workspaces/{workspace}/work/{task['id']}/checklist**"
    page.route(path, lambda route: route.fulfill(status=422), times=1)
    submit.press("Space" if action == "check" else "Enter")
    expect(row.get_by_text("characters on one line.", exact=False)).to_be_visible()
    expect(target).to_be_focused()
    if action == "check":
        expect(checkbox).not_to_be_checked()


def test_fast_checklist_validation_returns_focus_to_new_step(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, task, row = own_task(page, origin, provider, "Fast checklist validation", ["First"])
    row.get_by_role("button", name="Checklist 0/1", exact=True).click()
    expect(row.get_by_role("checkbox", name="First")).to_be_enabled()
    target = row.get_by_label("New step", exact=True)
    target.fill("Another step")
    # Settle before the next rendering opportunity, when a disabled button
    # can still be the active element. All other requests use the real API.
    page.evaluate(
        """path => {
            const fetch = window.fetch.bind(window);
            window.fetch = (url, options) => url === path && options?.method === "POST"
              ? Promise.resolve(new Response(null, {status: 422})) : fetch(url, options);
        }""",
        f"/api/v2/workspaces/{workspace}/work/{task['id']}/checklist",
    )
    row.get_by_role("button", name="Add step").press("Enter")
    expect(row.get_by_text("characters on one line.", exact=False)).to_be_visible()
    expect(target).to_be_focused()


def test_sharing_member_and_read_only_views(login_browser, pg):
    from playwright.sync_api import expect

    page, context, origin, provider, sign, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Shared checklist task", ["Step A", "Step B"])
    row.get_by_role("button", name="Share with workspace", exact=True).click()
    preview = page.get_by_role("form", name="Review workspace sharing")
    expect(preview.locator("dd").filter(has_text="Step A")).to_have_text("Step A\nStep B")

    # The signed-in user joins a team where the owner shared a task with steps.
    me = json.loads(lb.fetch(page, "/api/v2/me")["text"])["id"]
    team, owner = uuid4(), uuid4()
    with pg[0].begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, :iss, 'team-owner')"),
            {"id": owner, "iss": provider},
        )
        connection.execute(
            text("INSERT INTO workspaces (id, name) VALUES (:id, 'Team workspace')"), {"id": team}
        )
        for user, role in ((owner, "owner"), (me, "member")):
            connection.execute(
                text("""INSERT INTO memberships (workspace_id, user_id, role)
                VALUES (:w, :u, :r)"""),
                {"w": team, "u": user, "r": role},
            )
    service = WorkService(pg[0])
    principal = Principal(provider, "team-owner")
    task = service.create_work(
        principal, team, Task(title="Team checklist task"), visibility=Visibility.WORKSPACE
    )
    checklists = ChecklistService(service)
    for version, step in ((1, "Owner step 1"), (2, "Owner step 2")):
        checklists.add(principal, team, task.id, AddStep(expected_version=version, text=step))

    page.reload()
    page.get_by_label("Workspace", exact=True).select_option(str(team))
    team_row = page.locator("#work-items > li").filter(has_text="Team checklist task")
    lb.open_more_actions(team_row)
    team_row.get_by_role("button", name="Checklist 0/2", exact=True).click()
    steps = team_row.get_by_role("list", name="Checklist steps")
    steps.get_by_role("checkbox", name="Owner step 2").check()
    expect(team_row.get_by_role("button", name="Checklist 1/2", exact=True)).to_be_visible()
    expect(team_row.get_by_role("button", name="Rename", exact=False)).to_have_count(0)
    expect(team_row.get_by_role("button", name="Delete", exact=False)).to_have_count(0)
    expect(team_row.get_by_label("New step")).to_have_count(0)

    context.clear_cookies()
    page.goto(origin + "/api/v2/test-login-browser")
    exchanged = lb.fetch(
        page,
        "/api/v2/session",
        method="POST",
        headers={"Authorization": f"Bearer {sign('new-browser-user', scope='flowpilot:read')}"},
    )
    assert exchanged["status"] == 201
    page.goto(origin + "/api/v2/workspace")
    page.get_by_label("Workspace", exact=True).select_option(str(team))
    lb.open_more_actions(team_row)
    team_row.get_by_role("button", name="Checklist 1/2", exact=True).click()
    boxes = team_row.get_by_role("checkbox")
    expect(boxes).to_have_count(2)
    for index in range(2):
        expect(boxes.nth(index)).to_be_disabled()
    expect(boxes.nth(1)).to_be_checked()


def hold(page, pattern):
    """Hold matching requests until the test releases them."""
    held = []
    page.route(pattern, lambda route: held.append(route))
    return held


def test_status_change_disables_checklist_and_releases_the_list(login_browser):
    """Regression (audit F1/F2): a tick during a pending status change locked the list."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Race task", ["One", "Two"])
    row.locator(".checklist-actions > button").click()
    box = row.get_by_role("checkbox", name="One")
    expect(box).to_be_enabled()
    transitions = hold(page, "**/transitions")
    checks = hold(page, "**/check")
    row.get_by_role("button", name="Start task", exact=True).click()
    page.wait_for_function("() => document.querySelector('#new-task').disabled")
    expect(box).to_be_disabled()
    expect(row.get_by_label("New step", exact=True)).to_be_disabled()
    expect(row.get_by_role("button", name="Rename step 1", exact=True)).to_be_disabled()
    box.click(force=True)
    page.wait_for_timeout(300)
    assert len(transitions) == 1 and checks == []
    transitions[0].continue_()
    fresh = page.locator("#work-items > li").filter(has_text="Race task")
    expect(fresh).to_contain_text("active")
    expect(page.locator("#new-task")).to_be_enabled()
    expect(page.get_by_label("Work view", exact=True)).to_be_enabled()
    expect(page.locator("#show-today")).to_be_enabled()
    assert checks == []
    page.unroute("**/check")
    fresh.locator(".checklist-actions > button").click()
    fresh.get_by_role("checkbox", name="One").check()
    expect(fresh.locator(".checklist-actions > button")).to_have_text("Checklist 1/2")
    expect(fresh.get_by_role("button", name="Complete task", exact=True)).to_be_enabled()


def test_checklist_write_for_a_replaced_row_still_releases_the_list(login_browser):
    """Regression (audit F1): a result for a detached row must not leave the list locked."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Detached task", ["One"])
    row.locator(".checklist-actions > button").click()
    checks = hold(page, "**/check")
    row.get_by_role("checkbox", name="One").click()
    page.wait_for_function("() => document.querySelector('#work-view').disabled")
    assert len(checks) == 1
    # Replace the row while the write is in flight, as a re-render would.
    row.evaluate("(element) => element.replaceWith(element.cloneNode(true))")
    checks[0].continue_()
    expect(page.locator("#task-feedback")).to_contain_text("Refresh the work list")
    expect(page.get_by_label("Work view", exact=True)).to_be_enabled()
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_visible()
    retry.click()
    fresh = page.locator("#work-items > li").filter(has_text="Detached task")
    lb.open_more_actions(fresh)
    expect(fresh.locator(".checklist-actions > button")).to_have_text("Checklist 1/1")
    expect(page.locator("#new-task")).to_be_enabled()
    expect(fresh.get_by_role("button", name="Start task", exact=True)).to_be_enabled()


def test_task_editor_disables_checklist_controls(login_browser):
    """Audit F2: steps cannot change while the task editor is open."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Editor task", ["One"])
    row.locator(".checklist-actions > button").click()
    box = row.get_by_role("checkbox", name="One")
    expect(box).to_be_enabled()
    row.get_by_role("button", name="Edit task", exact=True).click()
    expect(row.locator(".entry-inspector")).to_be_hidden()
    expect(row.locator(".checklist input[type=checkbox]")).to_be_disabled()
    expect(row.get_by_label("New step", exact=True)).to_be_disabled()
    for label in ("Add step", "Delete step 1"):
        expect(
            row.get_by_role("button", name=label, exact=True, include_hidden=True)
        ).to_be_disabled()
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(box).to_be_enabled()
    expect(row.get_by_label("New step", exact=True)).to_be_enabled()
    expect(row.get_by_role("button", name="Delete step 1", exact=True)).to_be_enabled()


def test_opening_the_checklist_refreshes_row_progress_and_version(login_browser):
    """Audit F3: the panel's GET updates the row's version and progress."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, task, row = own_task(page, origin, provider, "Fresh task", ["One"])
    base = f"/api/v2/workspaces/{workspace}/work/{task['id']}"
    toggle = row.locator(".checklist-actions > button")
    expect(toggle).to_have_text("Checklist 0/1")
    # Another tab adds a step; this row still shows the older version.
    task = api(page, base + "/checklist", {"expected_version": task["version"], "text": "Two"})[
        "task"
    ]
    toggle.click()
    expect(toggle).to_have_text("Checklist 0/2")
    expect(row).to_contain_text("Checklist 0/2")
    with page.expect_response(lambda r: r.url.endswith("/check")) as checked:
        row.get_by_role("checkbox", name="Two").check()
    assert checked.value.status == 200
    expect(toggle).to_have_text("Checklist 1/2")
    # The adopted version also serves the other row buttons.
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as started:
        row.get_by_role("button", name="Start task", exact=True).click()
    assert started.value.status == 200

    # When other fields changed too, the row asks for a refresh instead.
    current = json.loads(lb.fetch(page, base)["text"])
    api(
        page,
        base + "/task-details",
        {
            "expected_version": current["version"],
            "details": {"title": "Fresh task renamed", "description": None, "due_date": None},
        },
        method="PATCH",
    )
    fresh = page.locator("#work-items > li").filter(has_text="Fresh task")
    fresh_toggle = fresh.locator(".checklist-actions > button")
    expect(fresh_toggle).to_have_attribute("aria-expanded", "false")
    fresh_toggle.click()
    expect(fresh.get_by_text("This task changed.", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Retry work list", exact=True)).to_be_visible()


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE["414"], mobile.MOBILE_DARK],
    ids=["360", "414", "360-dark"],
)
def test_checklist_fits_phones_and_passes_axe(login_browser, login_browser_context):
    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    csp = []
    page.on(
        "console",
        lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None,
    )
    _, _, row = own_task(page, origin, provider, "Phone checklist task", [mobile.LONG, "Short"])
    row.get_by_role("button", name="Checklist 0/2", exact=True).click()
    row.get_by_role("checkbox", name="Short").wait_for()
    mobile.check(page, "checklist", width)
    row.get_by_role("button", name="Rename step 1", exact=True).click()
    row.get_by_label("Step 1 text", exact=True).wait_for()
    mobile.check(page, "checklist rename", width)
    assert csp == []
