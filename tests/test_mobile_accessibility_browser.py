"""Phone-width layout, tap targets, and an axe-core accessibility baseline (0061)."""

import hashlib
import json
from pathlib import Path

import pytest
import test_login_browser as lb
from flowpilot_api.login import SIGNED_OUT_PATH

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

AXE_PATH = Path(__file__).parent / "vendor" / "axe-core" / "axe.min.js"
AXE_SHA256 = "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c"
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]
WORKSPACE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
MOBILE = {
    "360": {
        "viewport": {"width": 360, "height": 740},
        "device_scale_factor": 3,
        "is_mobile": True,
        "has_touch": True,
        "locale": "en-US",
    },
    "414": {
        "viewport": {"width": 414, "height": 896},
        "device_scale_factor": 3,
        "is_mobile": True,
        "has_touch": True,
        "locale": "en-US",
    },
}
MOBILE_DARK = {**MOBILE["360"], "color_scheme": "dark"}
LONG = "x" * 200
TAP_TARGETS = (
    "header button, main button, main select, main textarea, main summary, #sign-in, "
    "main input:not([type=checkbox]):not([type=radio])"
)


def axe_source():
    source = AXE_PATH.read_bytes()
    assert hashlib.sha256(source).hexdigest() == AXE_SHA256, "Vendored axe-core changed"
    return source.decode("utf-8")


def run_axe(page, state):
    # DevTools evaluation is outside the page CSP, so production CSP stays strict.
    if page.evaluate("typeof axe === 'undefined'"):
        page.evaluate(axe_source())
    result = page.evaluate(
        """async (tags) => {
            const r = await axe.run(document, {runOnly: {type: "tag", values: tags},
                                               resultTypes: ["violations"]});
            return r.violations.map(v => ({id: v.id, impact: v.impact,
                                           targets: v.nodes.slice(0, 3).map(n => n.target)}));
        }""",
        AXE_TAGS,
    )
    blocking = [v for v in result if v["impact"] in ("serious", "critical")]
    assert not blocking, f"{state}: {json.dumps(blocking)}"
    return result


def assert_no_overflow(page, state, width):
    metrics = page.evaluate(
        """() => {
            const root = document.documentElement;
            const offenders = [...document.querySelectorAll("body *")]
                .filter(e => e.getBoundingClientRect().right > root.clientWidth + 0.5
                             && getComputedStyle(e).display !== "none")
                .slice(0, 5).map(e => e.tagName + (e.id ? "#" + e.id : ""));
            return {scroll: root.scrollWidth, client: root.clientWidth, offenders};
        }"""
    )
    assert metrics["client"] == width, f"{state}: viewport not applied {metrics}"
    assert metrics["scroll"] <= metrics["client"], f"{state}: overflow {metrics}"


def assert_tap_targets(page, state):
    small = page.evaluate(
        """(selector) => [...document.querySelectorAll(selector)]
            .filter(e => e.getClientRects().length && getComputedStyle(e).visibility !== "hidden")
            .map(e => ({e, r: e.getBoundingClientRect()}))
            .filter(({r}) => r.width < 43.5 || r.height < 43.5)
            .slice(0, 5)
            .map(({e, r}) => `${e.tagName}#${e.id}:${Math.round(r.width)}x${Math.round(r.height)}`)""",
        TAP_TARGETS,
    )
    assert not small, f"{state}: small tap targets {small}"


def check(page, state, width):
    page.wait_for_load_state()
    assert_no_overflow(page, state, width)
    assert_tap_targets(page, state)
    return run_axe(page, state)


def check_sign_in(page, name, width):
    from playwright.sync_api import expect

    button = page.get_by_role("button", name=name, exact=True)
    expect(button).to_be_visible()
    bounds = button.bounding_box()
    assert bounds is not None and bounds["width"] >= 44 and bounds["height"] >= 44, (name, bounds)
    check(page, name, width)


def view(page, name):
    lb.open_navigation(page)
    if name == "Your data":
        lb.open_settings(page)
    page.get_by_role("button", name=name, exact=True).click()


