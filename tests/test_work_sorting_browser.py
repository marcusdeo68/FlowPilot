"""Sorted Work items and the Unfinished filter in Chromium (0070)."""

from urllib.parse import parse_qs, urlsplit

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

CHANGED = "The work list changed. Retry to start from the first page."
BY_DUE = "Tasks sorted by due date."
BY_PRIORITY = "Tasks sorted by priority, then due date."


def seeded(page, origin, provider, name, *tasks):
    """Sign in, create a workspace and tasks through the API, then reload the list."""
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    base = f"/api/v2/workspaces/{workspace}"
    created = [api(page, base + "/work", body) for body in tasks]
    page.reload()
    page.locator("#work-items > li").first.wait_for()
    return base, created


def task(title, due=None, priority=None, **extra):
    body = {"item": {"kind": "task", "title": title, "due_date": due}, **extra}
    if priority is not None:
        body["priority"] = priority
    return body


def titles(page):
    return page.locator("#work-items > li > details.work-entry > summary strong")


def row(page, title):
    return page.locator("#work-items > li").filter(has=page.locator("strong", has_text=title))


def sort_control(page):
    return page.get_by_label("Sort by", exact=True)


def query_of(request):
    return parse_qs(urlsplit(request.url).query)


def move(page, base, work, *targets):
    for target in targets:
        work = api(
            page,
            f"{base}/work/{work['id']}/transitions",
            {"expected_version": work["version"], "target": target},
        )
    return work


def reschedule(page, base, work, due):
    return api(
        page,
        f"{base}/work/{work['id']}/task-details",
        {
            "expected_version": work["version"],
            "details": {"title": work["data"]["title"], "description": None, "due_date": due},
        },
        method="PATCH",
    )


