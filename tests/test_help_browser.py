"""The Help link opens the friend guide in a new tab, readable on phones (0107a)."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_feedback_browser import watch_csp

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def assert_tap_size(link):
    box = link.bounding_box()
    assert box and box["width"] >= 43.5 and box["height"] >= 43.5, box


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_help_link_opens_the_guide_in_a_new_tab(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    lb.open_workspace(page, origin, provider)
    help_link = page.get_by_role("link", name="Help (opens in a new tab)", exact=True)
    expect(help_link).to_be_visible()
    mobile.check(page, "header with help", width)
    # The shared tap-target check covers buttons and fields, not links (#118 audit).
    assert_tap_size(help_link)
    with context.expect_page() as opened:
        help_link.click()
    guide = opened.value
    csp = watch_csp(guide)
    guide.wait_for_load_state()
    expect(guide).to_have_title("Help · FlowPilot")
    expect(guide.get_by_role("heading", name="FlowPilot help", level=1)).to_be_visible()
    expect(guide.get_by_text("FlowPilot keeps no backups.", exact=True)).to_be_visible()
    # The opener keeps its signed-in page; the guide has no way to reach it.
    assert guide.evaluate("() => window.opener") is None
    mobile.check(guide, "help page", width)
    assert_tap_size(guide.get_by_role("link", name="Open FlowPilot", exact=True))
    assert csp == []
    guide.get_by_role("link", name="Open FlowPilot", exact=True).click()
    expect(guide).to_have_url(origin + "/api/v2/workspace")
