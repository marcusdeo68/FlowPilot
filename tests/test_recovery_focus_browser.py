"""Uncertain sharing and checklist writes, and focus a person moved (0100, from the #103 audit)."""

import pytest
import test_login_browser as lb
from test_task_checklist_browser import own_task

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

SHARE_UNCONFIRMED = (
    "Could not confirm sharing. Close the review and check the work list before trying again."
)
CHECKLIST_UNCONFIRMED = "Could not confirm the change. Refresh the work list before trying again."


def fail(page, pattern, outcome):
    """Answer the next matching request with a 503, or apply it and lose the response."""
    if outcome == 503:
        page.route(pattern, lambda route: route.fulfill(status=503), times=1)
    else:

        def lose(route):
            route.fetch()
            route.abort()

        page.route(pattern, lose, times=1)


def captured(page, held):
    """Wait until the route handler has held the request, then return it."""
    for _ in range(100):
        if held:
            return held.pop()
        page.wait_for_timeout(50)
    raise AssertionError("the request was never held")


def retry(page):
    return page.get_by_role("button", name="Retry work list", exact=True)


def open_share(page, origin, provider, title):
    from playwright.sync_api import expect

    _, task, row = own_task(page, origin, provider, title)
    preview = page.get_by_role("form", name="Review workspace sharing")
    confirm = preview.get_by_role("button", name="Confirm sharing", exact=True)
    lb.open_more_actions(row)
    row.get_by_role("button", name="Share with workspace", exact=True).click()
    expect(confirm).to_be_enabled()
    return task, row, preview, confirm


@pytest.mark.parametrize("outer", [False, True], ids=["actions", "row"])
def test_close_sharing_returns_focus_to_collapsed_actions(login_browser, outer):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, row, preview, _ = open_share(page, origin, provider, "Review a private draft")
    summary = row.locator(".work-entry > summary" if outer else "details.more-actions summary")
    summary.press("Space")
    expect(row.get_by_role("button", name="Share with workspace")).to_be_hidden()
    preview.get_by_role("button", name="Close sharing review").press("Enter")
    expect(summary).to_be_focused()
    expect(preview).to_be_hidden()


@pytest.mark.parametrize("outcome", [503, "lost"], ids=["503", "lost"])
def test_unconfirmed_share_focuses_close_then_retry(login_browser, outcome):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, row, preview, confirm = open_share(page, origin, provider, "Share synthetic notes")
    fail(page, "**/share", outcome)
    confirm.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_text(SHARE_UNCONFIRMED, exact=True)).to_be_visible()
    expect(confirm).to_be_disabled()
    close = preview.get_by_role("button", name="Close sharing review", exact=True)
    expect(close).to_be_focused()
    page.keyboard.press("Enter")
    expect(retry(page)).to_be_focused()
    page.keyboard.press("Enter")
    # A lost response was applied by the server; a 503 changed nothing.
    share = row.get_by_role("button", name="Share with workspace", exact=True)
    if outcome == 503:
        lb.open_more_actions(row)
        expect(share).to_be_enabled()
    else:
        lb.open_entry(row)
        expect(row.get_by_text("Shared with workspace", exact=True)).to_be_visible()
        expect(row.locator(".item-facts")).to_be_hidden()
        expect(row.locator(".entry-kind")).to_have_text("Task")
        lb.open_more_actions(row)
        expect(share).to_have_count(0)
    page.unroute("**/share")


def test_unconfirmed_share_leaves_focus_moved_elsewhere(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, preview, confirm = open_share(page, origin, provider, "Share moved focus")
    held = []
    page.route("**/share", lambda route: held.append(route))
    confirm.click()
    expect(page.get_by_text("Sharing work…", exact=True)).to_be_visible()
    heading = page.locator("#share-heading")
    heading.focus()
    expect(heading).to_be_focused()
    captured(page, held).fulfill(status=503)
    page.unroute("**/share")
    expect(page.get_by_text(SHARE_UNCONFIRMED, exact=True)).to_be_visible()
    expect(heading).to_be_focused()


@pytest.mark.parametrize("outcome", [503, "lost"], ids=["503", "lost"])
def test_unconfirmed_checklist_write_focuses_retry(login_browser, outcome):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Uncertain checklist", ["First"])
    lb.open_more_actions(row)
    row.get_by_role("button", name="Checklist 0/1", exact=True).click()
    first = row.get_by_role("checkbox", name="First")
    expect(first).to_be_enabled()
    fail(page, "**/check", outcome)
    first.focus()
    page.keyboard.press("Space")
    expect(row.get_by_text(CHECKLIST_UNCONFIRMED, exact=True)).to_be_visible()
    expect(first).to_be_disabled()
    expect(retry(page)).to_be_focused()
    page.keyboard.press("Enter")
    fresh = page.locator("#work-items > li").filter(has_text="Uncertain checklist")
    # A lost response was applied by the server; a 503 changed nothing.
    done = "0/1" if outcome == 503 else "1/1"
    lb.open_more_actions(fresh)
    expect(fresh.get_by_role("button", name=f"Checklist {done}", exact=True)).to_be_visible()
    page.unroute("**/check")


def test_unconfirmed_checklist_write_leaves_focus_moved_elsewhere(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, row = own_task(page, origin, provider, "Checklist moved focus", ["First"])
    lb.open_more_actions(row)
    row.get_by_role("button", name="Checklist 0/1", exact=True).click()
    first = row.get_by_role("checkbox", name="First")
    expect(first).to_be_enabled()
    held = []
    page.route("**/check", lambda route: held.append(route))
    first.click()
    expect(first).to_be_disabled()
    heading = page.locator("#work-heading")
    heading.focus()
    expect(heading).to_be_focused()
    captured(page, held).fulfill(status=503)
    page.unroute("**/check")
    expect(row.get_by_text(CHECKLIST_UNCONFIRMED, exact=True)).to_be_visible()
    expect(retry(page)).to_be_visible()
    expect(heading).to_be_focused()
