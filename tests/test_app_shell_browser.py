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


def test_the_open_view_is_a_tab_in_the_strip_color(login_browser):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Accent workspace")
    # Colors change over 150 ms, which would make the reads below race the switch.
    page.emulate_media(reduced_motion="reduce")
    read = """() => {
        const css = (s, p) => getComputedStyle(document.querySelector(s))[p];
        const tab = name => ({
            icon: css("#show-" + name + " .icon", "color"),
            text: css("#show-" + name, "color"),
            fill: css("#show-" + name, "backgroundColor"),
        });
        return {
            work: tab("work"), today: tab("today"), notes: tab("notes"),
            strip: css("#task-editor", "backgroundColor"),
            ink: css("#task-editor", "color"),
            // The tab runs into the board, so nothing separates it from the page it opens.
            gap: document.querySelector("#show-work").getBoundingClientRect().right
                - document.querySelector(".app-content").getBoundingClientRect().left,
        };
    }"""
    before = page.evaluate(read)
    open_tab = {"icon": before["ink"], "text": before["ink"], "fill": before["strip"]}
    assert before["work"] == open_tab
    assert abs(before["gap"]) < 1
    assert before["today"] == before["notes"]
    assert before["today"]["fill"] != open_tab["fill"]
    assert before["today"]["icon"] != open_tab["icon"]
    mobile.view(page, "Today")
    # The pointer is still on the tab it opened, which must look open all the same.
    assert page.evaluate("document.querySelector('#show-today').matches(':hover')")
    assert page.evaluate(read)["today"] == open_tab
    page.mouse.move(700, 850)
    after = page.evaluate(read)
    assert after["today"] == open_tab
    assert after["work"] == before["today"]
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


def test_rail_search_and_project_switch_preserve_workspace_boundaries(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    first = lb.create_workspace_in_browser(page, origin, "Design")
    lb.seed_browser_work(page, first, ["Prepare brief", "Book room"])
    page.reload()
    expect(page.locator("#work-items > li")).to_have_count(2)
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.fonts.check('500 14px Archivo')")
    assert box(page, "#app-sidebar")["width"] == 240
    page.get_by_role("button", name="Collapse sidebar").click()
    expect(page.locator("#app-sidebar")).to_be_hidden()
    page.keyboard.press("Control+k")
    query = page.get_by_role("searchbox", name="Task or event title")
    expect(query).to_be_focused()
    query.fill("brief")
    query.press("Escape")
    expect(page.locator("#quick-search")).to_be_hidden()
    expect(page.locator("#work-items > li")).to_have_count(2)
    page.locator("#toolbar-search").click()
    query.fill("brief")
    query.press("Enter")
    expect(page.locator("#work-items > li")).to_have_count(1)
    expect(page.locator("#work-items")).to_contain_text("Prepare brief")
    page.get_by_role("button", name="Clear filters", exact=True).click()
    expect(page.locator("#work-items > li")).to_have_count(2)
    page.get_by_role("button", name="Expand sidebar").click()
    page.locator("#project-tools summary").click()
    page.locator("#project-name").fill("Launch <i>plan</i>")
    page.locator("#save-project").click()
    project = page.locator("#project-destinations button")
    expect(project).to_have_text("Launch <i>plan</i>")
    expect(project.locator("i")).to_have_count(0)
    view = page.locator("#work-view")
    view.select_option("events")
    expect(page.locator("#work-items > li")).to_have_count(0)
    page.reload()
    expect(view).to_have_value("events")
    expect(project).to_be_visible()
    mobile.view(page, "Calendar")
    expect(page.locator("#schedule-month")).to_be_visible()
    page.reload()
    expect(page.locator("#schedule-month")).to_be_visible()
    expect(project).to_be_visible()
    mobile.view(page, "Notes")
    project.click()
    expect(page.locator("#work-heading")).to_be_visible()
    expect(project).to_have_attribute("aria-current", "page")
    lb.create_workspace_in_browser(page, origin, "Other team")
    expect(project).to_have_count(0)
    expect(page.locator("#scope-bar")).to_be_hidden()
    expect(page.locator("#current-space")).to_have_text("Other team")


def test_tablet_settings_and_rail_restore_after_resize(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.set_viewport_size({"width": 768, "height": 800})
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Tablet")
    lb.open_settings(page)
    expect(page.get_by_role("heading", name="Personal preferences")).to_be_visible()
    expect(page.get_by_role("heading", name="Workspace administration")).to_be_visible()
    page.locator("#close-settings").press("Escape")
    expect(page.locator("#sidebar-settings > summary")).to_be_focused()
    page.locator("#toggle-rail").click()
    page.set_viewport_size({"width": 360, "height": 740})
    lb.open_navigation(page)
    expect(page.locator("#sign-out")).to_be_visible()
    mobile.view(page, "Calendar")
    expect(page.locator("#schedule-month")).to_be_visible()
    page.set_viewport_size({"width": 768, "height": 800})
    expect(page.locator("#app-sidebar")).to_be_hidden()
    page.locator("#toggle-rail").click()
    expect(page.locator("#show-calendar")).to_have_attribute("aria-pressed", "true")
    mobile.assert_no_overflow(page, "tablet", 768)
