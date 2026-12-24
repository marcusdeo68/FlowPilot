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
    "bg": "rgb(27, 58, 50)",
    "surface": "rgb(51, 90, 79)",
    "sidebar": "rgb(13, 33, 28)",
    "wash": "none",
    "text": "rgb(239, 247, 243)",
    "header": "rgb(13, 33, 28)",
    "note": "rgb(51, 90, 79)",
    "popup": "rgb(18, 42, 36)",
}
LIGHT = {
    "bg": "rgb(184, 213, 200)",
    "surface": "rgb(255, 255, 255)",
    "sidebar": "rgb(18, 56, 46)",
    "wash": "none",
    "text": "rgb(15, 38, 32)",
    "header": "rgb(18, 56, 46)",
    "note": "rgb(255, 255, 255)",
    "popup": "rgb(147, 184, 169)",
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
                // The rail is one flat color with no decorative gradient.
                surface: css("#note-editor", "backgroundColor"),
                sidebar: css(".app-sidebar > section", "backgroundColor"),
                wash: css(".app-sidebar > section", "backgroundImage"),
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
