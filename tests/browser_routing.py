"""Playwright routing that is in force before a test adds its first route (FP-097, note 0148)."""


def keep_interception_on(context):
    """Call before the context opens a page, so page.route() catches the very next request.

    Playwright intercepts requests only while a route is installed. If the page has other work
    queued when a test adds its first route, interception can start a few milliseconds after
    page.route() returns, and what the page sends in between goes to the real server. A route
    that matches nothing switches it on before the page opens, and nothing switches it off.

    Do not use it where the test checks CORS, because Playwright then answers preflights itself,
    or reads the browser's own headers: all_headers() then leaves out Sec-Fetch-*.
    """
    context.route("**/flowpilot-test-never-requested", lambda route: route.abort())
