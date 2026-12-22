"""Recurring tasks in Chromium: editor rules, completion, released controls, sharing, phones."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def open_editor(page, origin, provider):
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Repeat workspace")
    page.get_by_role("button", name="New task", exact=True).click()
    page.locator("#task-options summary").click()
    return workspace


def test_collapsed_options_preserve_choices_and_reveal_invalid_intervals(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Quick entry")
    new_task = page.get_by_role("button", name="New task", exact=True)
    new_task.click()
    summary = page.locator("#task-options summary")
    interval = page.locator("#task-repeat-interval")
    expect(interval).to_be_hidden()
    page.locator("#task-title").fill("Plan the next meeting")
    page.locator("#task-due-date").fill("2030-02-10")
    summary.press("Enter")
    page.locator("#task-repeat").select_option("weekly")
    interval.fill("100")
    summary.press("Space")
    page.locator("#save-task").click()
    expect(interval).to_be_focused()
    interval.fill("2")
    summary.press("Space")
    expect(summary).to_contain_text("Repeats every 2 weeks")
    page.locator("#save-task").click()
    expect(page.locator("#work-items")).to_contain_text("Repeats every 2 weeks")
    new_task.click()
    expect(interval).to_be_hidden()
    expect(page.locator("#task-options-summary")).to_be_empty()


def test_repeating_task_completes_into_next_occurrence(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = open_editor(page, origin, provider)
    repeat = page.get_by_label("Repeat", exact=True)
    every = page.get_by_label("Every", exact=True)
    due = page.get_by_label("Due date", exact=True)
    # Repeat needs a due date; clearing the date clears and disables the rule.
    expect(repeat).to_be_disabled()
    expect(every).to_be_disabled()
    page.get_by_label("Task title", exact=True).fill("Pay synthetic rent")
    due.fill("2026-01-31")
    expect(repeat).to_be_enabled()
    expect(every).to_be_disabled()
    repeat.select_option("monthly")
    expect(every).to_be_enabled()
    due.fill("")
    expect(repeat).to_be_disabled()
    expect(repeat).to_have_value("")
    due.fill("2026-01-31")
    repeat.select_option("monthly")
    with page.expect_response(lambda r: r.url.endswith("/work")) as created:
        page.get_by_role("button", name="Create task", exact=True).click()
    assert created.value.status == 201
    task = created.value.json()
    assert task["repeat"] == {"unit": "monthly", "interval": 1}
    for step in ("Check balance", "Transfer"):
        task = api(
            page,
            f"/api/v2/workspaces/{workspace}/work/{task['id']}/checklist",
            {"expected_version": task["version"], "text": step},
        )["task"]
    page.reload()
    row = page.locator("#work-items > li").filter(has_text="Pay synthetic rent")
    expect(row).to_contain_text("Repeats monthly")
    expect(row).to_contain_text("Checklist 0/2")

    lb.open_more_actions(row)
    row.get_by_role("button", name="Start task", exact=True).click()
    expect(row.get_by_role("button", name="Complete task", exact=True)).to_be_enabled()
    # Open the checklist so its module holds a panel for the row being replaced.
    row.locator(".checklist-actions > button").click()
    row.get_by_role("checkbox", name="Transfer").check()
    expect(row.locator(".checklist-actions > button")).to_have_text("Checklist 1/2")
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as done:
        row.get_by_role("button", name="Complete task", exact=True).click()
    assert done.value.status == 200
    expect(
        page.get_by_text(
            "Completed: Pay synthetic rent. The next one is due 2026-02-28.", exact=True
        )
    ).to_be_visible()
    nxt = page.locator("#work-items > li").filter(has_text="Due 2026-02-28")
    expect(nxt).to_contain_text("Repeats monthly")
    expect(nxt).to_contain_text("Checklist 0/2")
    expect(nxt).to_contain_text("open")

    # Nothing stays disabled after the reload: list, row and checklist controls work.
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_enabled()
    lb.open_more_actions(nxt)
    for name in ("Edit task", "Start task", "Cancel task", "Share with workspace"):
        expect(nxt.get_by_role("button", name=name, exact=True)).to_be_enabled()
    toggle = nxt.locator(".checklist-actions > button")
    expect(toggle).to_be_enabled()
    toggle.click()
    first = nxt.get_by_role("checkbox", name="Check balance")
    expect(first).to_be_enabled()
    expect(first).not_to_be_checked()
    expect(nxt.get_by_label("New step", exact=True)).to_be_enabled()
    with page.expect_response(lambda r: r.url.endswith("/check")) as checked:
        first.check()
    assert checked.value.status == 200
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as started:
        nxt.get_by_role("button", name="Start task", exact=True).click()
    assert started.value.status == 200

    # Editing a repeating task loads its rule; stopping it sends repeat: null.
    later = page.locator("#work-items > li").filter(has_text="Due 2026-02-28")
    later.get_by_role("button", name="Edit task", exact=True).click()
    expect(repeat).to_have_value("monthly")
    expect(every).to_have_value("1")
    every.fill("2")
    with page.expect_response(lambda r: r.url.endswith("/task-details")) as edited:
        page.get_by_role("button", name="Save changes", exact=True).click()
    assert edited.value.status == 200
    assert edited.value.request.post_data_json["details"]["repeat"] == {
        "unit": "monthly",
        "interval": 2,
    }
    expect(later).to_contain_text("Repeats every 2 months")
    lb.open_more_actions(later)
    later.get_by_role("button", name="Edit task", exact=True).click()
    due.fill("")
    with page.expect_response(lambda r: r.url.endswith("/task-details")) as stopped:
        page.get_by_role("button", name="Save changes", exact=True).click()
    assert stopped.value.status == 200
    assert stopped.value.request.post_data_json["details"]["repeat"] is None
    assert stopped.value.json()["repeat"] is None

    # A finished task cannot start a new rule; the editor says so without a request.
    # Finished tasks are listed under Any status, not the default (0105a).
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("")
    finished = page.locator("#work-items > li").filter(has_text="Due 2026-01-31")
    expect(finished).to_contain_text("completed")
    lb.open_more_actions(finished)
    finished.get_by_role("button", name="Edit task", exact=True).click()
    repeat.select_option("daily")
    page.get_by_role("button", name="Save changes", exact=True).click()
    expect(
        page.get_by_text(
            "A finished task cannot start repeating. Choose Does not repeat.", exact=True
        )
    ).to_be_visible()


def test_share_review_shows_the_rule(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Repeat sharing")
    api(
        page,
        f"/api/v2/workspaces/{workspace}/work",
        {
            "item": {"kind": "task", "title": "Weekly review", "due_date": "2026-03-02"},
            "repeat": {"unit": "weekly", "interval": 2},
        },
    )
    page.reload()
    row = page.locator("#work-items > li").filter(has_text="Weekly review")
    expect(row).to_contain_text("Repeats every 2 weeks")
    lb.open_more_actions(row)
    row.get_by_role("button", name="Share with workspace", exact=True).click()
    fields = page.locator("#share-fields")
    expect(fields).to_contain_text("Repeats")
    expect(fields).to_contain_text("every 2 weeks")


@pytest.mark.parametrize(
    "login_browser_context", [mobile.MOBILE["360"], mobile.MOBILE["414"]], ids=["360", "414"]
)
def test_repeat_editor_fits_phones_and_passes_axe(login_browser, login_browser_context):
    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    csp = []
    page.on(
        "console",
        lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None,
    )
    open_editor(page, origin, provider)
    page.get_by_label("Task title", exact=True).fill("Phone repeat task")
    page.get_by_label("Due date", exact=True).fill("2026-01-31")
    page.get_by_label("Repeat", exact=True).select_option("weekly")
    mobile.check(page, "repeat editor", width)
    assert csp == []
