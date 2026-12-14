"""The Flight Deck app shell: sidebar on wide screens, stacked on phones (0109a)."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout

VIEWS = ("Today", "Work items", "Private inbox", "Notes", "Workspace access", "Your data")
WIDE = {"viewport": {"width": 1280, "height": 900}}


@pytest.fixture
def login_browser_context():
    return WIDE


def box(page, selector):
    return page.locator(selector).bounding_box()


def test_wide_screens_put_the_switcher_and_views_in_a_sidebar(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    # First run: one centered column and no views.
    expect(page.get_by_role("navigation", name="Workspace views")).to_be_hidden()
    choose = box(page, ".app-sidebar > section")
    invitations = box(page, "#invitations-panel")
    assert abs(choose["x"] - invitations["x"]) < 1
    assert choose["width"] > 600

    lb.create_workspace_in_browser(page, origin, "Shell workspace")
    nav = page.get_by_role("navigation", name="Workspace views")
    expect(nav).to_be_visible()
    nav_box, work = box(page, "#workspace-views"), box(page, "#work-panel")
    assert nav_box["x"] + nav_box["width"] <= work["x"]
    assert box(page, ".app-sidebar > section")["width"] < 320
    # The views stack vertically in the sidebar, in their original order.
    tops = [nav.get_by_role("button", name=v, exact=True).bounding_box()["y"] for v in VIEWS]
    assert tops == sorted(tops) and len(set(tops)) == len(VIEWS)
    for name in VIEWS:
        expect(nav.get_by_role("button", name=name, exact=True)).to_have_text(name)
    icons = page.locator("#workspace-views svg")
    expect(icons).to_have_count(len(VIEWS))
    for index in range(len(VIEWS)):
        expect(icons.nth(index)).to_have_attribute("aria-hidden", "true")


def test_the_pressed_view_shows_its_icon_and_the_panel_takes_its_accent(login_browser):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Accent workspace")
    read = """() => {
        const css = (s, p) => getComputedStyle(document.querySelector(s))[p];
        return {
            pressedIcon: css("#show-work .icon", "color"),
            pressedText: css("#show-work", "color"),
            idleIcon: css("#show-notes .icon", "color"),
            workTop: css("#work-panel", "borderTopColor"),
            todayIcon: css("#show-today .icon", "color"),
        };
    }"""
    before = page.evaluate(read)
    assert before["pressedIcon"] == before["pressedText"]
    assert before["idleIcon"] != before["pressedIcon"]
    mobile.view(page, "Today")
    after = page.evaluate(read)
    assert after["workTop"] == before["todayIcon"] != before["workTop"]


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK, mobile.MOBILE["414"]],
    ids=["360", "360-dark", "414"],
)
def test_phones_stack_the_shell_in_one_column(login_browser, login_browser_context):
    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Phone shell")
    nav, work = box(page, "#workspace-views"), box(page, "#work-panel")
    assert nav["y"] + nav["height"] <= work["y"]
    mobile.check(page, "app shell", width)


def test_reduced_motion_turns_transitions_off(login_browser):
    page, _, origin, provider, _, _ = login_browser
    page.emulate_media(reduced_motion="reduce")
    lb.open_workspace(page, origin, provider)
    duration = page.evaluate(
        "() => getComputedStyle(document.querySelector('#create-workspace button')).transitionDuration"
    )
    assert duration == "0s"
    page.emulate_media(reduced_motion="no-preference")
    duration = page.evaluate(
        "() => getComputedStyle(document.querySelector('#create-workspace button')).transitionDuration"
    )
    assert duration != "0s"
