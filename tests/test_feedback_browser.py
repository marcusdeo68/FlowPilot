"""Pilot feedback in Chromium: keyboard focus, literal rendering, limits, drafts, phones."""

import json

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

HOSTILE = '<img src=x onerror="window.pwned=1"> ‮gnp.exe\nsecond line'


def watch_csp(page):
    messages = []
    page.on(
        "console",
        lambda m: messages.append(m.text) if "Content Security Policy" in m.text else None,
    )
    return messages


def open_feedback(page):
    lb.open_navigation(page)
    from playwright.sync_api import expect

    opener = page.get_by_role("button", name="Feedback", exact=True)
    opener.click()
    expect(opener).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#feedback-heading")).to_be_focused()
    expect(page.locator("#feedback-status")).not_to_have_text("Loading your feedback…")
    return opener


def send_ui(page, origin, message, *, status=201):
    page.get_by_label("Feedback message", exact=True).fill(message)
    with page.expect_response(
        lambda r: r.url == origin + "/api/v2/feedback" and r.request.method == "POST"
    ) as sent:
        page.get_by_role("button", name="Send feedback", exact=True).click()
    assert sent.value.status == status
    return sent.value


def send_api(page, message):
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    result = lb.fetch(
        page,
        "/api/v2/feedback",
        method="POST",
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body=json.dumps({"message": message}),
    )
    assert result["status"] == 201, result


