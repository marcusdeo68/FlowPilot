"""Work items lists unfinished work by default, and saved tasks never vanish silently
(0105a, FP-075)."""

import pytest
import test_login_browser as lb
from test_task_checklist_browser import api
from test_work_deletion_browser import event, make, row, setup_work, task

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

DEFAULT = "unfinished_work"


def complete(page, workspace, title):
    created = make(page, workspace, task(title), cancel=False)
    base = f"/api/v2/workspaces/{workspace}/work/{created['id']}/transitions"
    active = api(page, base, {"target": "active", "expected_version": created["version"]})
    return api(page, base, {"target": "completed", "expected_version": active["version"]})


def status_filter(page):
    return page.get_by_label("Task status", exact=True)


def test_default_lists_unfinished_tasks_and_events(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    queries = []
    page.on("request", lambda r: "/work-page" in r.url and queries.append(r.url))
    workspace, _ = setup_work(
        page,
        origin,
        provider,
        [
            (task("Synthetic open chore"), False),
            (task("Synthetic dropped chore"),),
            (event("Synthetic dinner"), False),
            (event("Synthetic canceled dinner"),),
        ],
        name="Unfinished default",
        any_status=False,
    )
    complete(page, workspace, "Synthetic done chore")
    page.reload()
    lb.wait_for_workspace_list(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    lb.open_work_tools(page)
    expect(status_filter(page)).to_have_value(DEFAULT)
    expect(row(page, "Synthetic open chore")).to_have_count(1)
    expect(row(page, "Synthetic dinner")).to_have_count(1)
    for gone in ("Synthetic dropped chore", "Synthetic canceled dinner", "Synthetic done chore"):
        expect(row(page, gone)).to_have_count(0)
    expect(page.get_by_role("button", name="New event", exact=True)).to_be_visible()
    assert any("task_status=" + DEFAULT in url for url in queries)

    status_filter(page).select_option("")
    for shown in (
        "Synthetic open chore",
        "Synthetic dropped chore",
        "Synthetic dinner",
        "Synthetic canceled dinner",
        "Synthetic done chore",
    ):
        expect(row(page, shown)).to_have_count(1)
    status_filter(page).select_option("completed")
    expect(row(page, "Synthetic done chore")).to_have_count(1)
    expect(page.locator("#work-items > li")).to_have_count(1)


def test_finishing_work_in_the_default_list_says_where_it_went(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup_work(
        page,
        origin,
        provider,
        [(task("Synthetic laundry"), False), (event("Synthetic recital"), False)],
        name="Finish hints",
        any_status=False,
    )
    laundry = row(page, "Synthetic laundry")
    lb.open_more_actions(laundry)
    laundry.get_by_role("button", name="Start task", exact=True).click()
    # Starting keeps the row in place under the default filter.
    expect(laundry).to_contain_text("active")
    laundry.get_by_role("button", name="Complete task", exact=True).click()
    expect(row(page, "Synthetic laundry")).to_have_count(0)
    expect(page.locator("#task-feedback")).to_contain_text(
        "To see it, choose Any status or Completed in Task status."
    )
    page.get_by_role("button", name="Undo completion", exact=True).click()
    expect(row(page, "Synthetic laundry")).to_have_count(1)

    page.once("dialog", lambda dialog: dialog.accept())
    lb.open_more_actions(row(page, "Synthetic recital"))
    row(page, "Synthetic recital").get_by_role("button", name="Cancel event").click()
    expect(row(page, "Synthetic recital")).to_have_count(0)
    expect(page.locator("#event-feedback")).to_have_text(
        "Event canceled. To see it, choose Any status in Task status."
    )


def test_only_finished_work_explains_the_empty_default(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup_work(
        page,
        origin,
        provider,
        [(task("Synthetic old chore"),)],
        name="Only finished",
        any_status=False,
    )
    expect(page.locator("#work-status")).to_have_text(
        "No unfinished work. Choose Any status in Task status to see completed and canceled items."
    )
    lb.open_work_tools(page)
    status_filter(page).select_option("canceled")
    expect(row(page, "Synthetic old chore")).to_have_count(1)
    lb.open_more_actions(row(page, "Synthetic old chore"))
    expect(
        row(page, "Synthetic old chore").get_by_role("button", name="Delete permanently…")
    ).to_be_visible()


def create_task(page, title, due=None, priority=None):
    from playwright.sync_api import expect

    page.get_by_role("button", name="New task", exact=True).click()
    page.get_by_label("Task title", exact=True).fill(title)
    if due is not None:
        page.get_by_label("Due date", exact=True).fill(due)
    if priority is not None:
        if page.locator("#task-options").get_attribute("open") is None:
            page.locator("#task-options summary").click()
        page.get_by_label("Task priority", exact=True).select_option(priority)
    page.get_by_role("button", name="Create task", exact=True).click()
    expect(page.locator("#task-feedback")).to_contain_text("Task created.")
    return page.locator("#task-feedback")


def test_today_new_task_is_due_today_or_explained(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup_work(page, origin, provider, [], name="Today tasks", any_status=False)
    page.get_by_role("button", name="Today", exact=True).click()
    today = page.evaluate(
        """() => { const d = new Date();
          return [d.getFullYear(), d.getMonth() + 1, d.getDate()]
            .map((v, i) => String(v).padStart(i ? 2 : 4, "0")).join("-"); }"""
    )
    page.get_by_role("button", name="New task", exact=True).click()
    expect(page.get_by_label("Due date", exact=True)).to_have_value(today)
    page.get_by_role("button", name="Cancel", exact=True).click()

    feedback = create_task(page, "Synthetic today errand")
    expect(feedback).to_have_text("Task created.")
    expect(row(page, "Synthetic today errand")).to_have_count(1)

    feedback = create_task(page, "Synthetic someday errand", due="")
    expect(feedback).to_have_text(
        "Task created. It has no due date, so Today doesn't list it. Find it in Work items."
    )
    expect(row(page, "Synthetic someday errand")).to_have_count(0)

    feedback = create_task(page, "Synthetic future errand", due="2099-01-02")
    expect(feedback).to_have_text(
        "Task created. It's due 2099-01-02, so Today lists it from that day. Find it in Work items."
    )
    expect(row(page, "Synthetic future errand")).to_have_count(0)


def test_filtered_work_views_explain_a_hidden_new_task(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup_work(page, origin, provider, [], name="Filter hints", any_status=False)
    lb.open_work_tools(page)
    page.get_by_label("Priority filter", exact=True).select_option("high")
    feedback = create_task(page, "Synthetic high errand")
    expect(feedback).to_have_text("Task created.")
    expect(row(page, "Synthetic high errand")).to_have_count(1)
    feedback = create_task(page, "Synthetic normal errand", priority="normal")
    expect(feedback).to_contain_text("It doesn't match the current filters or search.")
    expect(row(page, "Synthetic normal errand")).to_have_count(0)

    page.get_by_label("Work view", exact=True).select_option("due")
    feedback = create_task(page, "Synthetic undated errand")
    expect(feedback).to_have_text(
        "Task created. It has no due date, so Due tasks doesn't list it. Find it in All work."
    )


def test_sorted_empty_default_tells_a_new_workspace_from_finished_work(login_browser):
    """A sorted, empty Unfinished list probes like the unsorted one (#109 audit)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _ = setup_work(page, origin, provider, [], name="Sorted empty", any_status=False)
    lb.open_work_tools(page)
    sort = page.get_by_label("Sort by", exact=True)
    sort.select_option("due")
    expect(page.locator("#work-status")).to_have_text("No tasks yet.")
    make(page, workspace, task("Synthetic dropped errand"))
    sort.select_option("")
    sort.select_option("priority")
    expect(page.locator("#work-status")).to_have_text(
        "No unfinished tasks. Choose Any status in Task status to see finished ones."
    )


def test_failed_empty_list_probe_claims_nothing(login_browser):
    """A probe that fails for a reason other than access says only what is known."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser

    def probe(route):
        url = route.request.url
        if "limit=1" in url and "task_status" not in url:
            route.fulfill(status=503, json={"detail": "Synthetic outage"})
        else:
            route.continue_()

    page.route("**/work-page?*", probe)
    setup_work(page, origin, provider, [], name="Probe failure", any_status=False)
    expect(page.locator("#work-status")).to_have_text("No unfinished work.")


@pytest.mark.parametrize("status", [403, 404])
def test_denied_empty_list_probe_says_unavailable(login_browser, status):
    """A probe refused for access explains the Retry button it leaves (#109 audit)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser

    def probe(route):
        url = route.request.url
        if "limit=1" in url and "task_status" not in url:
            route.fulfill(status=status, json={"detail": "Synthetic denial"})
        else:
            route.continue_()

    page.route("**/work-page?*", probe)
    setup_work(page, origin, provider, [], name="Probe denied", any_status=False)
    expect(page.locator("#work-status")).to_have_text(
        "This work list is unavailable. Refresh your workspaces or retry."
    )
    expect(page.get_by_role("button", name="Retry work list", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_hidden()
