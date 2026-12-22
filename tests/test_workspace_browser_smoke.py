"""The core signed-in workflow on each browser engine (0075)."""

import os

import pytest
import test_login_browser as lb
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

ENGINES = (
    ("firefox", "webkit") if os.environ.get("FLOWPILOT_ALT_BROWSER_SMOKE") == "1" else ("chromium",)
)


@pytest.mark.parametrize("login_browser_engine", ENGINES)
def test_signed_in_task_persists_and_theme_follows_browser(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.emulate_media(color_scheme="dark")
    lb.open_workspace(page, origin, provider)
    workspace_id = lb.create_workspace_in_browser(page, origin, "Synthetic browser workspace")
    root = page.locator("html")
    expect(root).to_have_css("background-color", "rgb(27, 58, 50)")

    title = "Prepare the synthetic agenda"
    page.get_by_role("button", name="New task", exact=True).click()
    page.get_by_label("Task title", exact=True).fill(title)
    work_url = f"{origin}/api/v2/workspaces/{workspace_id}/work"
    with page.expect_response(
        lambda response: response.url == work_url and response.request.method == "POST"
    ) as creation:
        page.get_by_role("button", name="Create task", exact=True).click()
    assert creation.value.status == 201
    task = page.get_by_text(title, exact=True)
    expect(task).to_be_visible()
    page.reload()
    expect(task).to_be_visible()
    expect(root).to_have_css("background-color", "rgb(27, 58, 50)")

    page.emulate_media(color_scheme="light")
    expect(root).to_have_css("background-color", "rgb(184, 213, 200)")


@pytest.mark.parametrize("login_browser_engine", ENGINES)
def test_stale_task_edit_recovers_by_keyboard(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Synthetic recovery workspace")
    path = f"/api/v2/workspaces/{workspace}/work"
    task = api(page, path, {"item": {"kind": "task", "title": "Original task"}})
    page.reload()
    lb.open_more_actions(page.locator("#work-items > li").filter(has_text="Original task"))
    page.get_by_role("button", name="Edit task", exact=True).click()
    title = page.get_by_label("Task title", exact=True)
    title.fill("Local draft")
    edit_path = path + f"/{task['id']}/task-details"
    api(
        page,
        edit_path,
        {
            "expected_version": task["version"],
            "details": {"title": "Revised task", "description": None, "due_date": None},
        },
        method="PATCH",
    )
    save = page.get_by_role("button", name="Save changes", exact=True)
    save.focus()
    with page.expect_response(origin + edit_path) as stale:
        page.keyboard.press("Enter")
    assert stale.value.status == 409
    expect(title).to_have_value("Local draft")
    expect(save).to_be_disabled()
    expect(page.get_by_role("button", name="Cancel", exact=True)).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("button", name="Retry work list", exact=True)).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", name="Work items", exact=True)).to_be_focused()
    expect(page.get_by_text("Revised task", exact=True)).to_be_visible()


@pytest.mark.parametrize("login_browser_engine", ENGINES)
def test_task_form_opens_after_reload(login_browser):
    """Waiting for the list after a reload must not crash Firefox before 163 (FP-090)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Synthetic reload workspace")
    page.reload()
    lb.wait_for_workspace_list(page)
    page.get_by_role("button", name="New task", exact=True).click()
    title = page.get_by_label("Task title", exact=True)
    title.fill("Prepare the synthetic agenda")
    expect(title).to_have_value("Prepare the synthetic agenda")
