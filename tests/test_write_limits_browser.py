"""The account-wide write limit in Chromium (0077): a friendly message, drafts kept."""

import json
import re

import pytest
import test_ai_suggestions_browser as ai
import test_feedback_browser as fb
import test_login_browser as lb
from flowpilot_api.write_limits import WRITE_LIMIT_DETAIL
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context
ai_browser = ai.ai_browser

FRIENDLY = re.compile(
    r"^You're making changes faster than FlowPilot allows\. "
    r"Wait about (\d+ seconds?|1 minute), then try again\.$"
)


def limit_now(engine, minute_writes=120):
    """Put the browser account's current minute window at the default limit."""
    with engine.begin() as connection:
        updated = connection.execute(
            text("""UPDATE write_rate_limits SET minute_start=now(), minute_writes=:m
                WHERE subject='new-browser-user'"""),
            {"m": minute_writes},
        ).rowcount
    assert updated == 1


def global_limit(route):
    route.fulfill(
        status=429,
        headers={"Retry-After": "30", "Content-Type": "application/json"},
        body=json.dumps({"detail": WRITE_LIMIT_DETAIL}),
    )


def test_limited_task_create_explains_the_wait_and_keeps_the_draft(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = fb.watch_csp(page)
    lb.open_workspace(page, origin, provider)
    workspace_id = lb.create_workspace_in_browser(page, origin, "Limited workspace")
    work_path = f"/api/v2/workspaces/{workspace_id}/work"
    status = page.locator("#write-limit-status")
    expect(status).to_have_text("")
    limit_now(pg[0])

    page.get_by_role("button", name="New task", exact=True).click()
    title = page.get_by_label("Task title", exact=True)
    title.fill("Draft kept while limited")
    with page.expect_response(
        lambda r: r.url == origin + work_path and r.request.method == "POST"
    ) as refused:
        page.get_by_role("button", name="Create task", exact=True).click()
    assert refused.value.status == 429
    expect(status).to_have_text(FRIENDLY)
    expect(status).to_have_attribute("role", "status")
    expect(title).to_have_value("Draft kept while limited")
    expect(page.get_by_role("button", name="Create task", exact=True)).to_be_focused()
    expect(page.locator("#task-feedback")).to_have_text(
        "Not saved yet. Wait a moment, then save again."
    )

    limit_now(pg[0], 1)
    with page.expect_response(
        lambda r: r.url == origin + work_path and r.request.method == "POST"
    ) as created:
        page.get_by_role("button", name="Create task", exact=True).click()
    assert created.value.status == 201
    expect(status).to_have_text("")
    expect(page.get_by_text("Task created.", exact=True)).to_be_visible()
    assert csp == []


def test_feedback_shows_the_general_message_for_the_account_limit(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = fb.watch_csp(page)
    lb.open_workspace(page, origin, provider)
    fb.open_feedback(page)

    def limited(route):
        if route.request.method == "POST":
            global_limit(route)
        else:
            route.fallback()

    page.route(origin + "/api/v2/feedback", limited)
    draft = "Feedback draft kept while limited"
    fb.send_ui(page, origin, draft, status=429)
    expect(page.locator("#feedback-status")).to_have_text(
        "You're making changes faster than FlowPilot allows. Wait about 30 seconds, then try again."
    )
    expect(page.get_by_label("Feedback message", exact=True)).to_have_value(draft)
    assert csp == []


def test_ai_shows_the_general_message_for_the_account_limit(ai_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, model = ai_browser
    csp = fb.watch_csp(page)
    ai.open_inbox(page, origin, provider)
    ai.turn_on(page)
    page.route("**/ai/task-suggestions", global_limit)
    page.get_by_label("Text to check for tasks", exact=True).fill(ai.TEXT)
    page.get_by_role("button", name="Suggest tasks", exact=True).click()
    expect(page.locator("#ai-status")).to_have_text(
        "You're making changes faster than FlowPilot allows. Wait about 30 seconds, then try again."
    )
    expect(page.get_by_label("Text to check for tasks", exact=True)).to_have_value(ai.TEXT)
    expect(page.get_by_role("button", name="Suggest tasks", exact=True)).to_be_enabled()
    assert model.requests == []
    assert csp == []


def show_limit_notice(page, origin, work_path, engine):
    """Refuse a task create at the limit, then close the editor with the notice shown."""
    from playwright.sync_api import expect

    limit_now(engine)
    page.get_by_role("button", name="New task", exact=True).click()
    page.get_by_label("Task title", exact=True).fill("Refused while limited")
    with page.expect_response(
        lambda r: r.url == origin + work_path and r.request.method == "POST"
    ) as refused:
        page.get_by_role("button", name="Create task", exact=True).click()
    assert refused.value.status == 429
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.locator("#write-limit-status")).to_have_text(FRIENDLY)


def test_title_search_keeps_the_notice_and_a_feedback_send_clears_it(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = fb.watch_csp(page)
    lb.open_workspace(page, origin, provider)
    workspace_id = lb.create_workspace_in_browser(page, origin, "Notice workspace")
    status = page.locator("#write-limit-status")
    show_limit_notice(page, origin, f"/api/v2/workspaces/{workspace_id}/work", pg[0])

    # A title search is a read-only POST the limit does not count.
    lb.open_work_tools(page)
    page.get_by_role("searchbox", name="Search work titles").fill("anything")
    with page.expect_response(lambda r: r.url.endswith("/work-page/search")) as searched:
        page.get_by_role("button", name="Search", exact=True).click()
    assert searched.value.ok
    expect(page.get_by_text("No work titles match your search.", exact=True)).to_be_visible()
    expect(status).to_have_text(FRIENDLY)

    # A feedback send is a counted change, so its success ends the notice.
    limit_now(pg[0], 1)
    fb.open_feedback(page)
    fb.send_ui(page, origin, "Sent after the limit ended")
    expect(status).to_have_text("")
    assert csp == []


def test_a_successful_ai_request_clears_the_notice(ai_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _ = ai_browser
    csp = fb.watch_csp(page)
    workspace_id = ai.open_inbox(page, origin, provider)
    ai.turn_on(page)
    page.get_by_role("button", name="Work items", exact=True).click()
    show_limit_notice(page, origin, f"/api/v2/workspaces/{workspace_id}/work", pg[0])

    limit_now(pg[0], 1)
    page.get_by_role("button", name="Private inbox", exact=True).click()
    page.get_by_label("Text to check for tasks", exact=True).fill(ai.TEXT)
    with page.expect_response(lambda r: r.url.endswith("/ai/task-suggestions")) as sent:
        page.get_by_role("button", name="Suggest tasks", exact=True).click()
    assert sent.value.status == 200
    expect(page.locator("#write-limit-status")).to_have_text("")
    assert csp == []
