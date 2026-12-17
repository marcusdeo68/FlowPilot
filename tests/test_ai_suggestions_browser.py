"""Suggest tasks from text in Chromium, with a fake model injected in code."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api import workspace_api
from flowpilot_api.ai_suggestions import (
    AiSettings,
    AiSuggestionService,
    FakeModelClient,
    tool_reply,
)
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

HOSTILE = '<img src=x onerror="window.pwned=1"> Review ‮draft'
TEXT = f"Notes: {HOSTILE}. Also, I'll send the budget by Friday."
SETTINGS = AiSettings(
    enabled=True,
    input_price_usd_per_mtok=Decimal("0.10"),
    output_price_usd_per_mtok=Decimal("0.50"),
    api_key="sk-synthetic-browser",
)


def reply(_request):
    due = (datetime.now(UTC).date() + timedelta(days=3)).isoformat()
    return tool_reply(
        {
            "abstain": False,
            "candidates": [
                {
                    "statement_type": "request",
                    "title": HOSTILE,
                    "title_quote": HOSTILE,
                    "confidence": "medium",
                },
                {
                    "statement_type": "commitment",
                    "title": "Send the budget",
                    "title_quote": "I'll send the budget",
                    "due_date": due,
                    "due_quote": "by Friday",
                    "confidence": "high",
                },
            ],
        }
    )


@pytest.fixture
def ai_browser(request, monkeypatch):
    model = FakeModelClient(reply)

    class Injected(AiSuggestionService):
        @classmethod
        def from_environment(cls, engine):
            return cls(engine, SETTINGS, model)

    monkeypatch.setattr(workspace_api, "AiSuggestionService", Injected)
    return (*request.getfixturevalue("login_browser"), model)


def watch_csp(page):
    messages = []
    page.on(
        "console",
        lambda m: messages.append(m.text) if "Content Security Policy" in m.text else None,
    )
    return messages


def open_inbox(page, origin, provider, name="AI workspace"):
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    page.get_by_role("button", name="Private inbox", exact=True).click()
    page.locator("#inbox-status").filter(has_not_text="Loading").wait_for()
    return workspace


def turn_on(page):
    from playwright.sync_api import expect

    page.get_by_role("button", name="Turn on AI suggestions", exact=True).click()
    expect(page.locator("#ai-status")).to_have_text(
        "AI suggestions are on. Paste text and choose Suggest tasks."
    )
    expect(page.get_by_label("Text to check for tasks", exact=True)).to_be_focused()


def test_hidden_when_off(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = watch_csp(page)
    open_inbox(page, origin, provider)
    expect(page.locator("#ai-panel")).to_be_hidden()
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    status = lb.fetch(page, "/api/v2/ai/settings", headers={"X-CSRF-Token": csrf})
    assert json.loads(status["text"]) == {"available": False}
    # A cookie read without the tab's CSRF header is refused.
    assert lb.fetch(page, "/api/v2/ai/settings")["status"] == 401
    assert csp == []


def test_consent_suggest_review_accept_and_turn_off(ai_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, model = ai_browser
    csp = watch_csp(page)
    open_inbox(page, origin, provider)
    panel = page.locator("#ai-panel")
    expect(panel).to_be_visible()
    expect(page.locator("#ai-disclosure")).to_have_text(
        "Sends the text you paste, or an imported email you choose, to Anthropic, the AI "
        "provider, to suggest tasks. An email includes its sender, date and subject. Nothing "
        "is sent until you choose to suggest tasks, and nothing becomes a task until you "
        "accept it. Suggestions can be wrong."
    )
    expect(page.locator("#ai-form")).to_be_hidden()
    turn_on(page)
    page.get_by_label("Text to check for tasks", exact=True).fill(TEXT)
    with page.expect_response(lambda r: r.url.endswith("/ai/task-suggestions")) as sent:
        page.get_by_role("button", name="Suggest tasks", exact=True).click()
    assert sent.value.status == 200
    expect(page.locator("#ai-status")).to_have_text(
        "2 suggestions added to your inbox. Review each before it becomes a task."
    )
    expect(page.get_by_label("Text to check for tasks", exact=True)).to_have_value("")
    expect(page.locator("#ai-usage")).to_have_text("1 of 20 requests used in the last 24 hours.")
    items = page.locator("#source-items li")
    expect(items).to_have_count(2)
    hostile = items.get_by_role("button").filter(has_text="Review")
    expect(hostile).to_have_attribute("dir", "auto")
    assert hostile.text_content() == HOSTILE
    expect(page.locator("#inbox-panel img")).to_have_count(0)
    assert page.evaluate("window.pwned") is None
    assert len(model.requests) == 1

    # Review the hostile suggestion literally, then accept the other one.
    hostile.click()
    expect(page.get_by_label("Suggested task title", exact=True)).to_have_value(HOSTILE)
    page.get_by_role("button", name="Close source details", exact=True).click()
    items.get_by_role("button", name="I'll send the budget", exact=True).click()
    expect(page.get_by_label("Suggested task title", exact=True)).to_have_value("Send the budget")
    due = (datetime.now(UTC).date() + timedelta(days=3)).isoformat()
    expect(page.get_by_label("Suggested due date", exact=True)).to_have_value(due)
    page.get_by_role("button", name="Accept and create task", exact=True).click()
    expect(page.locator("#proposal-feedback")).to_have_text("Private task created.")
    page.get_by_role("button", name="Open saved task", exact=True).click()
    expect(page.locator("#work-items")).to_contain_text("Send the budget")
    with pg[0].connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM work_items")).scalar_one() == 1

    page.get_by_role("button", name="Private inbox", exact=True).click()
    page.get_by_role("button", name="Turn off AI suggestions", exact=True).click()
    expect(page.locator("#ai-status")).to_have_text("AI suggestions are off. Nothing more is sent.")
    expect(page.locator("#ai-form")).to_be_hidden()
    expect(page.get_by_role("button", name="Turn on AI suggestions", exact=True)).to_be_focused()
    assert csp == []


@pytest.mark.parametrize(
    ("status", "headers", "message"),
    [
        (
            429,
            {"Retry-After": "7200"},
            "You can request 20 suggestions a day. Try again in about 2 hours.",
        ),
        (
            503,
            {"Retry-After": "864000"},
            "This month's AI budget is used up. Try again next month. Nothing was sent.",
        ),
        (503, {}, "AI suggestions are temporarily unavailable. Try again in a moment."),
        (502, {}, "The AI reply could not be used, so nothing was saved. Try again."),
    ],
)
def test_error_messages_keep_the_draft(ai_browser, status, headers, message):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, model = ai_browser
    open_inbox(page, origin, provider)
    turn_on(page)
    page.route(
        "**/ai/task-suggestions",
        lambda route: route.fulfill(
            status=status,
            headers=headers | {"Content-Type": "application/json"},
            body=json.dumps({"detail": "x"}),
        ),
    )
    page.get_by_label("Text to check for tasks", exact=True).fill(TEXT)
    page.get_by_role("button", name="Suggest tasks", exact=True).click()
    expect(page.locator("#ai-status")).to_have_text(message)
    expect(page.get_by_label("Text to check for tasks", exact=True)).to_have_value(TEXT)
    expect(page.get_by_role("button", name="Suggest tasks", exact=True)).to_be_enabled()
    assert model.requests == []


def test_lost_response_retry_reuses_the_request_id(ai_browser):
    from playwright.sync_api import Route, expect

    page, _, origin, provider, _, _, model = ai_browser
    open_inbox(page, origin, provider)
    turn_on(page)
    bodies = []

    def lose_after_server(route: Route) -> None:
        bodies.append(json.loads(route.request.post_data or "{}"))
        route.fetch()  # The server handles it, but the page never sees the answer.
        route.abort()

    page.route("**/ai/task-suggestions", lose_after_server)
    page.get_by_label("Text to check for tasks", exact=True).fill(TEXT)
    page.get_by_role("button", name="Suggest tasks", exact=True).click()
    expect(page.locator("#ai-status")).to_have_text(
        "Could not confirm the request. Your text is kept; choose Suggest tasks again to "
        "check it without sending it twice."
    )
    # Navigation stayed usable after the request finished.
    expect(page.get_by_role("button", name="Notes", exact=True)).to_be_enabled()
    page.unroute("**/ai/task-suggestions")
    with page.expect_response(lambda r: r.url.endswith("/ai/task-suggestions")) as retry:
        page.get_by_role("button", name="Suggest tasks", exact=True).click()
    assert retry.value.status == 409
    assert json.loads(retry.value.request.post_data)["request_id"] == bodies[0]["request_id"]
    expect(page.locator("#ai-status")).to_have_text(
        "This text was already sent. Refresh the inbox to see its suggestions."
    )
    assert len(model.requests) == 1


def test_navigation_is_locked_while_a_request_is_pending(ai_browser):
    from playwright.sync_api import Route, expect

    page, _, origin, provider, _, _, _ = ai_browser
    open_inbox(page, origin, provider)
    turn_on(page)
    held = []
    page.route("**/ai/task-suggestions", lambda route: held.append(route))
    page.get_by_label("Text to check for tasks", exact=True).fill(TEXT)
    page.get_by_role("button", name="Suggest tasks", exact=True).click()
    expect(page.get_by_role("button", name="Suggest tasks", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Notes", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Refresh inbox", exact=True)).to_be_disabled()
    route: Route = held[0]
    route.continue_()
    expect(page.locator("#ai-status")).to_contain_text("suggestions added")
    expect(page.get_by_role("button", name="Notes", exact=True)).to_be_enabled()


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE["414"], mobile.MOBILE_DARK],
    ids=["360", "414", "360-dark"],
)
def test_ai_panel_fits_phones_and_passes_axe(ai_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _ = ai_browser
    width = login_browser_context["viewport"]["width"]
    csp = watch_csp(page)
    open_inbox(page, origin, provider, mobile.LONG)
    mobile.check(page, "AI suggestions off", width)
    turn_on(page)
    page.get_by_label("Text to check for tasks", exact=True).fill(TEXT)
    page.get_by_role("button", name="Suggest tasks", exact=True).click()
    expect(page.locator("#ai-status")).to_contain_text("suggestions added")
    expect(page.locator("#source-items li")).to_have_count(2)
    mobile.check(page, "AI suggestions on", width)
    assert csp == []
