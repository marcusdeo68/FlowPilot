"""Another site may link to FlowPilot, but not embed it or keep hold of its window (0108, 0137)."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import test_login_browser as lb
from fastapi import HTTPException
from flowpilot_api.session_routes import BrowserAuth

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

WORKSPACE = "/api/v2/workspace"


@pytest.fixture
def other_site():
    """A real page on another site: localhost, while FlowPilot is on 127.0.0.1."""
    pages = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = pages.get(self.path)
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(("<!doctype html>" + (body or "")).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://localhost:{server.server_port}", pages
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def test_a_link_on_another_site_opens_the_page_but_cannot_embed_it(
    login_browser, other_site, monkeypatch
):
    from playwright.sync_api import expect

    page, _, origin, _, _, _ = login_browser
    site, pages = other_site
    target = origin + WORKSPACE
    pages["/mail"] = f'<a href="{target}">Open FlowPilot</a>'
    pages["/embed"] = (
        f'<iframe src="{target}"></iframe><object data="{target}"></object><img src="{target}">'
    )

    # Record the server's answer to the Fetch Metadata Chromium really sends. The browser does
    # not report the image's status: it blocks the reply before the page can see it.
    answers = {}
    check = BrowserAuth.check_navigation

    def recorded(self, request):
        kind = "/".join(request.headers["sec-fetch-" + name] for name in ("site", "mode", "dest"))
        answers[kind] = 200
        try:
            check(self, request)
        except HTTPException as refused:
            answers[kind] = refused.status_code
            raise

    monkeypatch.setattr(BrowserAuth, "check_navigation", recorded)

    page.goto(site + "/mail")
    page.get_by_role("link", name="Open FlowPilot").click()
    page.wait_for_url(target)
    expect(page.get_by_role("link", name="Sign in", exact=True)).to_be_visible()
    assert answers == {"cross-site/navigate/document": 200}

    answers.clear()
    page.goto(site + "/embed", wait_until="load")
    assert answers == {
        "cross-site/navigate/iframe": 403,
        "cross-site/navigate/object": 403,
        "cross-site/no-cors/image": 403,
    }


def test_a_window_another_site_opens_does_not_keep_its_opener(login_browser, other_site):
    """Cross-Origin-Opener-Policy cuts the tie, so the site cannot move the window later."""
    from playwright.sync_api import expect

    page, context, origin, _, _, _ = login_browser
    site, pages = other_site
    pages["/open"] = "<button onclick=\"opened = window.open(this.value, 'pilot')\">Open</button>"
    pages["/fake"] = "<h1>Fake sign-in</h1>"

    for path in (WORKSPACE, "/api/v2/help", lb.LOGIN_PATH):
        page.goto(site + "/open")
        page.locator("button").evaluate("(button, url) => { button.value = url; }", origin + path)
        with context.expect_page() as opening:
            page.locator("button").click()
        window = opening.value
        window.wait_for_url(origin + path)
        assert window.evaluate("() => [window.opener, window.name]") == [None, ""]
        # The other site now sees a closed window and can neither move nor close it.
        assert page.evaluate("() => opened.closed") is True
        page.evaluate("url => { opened.location = url; opened.close(); }", site + "/fake")
        window.wait_for_timeout(500)
        assert window.url == origin + path
        expect(window.get_by_role("heading").first).to_be_visible()
        window.close()
