"""Browser-local workspace palettes work independently of the device scheme."""

import re

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_dark_mode import contrast
from test_feedback_browser import watch_csp

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

STORAGE_KEY = "flowpilot.appearance.palette"
PALETTES = ["rose-mint", "coastal", "lavender", "sand"]


def open_palette_setting(page):
    lb.open_settings(page)
    return page.locator("#sidebar-settings").get_by_role(
        "combobox", name="Color scheme", exact=True
    )


def selected_palette(page):
    return page.locator("html").get_attribute("data-palette")


def stored_palette(page):
    return page.evaluate("key => localStorage.getItem(key)", STORAGE_KEY)


def background(page):
    return page.evaluate("getComputedStyle(document.documentElement).backgroundColor")


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_palette_applies_in_both_device_schemes_and_persists(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = watch_csp(page)
    page.emulate_media(color_scheme="light")
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Palette workspace")
    palette = open_palette_setting(page)
    expect(palette).to_have_attribute("id", "workspace-palette")
    assert palette.evaluate("element => element.tagName") == "SELECT"
    assert (
        palette.locator("option").evaluate_all("options => options.map(o => o.value)") == PALETTES
    )
    expect(palette).to_have_value("rose-mint")
    assert selected_palette(page) is None
    assert stored_palette(page) is None
    light_default = background(page)
    page.emulate_media(color_scheme="dark")
    dark_default = background(page)
    assert dark_default != light_default
    page.emulate_media(color_scheme="light")

    light_backgrounds = {light_default}
    dark_backgrounds = {dark_default}
    mobile.tab_to(page, palette)
    page.keyboard.press("ArrowDown")
    expect(palette).to_have_value("coastal")
    for name in PALETTES[1:]:
        if name != "coastal":
            palette.select_option(name)
        assert selected_palette(page) == name
        assert stored_palette(page) == name
        light_background = background(page)
        light_backgrounds.add(light_background)
        mobile.check(page, f"{name} settings in light mode", 360)

        page.emulate_media(color_scheme="dark")
        dark_background = background(page)
        assert dark_background != light_background
        assert selected_palette(page) == name
        assert stored_palette(page) == name
        dark_backgrounds.add(dark_background)
        mobile.check(page, f"{name} settings in dark mode", 360)
        page.emulate_media(color_scheme="light")

    assert len(light_backgrounds) == len(dark_backgrounds) == len(PALETTES)
    sand = background(page)
    page.reload()
    lb.wait_for_workspace_list(page)
    palette = open_palette_setting(page)
    expect(palette).to_have_value("sand")
    assert selected_palette(page) == stored_palette(page) == "sand"
    assert background(page) == sand

    palette.select_option("rose-mint")
    assert selected_palette(page) is None
    assert stored_palette(page) is None
    assert background(page) == light_default
    page.reload()
    lb.wait_for_workspace_list(page)
    expect(open_palette_setting(page)).to_have_value("rose-mint")
    assert selected_palette(page) is None
    assert csp == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_open_rows_stay_readable_in_every_palette(login_browser, scheme):
    """Overdue, high-priority and blocked text on the open row, the filters button and
    the selected inbox item."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.emulate_media(color_scheme=scheme)
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Readable rows")
    lb.seed_browser_work(page, workspace, ["Late task"], due_date="2026-01-02", priority="high")
    page.get_by_role("button", name="Private inbox", exact=True).click()
    lb.capture_source_in_browser(page, "readable", "Readable source", "Bring the forms")
    page.get_by_role("button", name="Readable source", exact=True).click()

    def check_all(state, selector):
        for name in PALETTES:
            page.evaluate("name => { document.documentElement.dataset.palette = name; }", name)
            # The state under test must be on screen, or the check proves nothing.
            expect(page.locator(selector).first).to_be_visible()
            mobile.run_axe(page, f"{state}, {name} {scheme}")

    check_all("selected source", "#source-items li:has([aria-current])")
    page.get_by_role("button", name="Work items", exact=True).click()
    row = page.locator("#work-items > li").filter(has_text="Late task")
    for action, status in (("Start task", "active"), ("Block task", "blocked")):
        lb.open_more_actions(row)
        row.get_by_role("button", name=action, exact=True).click()
        expect(row).to_have_attribute("data-status", status)
    lb.open_entry(row)
    check_all("open row", "#work-items > li:has(.work-entry[open])")
    lb.open_work_tools(page)
    # axe skips this button because its label is visually hidden, so compare its colors.
    for name in PALETTES:
        page.evaluate("name => { document.documentElement.dataset.palette = name; }", name)
        colors = page.locator("#work-tools[open] > summary").evaluate(
            "e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]"
        )
        text, fill = (
            "#" + "".join(f"{int(part):02x}" for part in re.findall(r"\d+", color)[:3])
            for color in colors
        )
        assert contrast(text, fill) >= 4.5, f"open filters, {name} {scheme}: {text} on {fill}"


def test_unknown_stored_palette_falls_back_to_default(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Invalid palette workspace")
    default = background(page)
    page.evaluate("key => localStorage.setItem(key, '__proto__')", STORAGE_KEY)
    page.reload()
    lb.wait_for_workspace_list(page)
    palette = open_palette_setting(page)
    expect(palette).to_have_value("rose-mint")
    assert selected_palette(page) is None
    assert background(page) == default

    palette.select_option("lavender")
    assert selected_palette(page) == stored_palette(page) == "lavender"


def test_palette_still_switches_when_storage_is_temporarily_unavailable(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(
        """(() => {
            if (location.pathname !== '/api/v2/workspace') return;
            const storage = window.localStorage;
            Object.defineProperty(window, 'localStorage', {
                configurable: true,
                get() { throw new DOMException('Storage is blocked', 'SecurityError'); }
            });
            window.restoreStorage = () => Object.defineProperty(window, 'localStorage', {
                value: storage, configurable: true
            });
        })();"""
    )
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Blocked storage workspace")
    palette = open_palette_setting(page)
    expect(palette).to_have_value("rose-mint")
    assert selected_palette(page) is None

    palette.select_option("coastal")
    assert selected_palette(page) == "coastal"
    palette.select_option("rose-mint")
    assert selected_palette(page) is None

    page.evaluate("restoreStorage()")
    assert stored_palette(page) is None
    palette.select_option("lavender")
    assert selected_palette(page) == stored_palette(page) == "lavender"
    assert errors == []


def test_workspace_loads_without_chooser_in_a_cached_shell(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = watch_csp(page)
    errors = []
    interceptions = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def serve_previous_shell(route):
        response = route.fetch()
        shell, count = re.subn(
            r'<div class="appearance-setting" hidden>.*?</div>',
            "",
            response.text(),
            flags=re.DOTALL,
        )
        assert count == 1
        interceptions.append(count)
        route.fulfill(response=response, body=shell)

    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Cached shell")
    page.route(origin + "/api/v2/workspace", serve_previous_shell)
    page.reload()
    expect(page.get_by_role("heading", name="Work items", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="New task", exact=True)).to_be_enabled()
    assert interceptions == [1]
    expect(page.locator("#workspace-palette")).to_have_count(0)
    assert errors == csp == []
