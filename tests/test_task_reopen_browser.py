"""Reopening tasks in Chromium: Undo completion, Reopen task, conflicts, the editor, phones."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

DETACHED = "Task reopened. Its next occurrence stays in your list, so this one no longer repeats."


def seeded(page, origin, provider, name, *tasks, any_status=False):
    """Sign in, create a workspace and tasks through the API, then reload the list.

    With any_status, finished tasks stay listed (the default hides them, 0105a)."""
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    created = [api(page, f"/api/v2/workspaces/{workspace}/work", body) for body in tasks]
    page.reload()
    if any_status:
        show_any_status(page)
    return workspace, created


def show_any_status(page):
    lb.wait_for_workspace_list(page)
    lb.open_work_tools(page)
    with page.expect_response(lambda response: "/work-page" in response.url):
        page.get_by_label("Task status", exact=True).select_option("")


def task(title, due=None, repeat=None):
    body = {"item": {"kind": "task", "title": title, "due_date": due}}
    if repeat is not None:
        body["repeat"] = repeat
    return body


def row(page, text):
    return page.locator("#work-items > li").filter(has_text=text)


def click_status(page, item, label):
    lb.open_more_actions(item)
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as moved:
        item.get_by_role("button", name=label, exact=True).click()
    assert moved.value.status == 200, moved.value.text()
    return moved.value


def move(page, workspace, work, target):
    return api(
        page,
        f"/api/v2/workspaces/{workspace}/work/{work['id']}/transitions",
        {"expected_version": work["version"], "target": target},
    )


def test_undo_completion_in_today(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Undo today")
    today = page.evaluate("() => localDate()")
    api(page, f"/api/v2/workspaces/{workspace}/work", task("Water plants", today))
    page.reload()
    page.get_by_role("button", name="Today", exact=True).click()
    plants = row(page, "Water plants")
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    expect(undo).to_be_hidden()
    click_status(page, plants, "Start task")
    expect(plants.get_by_role("button", name="Edit task", exact=True)).to_be_focused()
    done = click_status(page, plants, "Complete task")
    assert done.json()["data"]["status"] == "completed"
    expect(plants).to_have_count(0)
    expect(page.get_by_text("Completed: Water plants", exact=True)).to_be_visible()
    expect(undo).to_be_visible()
    expect(undo).to_be_enabled()
    expect(undo).to_be_focused()
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as reopened:
        undo.click()
    assert reopened.value.status == 200
    assert reopened.value.request.post_data_json == {
        "expected_version": done.json()["version"],
        "target": "open",
    }
    expect(page.get_by_text("Task reopened.", exact=True)).to_be_visible()
    expect(plants.get_by_role("button", name="Start task", exact=True)).to_be_visible()
    expect(plants).to_contain_text("open")
    expect(undo).to_be_hidden()
    # Focus returns to the reopened row's first control.
    expect(plants.get_by_role("button", name="Edit task", exact=True)).to_be_focused()


def test_undo_detaches_a_continued_repeating_task(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    seeded(
        page,
        origin,
        provider,
        "Undo repeat",
        task("Pay synthetic rent", "2026-01-31", {"unit": "monthly", "interval": 1}),
        any_status=True,
    )
    first = row(page, "Due 2026-01-31")
    expect(first).to_contain_text("Repeats monthly")
    click_status(page, first, "Start task")
    click_status(page, first, "Complete task")
    expect(
        page.get_by_text(
            "Completed: Pay synthetic rent. The next one is due 2026-02-28.", exact=True
        )
    ).to_be_visible()
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    expect(undo).to_be_focused()
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as reopened:
        undo.click()
    assert reopened.value.status == 200
    assert reopened.value.json()["repeat"] is None
    expect(page.get_by_text(DETACHED, exact=True)).to_be_visible()
    expect(undo).to_be_hidden()
    expect(first).to_contain_text("open")
    expect(first).not_to_contain_text("Repeats")
    second = row(page, "Due 2026-02-28")
    expect(second).to_contain_text("Repeats monthly")
    expect(second).to_contain_text("open")


def test_reopen_task_from_filters_and_after_cancel(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (finished, plain) = seeded(
        page, origin, provider, "Reopen rows", task("Finished chore"), task("Dropped chore")
    )
    started = move(page, workspace, finished, "active")
    move(page, workspace, started, "completed")
    page.reload()
    show_any_status(page)

    # Cancel asks first and says the task can be reopened.
    dropped = row(page, "Dropped chore")
    messages = []

    def accept(dialog):
        messages.append(dialog.message)
        dialog.accept()

    page.once("dialog", accept)
    click_status(page, dropped, "Cancel task")
    assert messages == ["Cancel this task? You can reopen it later from Work items."]
    expect(dropped).to_contain_text("canceled")
    expect(page.get_by_role("button", name="Undo completion", exact=True)).to_be_hidden()
    expect(dropped.get_by_role("button", name="Reopen task", exact=True)).to_be_visible()

    # With the Completed filter, reopening moves the row out of the list.
    page.get_by_label("Task status", exact=True).select_option("completed")
    chore = row(page, "Finished chore")
    expect(chore).to_contain_text("completed")
    expect(dropped).to_have_count(0)
    reopened = click_status(page, chore, "Reopen task")
    assert reopened.request.post_data_json["target"] == "open"
    expect(page.get_by_text("Task reopened.", exact=True)).to_be_visible()
    expect(chore).to_have_count(0)
    expect(page.get_by_text("No tasks match the current filters.", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Work items", exact=True)).to_be_focused()

    # The canceled row reopens in place in the unfiltered list.
    page.get_by_label("Task status", exact=True).select_option("")
    click_status(page, dropped, "Reopen task")
    expect(page.get_by_text("Task reopened.", exact=True)).to_be_visible()
    expect(dropped).to_contain_text("open")
    expect(dropped.get_by_role("button", name="Start task", exact=True)).to_be_visible()
    lb.open_more_actions(chore)
    expect(chore.get_by_role("button", name="Start task", exact=True)).to_be_visible()


def test_undo_conflict_and_view_change(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (first, second) = seeded(
        page,
        origin,
        provider,
        "Undo conflicts",
        task("Conflict chore"),
        task("Switch chore"),
        any_status=True,
    )
    conflict = row(page, "Conflict chore")
    click_status(page, conflict, "Start task")
    done = click_status(page, conflict, "Complete task").json()
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    expect(undo).to_be_visible()
    # Someone else reopens it first, so the undo's version is stale.
    move(page, workspace, done, "open")
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as refused:
        undo.click()
    assert refused.value.status == 409
    expect(
        page.get_by_text(
            "This task changed. Refresh the work list to see its current status.", exact=True
        )
    ).to_be_visible()
    expect(undo).to_be_hidden()
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_visible()
    retry.click()
    lb.open_more_actions(conflict)
    expect(conflict.get_by_role("button", name="Start task", exact=True)).to_be_visible()

    switch = row(page, "Switch chore")
    click_status(page, switch, "Start task")
    click_status(page, switch, "Complete task")
    expect(undo).to_be_visible()
    # Undo shares the row buttons' locks: an open editor disables it.
    page.get_by_role("button", name="New task", exact=True).click()
    expect(undo).to_be_disabled()
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(undo).to_be_enabled()
    page.get_by_role("combobox", name="Work view").select_option("events")
    expect(undo).to_be_hidden()
    page.get_by_role("combobox", name="Work view").select_option("all")
    expect(switch).to_contain_text("completed")
    expect(undo).to_be_hidden()
    # Another status change also replaces the undo.
    click_status(page, conflict, "Start task")
    click_status(page, conflict, "Complete task")
    expect(undo).to_be_visible()
    click_status(page, switch, "Reopen task")
    expect(undo).to_be_hidden()


def test_editor_explains_a_continued_series(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (created,) = seeded(
        page,
        origin,
        provider,
        "Continued series",
        task("Pay synthetic rent", "2026-01-31", {"unit": "monthly", "interval": 1}),
    )
    started = move(page, workspace, created, "active")
    done = move(page, workspace, started, "completed")
    move(page, workspace, done, "open")
    page.reload()
    first = row(page, "Due 2026-01-31")
    expect(first).not_to_contain_text("Repeats")
    lb.open_more_actions(first)
    first.get_by_role("button", name="Edit task", exact=True).click()
    page.get_by_label("Repeat", exact=True).select_option("weekly")
    save = page.get_by_role("button", name="Save changes", exact=True)
    with page.expect_response(lambda r: r.url.endswith("/task-details")) as refused:
        save.click()
    assert refused.value.status == 409
    expect(
        page.get_by_text(
            "This task already has its next occurrence. Choose Does not repeat, "
            "or change the rule on that task.",
            exact=True,
        )
    ).to_be_visible()
    expect(save).to_be_enabled()
    page.get_by_label("Repeat", exact=True).select_option("")
    page.get_by_label("Task title", exact=True).fill("Pay synthetic rent once")
    with page.expect_response(lambda r: r.url.endswith("/task-details")) as saved:
        save.click()
    assert saved.value.status == 200
    expect(page.get_by_text("Task updated.", exact=True)).to_be_visible()


@pytest.mark.parametrize(
    "login_browser_context", [mobile.MOBILE["360"], mobile.MOBILE["414"]], ids=["360", "414"]
)
def test_reopen_controls_fit_phones_and_pass_axe(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    csp = []
    page.on(
        "console",
        lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None,
    )
    seeded(
        page,
        origin,
        provider,
        "Phone reopen",
        task("Phone chore with a long synthetic title"),
        any_status=True,
    )
    chore = row(page, "Phone chore")
    click_status(page, chore, "Start task")
    click_status(page, chore, "Complete task")
    expect(page.get_by_role("button", name="Undo completion", exact=True)).to_be_visible()
    lb.open_more_actions(chore)
    expect(chore.get_by_role("button", name="Reopen task", exact=True)).to_be_visible()
    mobile.check(page, "undo completion", width)
    assert csp == []


DENIED_UPDATE = "You no longer have permission to update this task."


@pytest.mark.parametrize(
    ("action", "status"),
    [("Start task", 404), ("Undo completion", 403), ("Undo completion", 404)],
    ids=["start-404", "undo-403", "undo-404"],
)
def test_denied_status_change_focuses_retry(login_browser, action, status):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    seeded(page, origin, provider, "Denied status", task("Feed synthetic cat"))
    cat = row(page, "Feed synthetic cat")
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    if action == "Undo completion":
        click_status(page, cat, "Start task")
        click_status(page, cat, "Complete task")
        expect(undo).to_be_focused()
        control = undo
    else:
        lb.open_more_actions(cat)
        control = cat.get_by_role("button", name="Start task", exact=True)
        control.focus()
    page.route("**/work/*/transitions", lambda route: route.fulfill(status=status), times=1)
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as denied:
        page.keyboard.press("Enter")
    assert denied.value.status == status
    expect(control).to_be_hidden()
    expect(page.get_by_text(DENIED_UPDATE, exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Retry work list", exact=True)).to_be_focused()


def test_denied_undo_in_today_focuses_refresh_workspaces(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Denied undo today")
    today = page.evaluate("() => localDate()")
    api(page, f"/api/v2/workspaces/{workspace}/work", task("Sweep synthetic porch", today))
    page.reload()
    page.get_by_role("button", name="Today", exact=True).click()
    porch = row(page, "Sweep synthetic porch")
    click_status(page, porch, "Start task")
    click_status(page, porch, "Complete task")
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    expect(undo).to_be_focused()
    page.route("**/work/*/transitions", lambda route: route.fulfill(status=403), times=1)
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as denied:
        page.keyboard.press("Enter")
    assert denied.value.status == 403
    expect(page.get_by_text("Today is unavailable.", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Refresh workspaces", exact=True)).to_be_focused()


@pytest.mark.parametrize("outcome", ["denied", "reopened"])
def test_undo_during_today_reload_places_focus_when_it_settles(login_browser, outcome):
    """Undo pressed before the completion's reload settles keeps its focus (FP-076)."""
    from playwright.sync_api import Route, expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Denied undo reload")
    today = page.evaluate("() => localDate()")
    api(page, f"/api/v2/workspaces/{workspace}/work", task("Mop synthetic hall", today))
    page.reload()
    page.get_by_role("button", name="Today", exact=True).click()
    hall = row(page, "Mop synthetic hall")
    click_status(page, hall, "Start task")
    expect(hall.get_by_role("button", name="Complete task", exact=True)).to_be_enabled()
    reloads: list[Route] = []
    page.route("**/work-due?*", lambda route: reloads.append(route))
    click_status(page, hall, "Complete task")
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    expect(undo).to_be_focused()
    expect(page.get_by_text("Loading work items…", exact=True)).to_be_visible()
    reopens: list[Route] = []
    page.route("**/work/*/transitions", lambda route: reopens.append(route))
    page.keyboard.press("Enter")
    expect(undo).to_be_disabled()
    page.wait_for_function("() => true")  # one round trip delivers the held-route events
    assert len(reloads) == 1 and len(reopens) == 1
    # The completion's reload settles while Undo's own request is still pending.
    reloads[0].continue_()
    expect(page.get_by_text("No tasks due today or overdue.", exact=True)).to_be_visible()
    if outcome == "reopened":
        page.unroute("**/work-due?*")
        with page.expect_response(lambda r: r.url.endswith("/transitions")) as reopened:
            reopens[0].continue_()
        assert reopened.value.status == 200
        expect(page.get_by_text("Task reopened.", exact=True)).to_be_visible()
        expect(hall.get_by_role("button", name="Edit task", exact=True)).to_be_focused()
        return
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as denied:
        reopens[0].fulfill(status=403)
    assert denied.value.status == 403
    expect(page.get_by_text("Today is unavailable.", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Refresh workspaces", exact=True)).to_be_focused()
