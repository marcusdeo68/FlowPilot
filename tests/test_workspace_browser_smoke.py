"""The core signed-in workflow on each browser engine (0075)."""

import os

import pytest
import test_login_browser as lb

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
    expect(root).to_have_css("background-color", "rgb(17, 26, 23)")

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
    expect(root).to_have_css("background-color", "rgb(17, 26, 23)")

    page.emulate_media(color_scheme="light")
    expect(root).to_have_css("background-color", "rgb(243, 246, 244)")