def test_due_sort_orders_tasks_and_loads_more(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    # Created first: two undated tasks. Then 21 dated tasks, each due before the last one made.
    bodies = [task("Undated A"), task("Undated B")]
    bodies += [task(f"Dated {i:02}", f"2027-01-{22 - i:02}") for i in range(1, 22)]
    seeded(page, origin, provider, "Due sort", *bodies)
    expect(titles(page).first).to_have_text("Dated 21")  # newest first by default
    lb.open_work_tools(page)
    with page.expect_request("**/work-page/sorted?*") as sent:
        sort_control(page).select_option("due")
    assert sent.value.method == "GET"
    # The default Task status is Unfinished (0105a).
    assert query_of(sent.value) == {
        "limit": ["20"],
        "sort": ["due"],
        "task_status": ["unfinished_work"],
    }
    expected = [f"Dated {i:02}" for i in range(21, 0, -1)] + ["Undated B", "Undated A"]
    expect(titles(page)).to_have_text(expected[:20])
    expect(page.locator("#work-status")).to_have_text(BY_DUE)
    expect(page.get_by_role("button", name="New event", exact=True)).to_be_hidden()
    more = page.get_by_role("button", name="Load more", exact=True)
    with page.expect_request("**/work-page/sorted?*") as appended:
        more.click()
    appended_query = query_of(appended.value)
    assert appended_query["sort"] == ["due"] and appended_query["cursor"][0].startswith("d1.")
    expect(titles(page)).to_have_text(expected)
    expect(more).to_be_hidden()
    # Newest first again sends the original request.
    with page.expect_request("**/work-page?*") as plain:
        sort_control(page).select_option("")
    assert query_of(plain.value) == {"limit": ["20"], "task_status": ["unfinished_work"]}
    expect(titles(page).first).to_have_text("Dated 21")
    expect(page.locator("#work-status")).to_have_text("")
    expect(page.get_by_role("button", name="New event", exact=True)).to_be_visible()


def test_priority_sort_with_unfinished_project_and_search(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Priority sort")
    base = f"/api/v2/workspaces/{workspace}"
    project = api(page, base + "/projects", {"name": "Trip"})
    in_trip = {"project_id": project["id"]}
    api(page, base + "/work", task("Trip low", "2027-01-01", "low", **in_trip))
    api(page, base + "/work", task("Trip normal later", "2027-02-01", **in_trip))
    api(page, base + "/work", task("Trip high undated", None, "high", **in_trip))
    api(page, base + "/work", task("Trip normal sooner", "2027-01-15", **in_trip))
    api(page, base + "/work", task("Trip high dated", "2027-03-01", "high", **in_trip))
    done = api(page, base + "/work", task("Trip high done", "2027-01-01", "high", **in_trip))
    move(page, base, done, "active", "completed")
    api(page, base + "/work", task("Home high", "2027-01-01", "high"))
    api(page, base + "/work", task("Trip elsewhere", "2027-01-01", "high"))
    page.reload()
    titles(page).first.wait_for()
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("unfinished")
    expect(titles(page)).to_have_count(7)
    sort_control(page).select_option("priority")
    expect(page.locator("#work-status")).to_have_text(BY_PRIORITY)
    page.get_by_label("Project filter", exact=True).select_option(label="Trip")
    expect(titles(page)).to_have_count(5)
    page.get_by_role("searchbox", name="Search work titles").fill("  trip ")
    with page.expect_request("**/work-page/sorted/search") as sent:
        page.get_by_role("button", name="Search", exact=True).click()
    assert sent.value.method == "POST"
    assert sent.value.post_data_json == {
        "limit": 20,
        "sort": "priority",
        "task_status": "unfinished",
        "project_id": project["id"],
        "q": "trip",
    }
    expect(titles(page)).to_have_text(
        [
            "Trip high dated",
            "Trip high undated",
            "Trip normal sooner",
            "Trip normal later",
            "Trip low",
        ]
    )
    expect(page.get_by_role("button", name="New event", exact=True)).to_be_hidden()
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_visible()
    page.get_by_role("searchbox", name="Search work titles").fill("nothing")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.locator("#work-status")).to_have_text("No tasks match the current filters.")


def test_unfinished_due_sort_with_completion_and_undo(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, (first, second, third, dropped) = seeded(
        page,
        origin,
        provider,
        "Unfinished undo",
        task("First chore", "2027-01-01"),
        task("Second chore", "2027-01-02"),
        task("Third chore", "2027-01-03"),
        task("Dropped chore", "2027-01-01"),
    )
    move(page, base, dropped, "canceled")
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("unfinished")
    sort_control(page).select_option("due")
    expect(titles(page)).to_have_text(["First chore", "Second chore", "Third chore"])
    chore = row(page, "Second chore")
    lb.open_more_actions(chore)
    chore.get_by_role("button", name="Start task", exact=True).click()
    expect(chore.get_by_role("button", name="Complete task", exact=True)).to_be_visible()
    with page.expect_request("**/work-page/sorted?*") as reloaded:
        chore.get_by_role("button", name="Complete task", exact=True).click()
    assert query_of(reloaded.value) == {
        "limit": ["20"],
        "sort": ["due"],
        "task_status": ["unfinished"],
    }
    expect(titles(page)).to_have_text(["First chore", "Third chore"])
    undo = page.get_by_role("button", name="Undo completion", exact=True)
    expect(undo).to_be_focused()
    undo.click()
    expect(page.get_by_text("Task reopened.", exact=True)).to_be_visible()
    expect(titles(page)).to_have_text(["First chore", "Second chore", "Third chore"])
    expect(chore.get_by_role("button", name="Edit task", exact=True)).to_be_focused()
    expect(row(page, "Dropped chore")).to_have_count(0)
    expect(sort_control(page)).to_have_value("due")


def test_repeated_or_refused_rows_restart_the_sorted_list(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    bodies = [task(f"Chore {i:02}", f"2027-01-{i:02}") for i in range(1, 22)]
    base, created = seeded(page, origin, provider, "Repeated rows", *bodies)
    lb.open_work_tools(page)
    sort_control(page).select_option("due")
    expect(titles(page)).to_have_count(20)
    expect(titles(page).first).to_have_text("Chore 01")
    # Another session moves a task already on screen past the page boundary.
    reschedule(page, base, created[0], "2027-02-01")
    more = page.get_by_role("button", name="Load more", exact=True)
    more.click()
    expect(page.get_by_text(CHANGED, exact=True)).to_be_visible()
    expect(titles(page)).to_have_count(0)
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    retry.click()
    expect(titles(page).first).to_have_text("Chore 02")
    more.click()
    expect(titles(page)).to_have_count(21)
    expect(titles(page).last).to_have_text("Chore 01")
    expect(sort_control(page)).to_have_value("due")

    # A cursor the server refuses (422) also restarts the list.
    sort_control(page).select_option("priority")
    expect(titles(page)).to_have_count(20)
    page.route(
        "**/work-page/sorted?*cursor=*",
        lambda route: route.fulfill(
            status=422, content_type="application/json", body='{"detail": "refused"}'
        ),
        times=1,
    )
    more.click()
    expect(page.get_by_text(CHANGED, exact=True)).to_be_visible()
    retry.click()
    more.click()
    expect(titles(page)).to_have_count(21)
    # Any other failure keeps the loaded rows.
    sort_control(page).select_option("due")
    expect(titles(page)).to_have_count(20)
    page.route("**/work-page/sorted?*cursor=*", lambda route: route.fulfill(status=503), times=1)
    more.click()
    expect(
        page.get_by_text("Could not load more work items. Try again.", exact=True)
    ).to_be_visible()
    expect(titles(page)).to_have_count(20)
    more.click()
    expect(titles(page)).to_have_count(21)


def test_sort_visibility_persistence_and_reset(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Sort reset")
    base = f"/api/v2/workspaces/{workspace}"
    today = page.evaluate("() => localDate()")
    api(page, base + "/work", task("Due this week", today))
    later = api(page, base + "/work", task("Later task", "2099-01-01"))
    # Today shows View blocked tasks only when a task is blocked (0087).
    for target in ("active", "blocked"):
        later = api(
            page,
            base + f"/work/{later['id']}/transitions",
            {"expected_version": later["version"], "target": target},
        )
    page.reload()
    titles(page).first.wait_for()
    lb.open_work_tools(page)
    sort = sort_control(page)
    view = page.get_by_label("Work view", exact=True)
    sort.select_option("due")
    expect(titles(page)).to_have_text(["Due this week", "Later task"])
    for name in ("due", "schedule", "events"):
        view.select_option(name)
        expect(sort).to_be_hidden()
    for name in ("workspace", "private"):
        view.select_option(name)
        expect(sort).to_be_visible()
        expect(sort).to_have_value("due")
    # Week, then a saved task, then back to All work keeps the sort.
    view.select_option("schedule")
    page.get_by_role("button", name="Week", exact=True).click()
    page.get_by_role("button", name="Due this week", exact=True).click()
    expect(view).to_have_value("saved-task")
    expect(sort).to_be_hidden()
    with page.expect_request("**/work-page/sorted?*") as sent:
        view.select_option("all")
    # The default Task status is Unfinished (0105a).
    assert query_of(sent.value) == {
        "limit": ["20"],
        "sort": ["due"],
        "task_status": ["unfinished_work"],
    }
    expect(sort).to_have_value("due")

    # The Today shortcut resets the sort and sends no sort.
    page.get_by_role("button", name="Today", exact=True).click()
    button = page.get_by_role("button", name="View blocked tasks", exact=True)
    expect(button).to_be_visible()
    # Match the list request, not Today's one-row check (0087).
    with page.expect_request(
        lambda r: "/work-page?" in r.url and query_of(r).get("limit") == ["20"]
    ) as shortcut:
        button.click()
    assert query_of(shortcut.value) == {"limit": ["20"], "task_status": ["blocked"]}
    expect(sort).to_have_value("")

    # Switching workspace resets it.
    sort.select_option("priority")
    other = lb.create_workspace_in_browser(page, origin, "Second sort workspace")
    expect(page.get_by_label("Workspace", exact=True)).to_have_value(other)
    expect(sort).to_have_value("")
    sort.select_option("priority")
    with page.expect_request("**/work-page?*"):
        page.get_by_label("Workspace", exact=True).select_option(workspace)
    expect(sort).to_have_value("")
    # Switching workspace restores the default status filter (0105a).
    expect(page.get_by_label("Task status", exact=True)).to_have_value("unfinished_work")

    # Signing out resets it as well.
    sort.select_option("due")
    page.get_by_role("button", name="Sign out", exact=True).click()
    page.get_by_role("link", name="Sign in", exact=True).wait_for()
    expect(sort).to_have_value("")


def test_checklist_ticks_and_edits_in_a_sorted_list(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, (first, second, third) = seeded(
        page,
        origin,
        provider,
        "Sorted edits",
        task("Alpha", "2027-01-01"),
        task("Bravo", "2027-01-02"),
        task("Charlie", "2027-01-03"),
    )
    api(
        page,
        f"{base}/work/{second['id']}/checklist",
        {"expected_version": second["version"], "text": "Pack bag"},
    )
    page.reload()
    titles(page).first.wait_for()
    lb.open_work_tools(page)
    sort_control(page).select_option("due")
    expect(titles(page)).to_have_text(["Alpha", "Bravo", "Charlie"])
    bravo = row(page, "Bravo")
    lb.open_more_actions(bravo)
    bravo.locator(".checklist-actions > button").click()
    step = bravo.get_by_role("checkbox", name="Pack bag")
    with page.expect_response(lambda r: r.url.endswith("/check")) as ticked:
        step.check()
    assert ticked.value.status == 200
    expect(step).to_be_checked()
    expect(bravo).to_contain_text("Checklist 1/1")
    expect(titles(page)).to_have_text(["Alpha", "Bravo", "Charlie"])

    # Editing a due date reloads page one with the task in its new place.
    lb.open_more_actions(row(page, "Alpha"))
    row(page, "Alpha").get_by_role("button", name="Edit task", exact=True).click()
    page.get_by_label("Due date", exact=True).fill("2027-02-01")
    with page.expect_request("**/work-page/sorted?*"):
        page.get_by_role("button", name="Save changes", exact=True).click()
    expect(page.get_by_text("Task updated.", exact=True)).to_be_visible()
    expect(titles(page)).to_have_text(["Bravo", "Charlie", "Alpha"])
    lb.open_more_actions(row(page, "Charlie"))
    for control in (
        sort_control(page),
        page.get_by_label("Task status", exact=True),
        page.get_by_role("button", name="New task", exact=True),
        row(page, "Charlie").get_by_role("button", name="Start task", exact=True),
    ):
        expect(control).to_be_enabled()


@pytest.mark.parametrize(
    "login_browser_context", [mobile.MOBILE["360"], mobile.MOBILE["414"]], ids=["360", "414"]
)
def test_sort_controls_fit_phones_and_work_by_keyboard(login_browser, login_browser_context):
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
        "Phone sort",
        task("Phone chore with a long synthetic title " + "x" * 120, "2027-01-02"),
        task("Earlier phone chore", "2027-01-01", "high"),
    )
    lb.open_work_tools(page)
    sort = sort_control(page)
    sort.focus()
    with page.expect_request("**/work-page/sorted?*") as sent:
        page.keyboard.press("ArrowDown")
    assert query_of(sent.value)["sort"] == ["due"]
    expect(sort).to_have_value("due")
    expect(sort).to_be_focused()
    expect(titles(page).first).to_have_text("Earlier phone chore")
    expect(page.locator("#work-status")).to_have_text(BY_DUE)
    page.get_by_label("Task status", exact=True).select_option("unfinished")
    expect(titles(page)).to_have_count(2)
    mobile.check(page, "sorted work items", width)
    assert csp == []
