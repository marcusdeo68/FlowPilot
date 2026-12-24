"""The pages before the workspace share one look, and allow no style but their own (0139)."""

from urllib.parse import urlencode

import pytest
import test_gmail_browser as gm
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api.login_transactions import LoginBusy, LoginStorageUnavailable, LoginTransactions
from flowpilot_api.sign_in_page import ABOUT
from test_work_cards_browser import css, token

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context
gmail_browser = gm.gmail_browser

SIZES = [(1440, 900), (1024, 768), (390, 844), (320, 640)]
FOREIGN = "h1 { color: rgb(1, 2, 3) !important }"


def assert_in_the_family(page, state):
    """The strip, its orange holder and a filled way forward; axe and overflow at each size."""
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        for width, height in SIZES:
            page.set_viewport_size({"width": width, "height": height})
            mobile.check(page, f"{state}, {scheme}", width)
            strip = page.locator("main")
            assert css(strip, "backgroundColor") == token(page, "--fp-surface"), state
            assert css(strip, "borderLeftColor") == token(page, "--fp-mark"), state
            assert css(page.locator("header"), "backgroundColor") == token(page, "--fp-header-bg")
            ways = page.locator("main button:visible, main p > a:visible, #sign-in:visible").all()
            for way in ways:
                box = way.bounding_box()
                assert box["width"] >= 44 and box["height"] >= 44, (state, width, box)
            key = token(page, "--fp-accent")
            assert sum(css(way, "backgroundColor") == key for way in ways) == 1, (state, width)


def assert_other_styles_are_blocked(page, state):
    result = page.evaluate(
        """(foreign) => new Promise(done => {
            const seen = [], heading = document.querySelector("h1");
            const before = getComputedStyle(heading).color;
            document.addEventListener("securitypolicyviolation", e => seen.push(e.effectiveDirective));
            const style = document.createElement("style");
            style.textContent = foreign;
            document.head.append(style);
            heading.setAttribute("style", "color: rgb(1, 2, 3)");
            setTimeout(() => done({seen: seen.sort(), before, after: getComputedStyle(heading).color}), 50);
        })""",
        FOREIGN,
    )
    assert result["before"] == result["after"] != "rgb(1, 2, 3)", (state, result)
    assert result["seen"] == ["style-src-attr", "style-src-elem"], (state, result)


def sign_in(page):
    page.get_by_role("button", name="Sign in", exact=True).click()


def callback(page, origin, provider, **fields):
    page.goto(origin + lb.LOGIN_PATH + "/callback?" + urlencode({"iss": provider, **fields}))


def test_every_login_page_wears_the_fixed_style_and_refuses_any_other(login_browser, monkeypatch):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser

    def see(heading):
        expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
        assert_in_the_family(page, heading)
        assert_other_styles_are_blocked(page, heading)

    login = origin + lb.LOGIN_PATH
    expect(page.get_by_text(ABOUT, exact=True)).to_be_visible()
    see("Sign in to FlowPilot")
    page.goto(login + "/signed-out")
    see("Signed out of FlowPilot")
    page.goto(login + "/callback")
    see("Invalid sign-in callback")

    for error, heading in (
        (LoginBusy(60), "Sign-in is busy"),
        (LoginStorageUnavailable(), "Sign-in unavailable"),
    ):

        def refuse(self, error=error):
            raise error

        with monkeypatch.context() as patch:
            patch.setattr(LoginTransactions, "begin", refuse)
            page.goto(login)
            sign_in(page)
            see(heading)

    page.goto(login)
    with page.expect_request(provider + "/authorize?**") as started:
        sign_in(page)
    page.wait_for_load_state()
    state = started.value.url.split("state=")[1].split("&")[0]
    page.goto(login)
    sign_in(page)
    see("Sign-in already in progress")

    callback(page, origin, provider, state=state, code="synthetic-code")
    see("Complete sign-in")
    callback(page, origin, provider, state=state, error="access_denied")
    page.get_by_role("button", name="Continue sign-in", exact=True).click()
    see("Sign-in cancelled")

    page.goto(login)
    lb.open_workspace(page, origin, provider)
    page.goto(login)
    sign_in(page)
    see("You're already signed in")


def test_a_changed_style_is_not_applied(login_browser):
    """The policy names the exact text: the same page with one rule more loses its style."""
    page, _, origin, _, _, _ = login_browser
    url = origin + lb.LOGIN_PATH + "/callback"

    def tamper(route):
        answer = route.fetch()
        body = answer.text()
        assert body.count("<style>") == 1
        route.fulfill(response=answer, body=body.replace("<style>", "<style>" + FOREIGN))

    page.goto(url)
    assert css(page.locator("main"), "borderLeftWidth") == "60px"
    page.route(url, tamper)
    page.goto(url)
    assert css(page.locator("main"), "borderLeftWidth") == "0px"
    assert css(page.locator("h1"), "color") != "rgb(1, 2, 3)"


def test_connection_pages_wear_the_same_style(gmail_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _ = gmail_browser
    gm.fake_consent(page, deny=True)
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Synthetic connections")
    mobile.view(page, "Private inbox")
    page.get_by_role("button", name="Connect Gmail", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    expect(page.get_by_role("heading", name="Connect Gmail", exact=True)).to_be_visible()
    assert_in_the_family(page, "Connect Gmail")
    assert_other_styles_are_blocked(page, "Connect Gmail")
    page.get_by_role("button", name="Finish connecting Gmail", exact=True).click()
    expect(page.get_by_role("heading", name="Gmail was not connected")).to_be_visible()
    assert_in_the_family(page, "Gmail was not connected")


def test_signed_out_workspace_says_what_flowpilot_is(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.goto(origin + "/api/v2/workspace")
    heading = page.locator("#workspace-page-title")
    about = page.get_by_text(ABOUT, exact=True)
    expect(heading).to_have_text("Sign in to FlowPilot")
    expect(about).to_be_visible()
    for palette in ("rose-mint", "coastal", "lavender", "sand"):
        page.evaluate("p => { document.documentElement.dataset.palette = p }", palette)
        assert_in_the_family(page, f"Signed out, {palette}")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(origin + lb.LOGIN_PATH)
    lb.open_workspace(page, origin, provider)
    expect(heading).to_have_text("Workspaces")
    expect(about).to_be_hidden()
    assert css(page.locator("main"), "borderLeftWidth") == "0px"


def test_a_failed_session_check_offers_retry_in_the_strip(login_browser):
    from playwright.sync_api import expect

    page, _, origin, _, _, _ = login_browser
    page.route("**/api/v2/session", lambda route: route.fulfill(status=503))
    page.goto(origin + "/api/v2/workspace")
    expect(page.get_by_text("Could not check your session.", exact=True)).to_be_visible()
    expect(page.locator("#about-flowpilot")).to_be_hidden()
    expect(page.get_by_role("button", name="Retry", exact=True)).to_be_visible()
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        mobile.check(page, "session check failed", width)
        assert css(page.locator("main"), "borderLeftColor") == token(page, "--fp-mark")
