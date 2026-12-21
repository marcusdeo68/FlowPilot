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
    "bg": "rgb(23, 27, 25)",
    "surface": "rgb(23, 27, 25)",
    "sidebar": "rgb(17, 21, 19)",
    "wash": "none",
    "cloud": False,
    "text": "rgb(230, 235, 233)",
    "header": "rgb(17, 21, 19)",
    "note": "rgb(33, 39, 35)",
    "popup": "rgb(33, 39, 35)",
}
LIGHT = {
    "bg": "rgb(255, 255, 255)",
    "surface": "rgb(255, 255, 255)",
    "sidebar": "rgb(247, 248, 247)",
    "wash": "none",
    "cloud": False,
    "text": "rgb(32, 40, 36)",
    "header": "rgb(247, 248, 247)",
    "note": "rgb(247, 248, 247)",
    "popup": "rgb(244, 246, 245)",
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
                // The rail is a neutral surface with no decorative gradient.
                surface: css("#notes-panel", "backgroundColor"),
                sidebar: css(".app-sidebar > section", "backgroundColor"),
                wash: css(".app-sidebar > section", "backgroundImage"),
                cloud: Boolean(document.querySelector(".sky")),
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
    lb.open_settings(page)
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
