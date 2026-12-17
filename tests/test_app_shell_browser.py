"""Workspace navigation stays visible on desktop and collapses behind Menu on phones."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout

VIEWS = ("Today", "Work items", "Calendar", "Private inbox", "Notes", "Workspace access")
WIDE = {"viewport": {"width": 1280, "height": 900}}


@pytest.fixture
def login_browser_context():
    return WIDE


def box(page, selector):
    return page.locator(selector).bounding_box()


def today_summary_boxes(page):
    return page.locator(".today-support > section").evaluate_all(
        "(sections) => sections.map(section => section.getBoundingClientRect().toJSON())"
    )


def test_wide_screens_put_the_switcher_and_views_beside_the_workspace(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    expect(page.get_by_role("navigation", name="Workspace views")).to_be_hidden()
    expect(page.locator("#workspace-menu")).to_be_hidden()
    expect(page.locator("#invitation-tools > summary")).to_be_visible()
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_hidden()

    lb.create_workspace_in_browser(page, origin, "Shell workspace")
    nav = page.get_by_role("navigation", name="Workspace views")
    expect(nav).to_be_visible()
    expect(page.locator("#workspace-menu")).to_be_hidden()
    picker = box(page, "#workspace-select")
    nav_box, work = box(page, "#workspace-views"), box(page, "#work-panel")
    assert picker["y"] + picker["height"] <= nav_box["y"]
    assert work["x"] >= nav_box["x"] + nav_box["width"]
    buttons = [nav.get_by_role("button", name=name, exact=True).bounding_box() for name in VIEWS]
    assert len({bounds["x"] for bounds in buttons}) == 1
    top_edges = [bounds["y"] for bounds in buttons]
    assert top_edges == sorted(top_edges) and len(set(top_edges)) == len(VIEWS)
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
    events, reviews = today_summary_boxes(page)
    assert abs(events["y"] - reviews["y"]) < 1
    assert events["right"] <= reviews["x"]


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK, mobile.MOBILE["414"]],
    ids=["360", "360-dark", "414"],
)
def test_phones_use_a_single_workspace_menu(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    lb.open_workspace(page, origin, provider)
    expect(page.locator("#invitation-tools > summary")).to_be_visible()
    lb.create_workspace_in_browser(page, origin, "Phone shell")
    menu = page.locator("#workspace-menu")
    nav = page.get_by_role("navigation", name="Workspace views")
    picker = page.get_by_label("Workspace", exact=True)
    invitations = page.locator("#invitation-tools > summary")
    settings = page.locator("#sidebar-settings > summary")
    identity = page.locator("#signed-in-account")
    sign_out = page.get_by_role("button", name="Sign out", exact=True)
    expect(menu).to_be_visible()
    expect(menu).to_have_attribute("aria-expanded", "false")
    for control in (nav, picker, invitations, settings, identity, sign_out):
        expect(control).to_be_hidden()
    mobile.check(page, "app shell with menu closed", width)

    menu.press("Enter")
    expect(menu).to_have_attribute("aria-expanded", "true")
    for control in (nav, picker, invitations, settings, identity, sign_out):
        expect(control).to_be_visible()
    mobile.check(page, "app shell with menu open", width)
    nav.get_by_role("button", name="Today", exact=True).press("Escape")
    expect(menu).to_have_attribute("aria-expanded", "false")
    expect(menu).to_be_focused()
    expect(nav).to_be_hidden()

    menu.press("Space")
    expect(menu).to_have_attribute("aria-expanded", "true")
    nav.get_by_role("button", name="Today", exact=True).click()
    expect(menu).to_have_attribute("aria-expanded", "false")
    expect(nav).to_be_hidden()
    expect(page.locator("#work-heading")).to_be_focused()
    assert box(page, "#work-heading")["y"] < login_browser_context["viewport"]["height"]
    events, reviews = today_summary_boxes(page)
    assert abs(events["x"] - reviews["x"]) < 1
    assert events["bottom"] <= reviews["y"]


def test_workspace_actions_and_applied_filters(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    first = lb.create_workspace_in_browser(page, origin, "First")
    form = page.locator("#create-workspace")
    expect(form).to_be_hidden()
    toggle = page.locator("#new-workspace")
    toggle.press("Enter")
    name = page.get_by_label("Workspace name", exact=True)
    expect(name).to_be_focused()
    name.fill("Discard this")
    toggle.press("Space")
    expect(form).to_be_hidden()
    toggle.click()
    expect(name).to_have_value("")
    lb.create_workspace_in_browser(page, origin, "Second")
    expect(form).to_be_hidden()
    page.get_by_label("Workspace", exact=True).select_option(first)
    expect(page.locator("#create-status")).to_be_empty()

    tools = page.locator("#work-tools > summary")
    summary = page.locator("#filter-summary")
    priority = page.get_by_label("Priority filter", exact=True)
    expect(priority).to_be_hidden()
    expect(tools).to_have_accessible_name("Filters & search")
    expect(summary).to_be_hidden()
    tools.press("Enter")
    expect(summary).to_contain_text("Unfinished")
    priority.select_option("high")
    expect(summary).to_contain_text("High priority")
    tools.press("Space")
    expect(priority).to_be_hidden()
    tools.click()
    expect(priority).to_have_value("high")
    expect(summary).to_contain_text("High priority")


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
