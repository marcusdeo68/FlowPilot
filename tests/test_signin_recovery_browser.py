"""Sign-in problems show a readable page with a way forward (0104, FP-074)."""

import pytest
import test_login_browser as lb

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def test_going_back_and_signing_in_again_explains_the_pending_sign_in(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.go_to_provider(page, provider)
    page.go_back()
    expect(page.get_by_role("heading", name="Sign in to FlowPilot", exact=True)).to_be_visible()
    with page.expect_response(origin + lb.LOGIN_PATH) as pending:
        page.get_by_role("button", name="Sign in", exact=True).click()
    assert pending.value.status == 409
    expect(page.get_by_role("heading", name="Sign-in already in progress")).to_be_visible()
    expect(page.get_by_text("wait up to 5 minutes", exact=False)).to_be_visible()
    assert "detail" not in page.content()
    page.get_by_role("link", name="Sign in again", exact=True).click()
    expect(page.get_by_role("heading", name="Sign in to FlowPilot", exact=True)).to_be_visible()


def test_signing_in_while_signed_in_offers_to_open_flowpilot(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    other = page.context.new_page()
    other.goto(origin + lb.LOGIN_PATH)
    with other.expect_response(origin + lb.LOGIN_PATH) as conflict:
        other.get_by_role("button", name="Sign in", exact=True).click()
    assert conflict.value.status == 409
    expect(other.get_by_role("heading", name="You're already signed in")).to_be_visible()
    other.get_by_role("link", name="Open FlowPilot", exact=True).click()
    other.wait_for_url(origin + "/api/v2/workspace")
    expect(other.get_by_role("heading", name="Workspaces", exact=True)).to_be_visible()