@pytest.mark.parametrize(
    "login_browser_context",
    [MOBILE["360"], MOBILE["414"], MOBILE_DARK],
    ids=["360", "414", "360-dark"],
)
def test_mobile_views_fit_and_pass_axe(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, sign, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    csp_messages = []
    page.on(
        "console",
        lambda message: (
            csp_messages.append(message.text) if "Content Security Policy" in message.text else None
        ),
    )
    page.reload()
    check_sign_in(page, "Sign in", width)
    lb.go_to_provider(page, provider)
    page.get_by_role("link", name="Return to FlowPilot").click()
    check_sign_in(page, "Continue sign-in", width)
    with page.expect_response(origin + "/api/v2/workspace") as shell:
        page.get_by_role("button", name="Continue sign-in").click()
    assert shell.value.headers["content-security-policy"] == WORKSPACE_CSP
    page.get_by_role("heading", name="Workspaces", exact=True).wait_for()
    expect(page.locator("#first-run")).to_be_visible()
    check(page, "first run", width)

    workspace_id = lb.create_workspace_in_browser(page, origin, LONG)
    lb.seed_browser_work(page, workspace_id, [LONG, "Second task"], due_date="2026-01-01")
    page.reload()
    page.get_by_text("Second task", exact=True).wait_for()
    check(page, "work items", width)

    page.get_by_role("button", name="New task", exact=True).click()
    page.get_by_role("button", name="Create task", exact=True).wait_for()
    check(page, "task editor", width)
    page.get_by_role("button", name="Cancel", exact=True).click()

    page.get_by_role("button", name="New event", exact=True).click()
    page.get_by_role("button", name="Create event", exact=True).wait_for()
    check(page, "event editor", width)
    page.get_by_role("button", name="Close event editor", exact=True).click()

    page.locator("#work-view").select_option("schedule")
    check(page, "schedule", width)
    page.locator("#work-view").select_option("all")

    view(page, "Today")
    page.locator("#today-events-heading").wait_for()
    check(page, "today", width)

    view(page, "Notes")
    page.get_by_role("button", name="New note", exact=True).click()
    page.get_by_role("textbox", name="Note text").fill(LONG)
    page.get_by_role("button", name="Save note", exact=True).click()
    page.locator("#notes-items").get_by_text(LONG, exact=True).wait_for()
    check(page, "notes", width)

    view(page, "Private inbox")
    lb.capture_source_in_browser(page, LONG, "Synthetic summary", "Synthetic excerpt")
    check(page, "inbox", width)

    view(page, "Workspace access")
    page.get_by_role("heading", name="Workspace access", exact=True).wait_for()
    check(page, "workspace access", width)

    lb.open_settings(page)
    check(page, "reminder settings", width)

    with page.expect_response(
        lambda r: r.url == origin + "/api/v2/session" and r.request.method == "DELETE"
    ):
        page.get_by_role("button", name="Sign out", exact=True).click()
    page.get_by_role("link", name="Sign in", exact=True).wait_for()
    check(page, "signed out", width)
    page.goto(origin + SIGNED_OUT_PATH)
    expect(page.get_by_role("heading", name="Signed out of FlowPilot")).to_be_visible()
    check_sign_in(page, "Sign in", width)
    assert csp_messages == []


def tab_to(page, locator, *, reverse=False, limit=120):
    key = "Shift+Tab" if reverse else "Tab"
    handle = locator.element_handle()
    for _ in range(limit):
        if page.evaluate("(e) => document.activeElement === e", handle):
            focus = page.evaluate(
                """(e) => ({visible: e.matches(":focus-visible"),
                           style: getComputedStyle(e).outlineStyle,
                           width: parseFloat(getComputedStyle(e).outlineWidth)})""",
                handle,
            )
            assert focus["visible"] and focus["style"] != "none" and focus["width"] >= 2, focus
            return
        page.keyboard.press(key)
    raise AssertionError(f"Could not reach {locator} with {key}")


def test_keyboard_only_core_flows(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    page.locator("body").click(position={"x": 1, "y": 1})
    name = page.get_by_role("textbox", name="Workspace name")
    tab_to(page, name)
    page.keyboard.press("Control+A")
    page.keyboard.type("Keyboard workspace")
    page.keyboard.press("Enter")
    expect(page.get_by_text("No work items yet.", exact=True)).to_be_visible()

    tab_to(page, page.get_by_role("button", name="New task", exact=True))
    page.keyboard.press("Enter")
    page.keyboard.type("Keyboard task")
    tab_to(page, page.get_by_role("button", name="Create task", exact=True))
    page.keyboard.press("Enter")
    expect(page.get_by_text("Keyboard task", exact=True)).to_be_visible()

    tab_to(page, page.get_by_role("button", name="Notes", exact=True), reverse=True)
    page.keyboard.press("Enter")
    tab_to(page, page.get_by_role("button", name="New note", exact=True))
    page.keyboard.press("Enter")
    page.keyboard.type("Keyboard note")
    tab_to(page, page.get_by_role("button", name="Save note", exact=True))
    page.keyboard.press("Enter")
    expect(page.get_by_text("Keyboard note", exact=True)).to_be_visible()

    sign_out = page.get_by_role("button", name="Sign out", exact=True)
    tab_to(page, sign_out, reverse=True)
    outline = page.evaluate("(e) => getComputedStyle(e).outlineColor", sign_out.element_handle())
    assert outline == "rgb(255, 255, 255)"
    page.keyboard.press("Enter")
    expect(page.get_by_role("link", name="Sign in", exact=True)).to_be_visible()


def test_axe_helper_fails_on_a_known_violation(login_browser):
    page, _, origin, _, _, _ = login_browser
    page.goto(origin + "/api/v2/test-login-browser")
    page.evaluate("document.body.innerHTML = '<main><button></button></main>'")
    with pytest.raises(AssertionError, match="button-name"):
        run_axe(page, "known violation")