def test_first_run_send_renders_literally_and_deletes(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = watch_csp(page)
    lb.open_workspace(page, origin, provider)
    expect(page.locator("#first-run")).to_be_visible()
    opener = open_feedback(page)
    expect(page.locator("#feedback-status")).to_have_text("You have not sent any feedback yet.")
    expect(page.locator("#feedback-hint")).to_have_text(
        "Only the pilot operator reads this. Workspace members never see it. "
        "Don't include anything sensitive."
    )
    screen = page.get_by_label("Include the screen I'm on: Start", exact=True)
    expect(screen).not_to_be_checked()
    screen.check()
    page.get_by_label("Feedback type", exact=True).select_option("bug")
    page.get_by_label("Feedback message", exact=True).fill(HOSTILE)
    expect(page.locator("#feedback-count")).to_have_text(f"{len(HOSTILE)} of 2,000 characters")
    send_ui(page, origin, HOSTILE)
    expect(page.locator("#feedback-status")).to_have_text("Thanks — your feedback was sent.")
    expect(page.get_by_label("Feedback message", exact=True)).to_have_value("")
    expect(screen).not_to_be_checked()
    item = page.locator("#feedback-items li")
    expect(item).to_have_count(1)
    message = item.locator("p")
    expect(message).to_have_attribute("dir", "auto")
    assert message.text_content() == HOSTILE
    expect(item.locator("span")).to_contain_text("Something is broken")
    expect(item.locator("span")).to_contain_text("Screen: Start")
    expect(page.locator("#feedback-items img")).to_have_count(0)
    assert page.evaluate("window.pwned") is None

    with pg[0].connect() as connection:
        row = (
            connection.execute(
                text("""SELECT f.category, f.screen, f.message FROM pilot_feedback f
                JOIN users u ON u.id=f.user_id WHERE u.subject='new-browser-user'""")
            )
            .mappings()
            .one()
        )
        columns = set(
            connection.execute(
                text("""SELECT column_name FROM information_schema.columns
                WHERE table_name='pilot_feedback' AND table_schema=current_schema()""")
            ).scalars()
        )
    assert dict(row) == {"category": "bug", "screen": "start", "message": HOSTILE}
    assert columns == {"id", "user_id", "category", "screen", "message", "created_at"}

    page.once("dialog", lambda dialog: dialog.dismiss())
    item.get_by_role("button", name="Delete feedback").click()
    expect(item).to_have_count(1)
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(lambda r: r.url.endswith("/delete")) as deleted:
        item.get_by_role("button", name="Delete feedback").click()
    assert deleted.value.status == 204
    expect(item).to_have_count(0)
    expect(page.locator("#feedback-status")).to_have_text("Feedback deleted.")
    with pg[0].connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM pilot_feedback")).scalar_one() == 0

    page.get_by_role("button", name="Close feedback", exact=True).click()
    expect(page.locator("#feedback-panel")).to_be_hidden()
    expect(opener).to_be_focused()
    expect(opener).to_have_attribute("aria-expanded", "false")
    assert csp == []


def test_limit_and_lost_response_keep_the_draft(login_browser):
    from playwright.sync_api import Route, expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    open_feedback(page)
    draft = "A draft that must survive"

    def lose(route: Route) -> None:
        if route.request.method == "POST":
            route.abort()
        else:
            route.fallback()

    page.route(origin + "/api/v2/feedback", lose)
    page.get_by_label("Feedback message", exact=True).fill(draft)
    page.get_by_role("button", name="Send feedback", exact=True).click()
    expect(page.locator("#feedback-status")).to_have_text(
        "Could not confirm sending. Check Your feedback before resending."
    )
    expect(page.get_by_label("Feedback message", exact=True)).to_have_value(draft)
    expect(page.get_by_role("button", name="Send feedback", exact=True)).to_be_enabled()
    page.unroute(origin + "/api/v2/feedback")

    for index in range(10):
        send_api(page, f"Seeded {index}")
    limited = send_ui(page, origin, draft, status=429)
    assert 1 <= int(limited.headers["retry-after"]) <= 86400
    expect(page.locator("#feedback-status")).to_have_text(
        "You can send 10 messages a day. Try again in about 24 hours."
    )
    expect(page.get_by_label("Feedback message", exact=True)).to_have_value(draft)


def test_draft_survives_workspace_changes_and_clears_on_sign_out(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    first = lb.create_workspace_in_browser(page, origin, "First workspace")
    lb.create_workspace_in_browser(page, origin, "Second workspace")
    page.get_by_role("button", name="Notes", exact=True).click()
    open_feedback(page)
    expect(page.locator("#feedback-screen-name")).to_have_text("Notes")
    message = page.get_by_label("Feedback message", exact=True)
    message.fill("Draft kept across workspaces")
    page.get_by_label("Workspace", exact=True).select_option(first)
    page.get_by_role("button", name="Today", exact=True).click()
    expect(message).to_have_value("Draft kept across workspaces")
    expect(page.locator("#feedback-panel")).to_be_visible()
    page.get_by_role("button", name="Close feedback", exact=True).click()
    open_feedback(page)
    expect(page.locator("#feedback-screen-name")).to_have_text("Today")
    expect(message).to_have_value("Draft kept across workspaces")

    with page.expect_response(
        lambda r: r.url == origin + "/api/v2/session" and r.request.method == "DELETE"
    ):
        page.get_by_role("button", name="Sign out", exact=True).click()
    page.get_by_role("link", name="Sign in", exact=True).wait_for()
    expect(page.get_by_role("button", name="Feedback", exact=True)).to_be_hidden()
    expect(page.locator("#feedback-panel")).to_be_hidden()
    assert page.locator("#feedback-message").input_value() == ""


def test_read_only_session_can_read_but_not_send(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, _, sign, _ = login_browser
    page.goto(origin + "/api/v2/test-login-browser")
    writer = lb.fetch(
        page,
        "/api/v2/session",
        method="POST",
        headers={"Authorization": "Bearer " + sign("reader")},
    )
    assert writer["status"] == 201
    send_api(page, "Sent before the read-only session")
    page.context.clear_cookies()
    issued = lb.fetch(
        page,
        "/api/v2/session",
        method="POST",
        headers={"Authorization": "Bearer " + sign("reader", scope="flowpilot:read")},
    )
    assert issued["status"] == 201
    page.goto(origin + "/api/v2/workspace")
    open_feedback(page)
    items = page.locator("#feedback-items li")
    expect(items).to_have_count(1)
    expect(items.get_by_role("button")).to_have_count(0)
    expect(page.get_by_role("button", name="Send feedback", exact=True)).to_be_disabled()
    expect(page.locator("#feedback-write-hint")).to_be_visible()


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE["414"], mobile.MOBILE_DARK],
    ids=["360", "414", "360-dark"],
)
def test_feedback_fits_phones_and_passes_axe(login_browser, login_browser_context):
    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    csp = watch_csp(page)
    lb.open_workspace(page, origin, provider)
    mobile.check(page, "header with feedback", width)
    lb.create_workspace_in_browser(page, origin, mobile.LONG)
    open_feedback(page)
    send_ui(page, origin, mobile.LONG + "\n" + "y" * 300)
    page.locator("#feedback-items li").first.wait_for()
    page.get_by_label("Feedback message", exact=True).fill(mobile.LONG)
    mobile.check(page, "feedback", width)
    assert csp == []
