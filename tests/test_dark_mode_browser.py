"""The workspace follows the device's color scheme in Chromium (0072)."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

DARK = {
    "bg": "rgb(18, 17, 28)",
    "surface": "rgb(28, 26, 43)",
    "sidebar": "rgb(37, 35, 56)",
    "text": "rgb(236, 233, 248)",
    "header": "rgb(27, 21, 64)",
    "note": "rgb(58, 49, 21)",
    "popup": "rgb(38, 33, 67)",
}
LIGHT = {
    "bg": "rgb(246, 245, 251)",
    "surface": "rgb(255, 255, 255)",
    "sidebar": "rgb(240, 238, 250)",
    "text": "rgb(29, 26, 51)",
    "header": "rgb(35, 26, 79)",
    "note": "rgb(255, 244, 199)",
    "popup": "rgb(239, 234, 254)",
}


def colors(page):
    return page.evaluate(
        """() => {
            const css = (selector, property) =>
                getComputedStyle(document.querySelector(selector))[property];
            return {
                scheme: css(":root", "colorScheme"),
                bg: css(":root", "backgroundColor"),
                text: css(":root", "color"),
                header: css("header", "backgroundColor"),
                // 0109a: panels use the surface; the sidebar switcher card uses surface-2.
                surface: css("#notes-panel", "backgroundColor"),
                sidebar: css(".app-sidebar > section", "backgroundColor"),
                note: css("#notes-items li", "backgroundColor"),
                popup: css("#reminder-popup", "backgroundColor"),
            };
        }"""
    )


def test_workspace_follows_the_device_color_scheme(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = []
    page.on(
        "console", lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None
    )
    page.emulate_media(color_scheme="dark")
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Dark workspace")
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Due in the dark"], due_date=day)

    mobile.view(page, "Notes")
    page.get_by_role("button", name="New note", exact=True).click()
    page.get_by_role("textbox", name="Note text").fill("Night note")
    page.get_by_role("button", name="Save note", exact=True).click()
    page.locator("#notes-items").get_by_text("Night note", exact=True).wait_for()

    popup = page.get_by_role("complementary", name="Reminders")
    page.get_by_role("button", name="In-app reminders").click()
    expect(popup.get_by_text("Due in the dark", exact=True)).to_be_visible()

    assert colors(page) == {"scheme": "light dark", **DARK}
    mobile.run_axe(page, "dark notes and reminders")

    # Keyboard focus in the header keeps its white ring on the dark header.
    sign_out = page.get_by_role("button", name="Sign out", exact=True)
    mobile.tab_to(page, sign_out, reverse=True)
    outline = page.evaluate("(e) => getComputedStyle(e).outlineColor", sign_out.element_handle())
    assert outline == "rgb(255, 255, 255)"

    # The page switches back without a reload when the device setting changes.
    page.emulate_media(color_scheme="light")
    assert colors(page) == {"scheme": "light dark", **LIGHT}
    mobile.run_axe(page, "light notes and reminders")
    assert csp == []
