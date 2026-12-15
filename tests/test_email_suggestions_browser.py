"""Suggest tasks from an imported email in Chromium, with a fake Google and model (0114)."""

import pytest
import test_ai_suggestions_browser as ai
import test_gmail_browser as gm
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api import workspace_api
from flowpilot_api.ai_suggestions import AiSuggestionService, FakeModelClient, tool_reply
from sqlalchemy import text
from test_gmail_text import message, part

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context
gmail_browser = gm.gmail_browser

# Importing removes the direction override, so a faithful quote has none either.
HOSTILE = ai.HOSTILE.replace("\u202e", "")


def reply(request):
    answer = ai.reply(request)
    [(name, payload)] = answer.tool_calls
    payload["candidates"][0] |= {"title": HOSTILE, "title_quote": HOSTILE}
    return tool_reply(payload)


@pytest.fixture
def email_browser(monkeypatch, request):
    model = FakeModelClient(reply)

    class Injected(AiSuggestionService):
        @classmethod
        def from_environment(cls, engine):
            return cls(engine, ai.SETTINGS, model)

    monkeypatch.setattr(workspace_api, "AiSuggestionService", Injected)
    parts = request.getfixturevalue("gmail_browser")
    parts[-1].messages = {
        "a1": message(part("text/plain", ai.TEXT), Subject="Plans") | {"id": "a1"},
    }
    return (*parts, model)


def import_one(page, origin, provider, *, consent=True, name="Email workspace"):
    from playwright.sync_api import expect

    gm.connect(page, origin, provider, name)
    if consent:
        ai.turn_on(page)
    gm.import_button(page).click()
    expect(page.locator("#source-items li")).to_have_count(1)
    page.locator("#source-items button").click()
    expect(page.locator("#preview-reference")).to_have_text("gmail:a1")


def ask_button(page):
    return page.get_by_role("button", name="Suggest tasks with AI", exact=True)


def choices(page):
    return page.get_by_role("group", name="Suggestions from this email", exact=True)


def test_suggest_review_each_and_delete_prompt(email_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, model = email_browser
    csp = ai.watch_csp(page)
    import_one(page, origin, provider)
    expect(page.locator("#email-ai-disclosure")).to_contain_text("Anthropic")
    expect(page.locator("#email-ai-hint")).to_be_hidden()
    expect(choices(page)).to_be_hidden()
    assert model.requests == []  # Opening an email sends nothing.

    ask_button(page).click()
    status = page.locator("#email-ai-status")
    expect(status).to_have_text("2 suggestions added. Review each before it becomes a task.")
    expect(ask_button(page)).to_be_hidden()
    buttons = choices(page).get_by_role("button")
    expect(buttons).to_have_count(2)
    expect(buttons.nth(0)).to_have_attribute("aria-pressed", "true")
    expect(buttons.nth(0)).to_be_focused()
    expect(buttons.nth(0)).to_have_text(HOSTILE + " (Pending review)")
    assert page.locator("#inbox-panel img").count() == 0
    assert page.evaluate("window.pwned") is None

    # Choose the other one with the keyboard; focus stays on it.
    buttons.nth(1).focus()
    page.keyboard.press("Enter")
    title = page.get_by_label("Suggested task title", exact=True)
    expect(title).to_have_value("Send the budget")
    expect(buttons.nth(1)).to_be_focused()
    expect(buttons.nth(1)).to_have_attribute("aria-pressed", "true")

    # An unsaved change keeps the person on this suggestion.
    title.fill("Send the final budget")
    expect(buttons.nth(0)).to_be_disabled()
    page.get_by_role("button", name="Save suggestion changes", exact=True).click()
    expect(buttons.nth(1)).to_have_text("Send the final budget (Pending review)")
    expect(buttons.nth(0)).to_be_enabled()

    page.locator("#delete-source").click()
    expect(page.locator("#source-delete-prompt")).to_contain_text("task suggestions are deleted")
    page.get_by_role("button", name="Keep source", exact=True).click()

    page.get_by_role("button", name="Accept and create task", exact=True).click()
    expect(page.locator("#proposal-feedback")).to_have_text("Private task created.")
    expect(buttons.nth(1)).to_have_text("Send the final budget (Accepted)")
    expect(page.locator("#delete-source")).to_be_hidden()
    expect(page.locator("#source-items li span")).to_have_text("Pending review")

    # Reopening shows the suggestion that still needs a review.
    page.locator("#source-items button").click()
    expect(buttons).to_have_count(2)
    expect(buttons.nth(0)).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#delete-source")).to_be_hidden()
    assert len(model.requests) == 1 and csp == []


def test_consent_is_explained_and_other_sources_offer_nothing(email_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, model = email_browser
    import_one(page, origin, provider, consent=False)
    expect(page.locator("#email-ai-hint")).to_be_visible()
    expect(ask_button(page)).to_be_hidden()
    ai.turn_on(page)
    expect(ask_button(page)).to_be_visible()  # Without reopening the email.

    page.get_by_role("button", name="Add source", exact=True).click()
    for label, value in (("reference", "note-1"), ("summary", "Plain"), ("excerpt", "Text")):
        page.locator(f"#source-{label}").fill(value)
    page.locator("#source-form button[type=submit]").click()
    page.locator("#source-items button", has_text="Plain").click()
    expect(page.locator("#preview-reference")).to_have_text("note-1")
    expect(ask_button(page)).to_be_hidden()
    expect(choices(page)).to_be_hidden()
    assert model.requests == []


def test_nothing_found_and_a_lost_answer(email_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, model = email_browser
    import_one(page, origin, provider)
    model.respond = lambda _request: tool_reply({"abstain": True, "candidates": []})
    ask_button(page).click()
    status = page.locator("#email-ai-status")
    expect(status).to_have_text("No tasks found for you in this email.")
    expect(ask_button(page)).to_be_focused()

    # The server saved the suggestions, but the answer never arrived.
    model.respond = reply
    pattern = "**/ai/task-suggestions"

    def lose(route):
        route.fetch()
        route.abort()

    page.route(pattern, lose)
    ask_button(page).click()
    expect(status).to_contain_text("Could not confirm the request.")
    page.unroute(pattern)
    ask_button(page).click()
    expect(status).to_have_text("This email already has AI suggestions. They are shown here.")
    expect(choices(page).get_by_role("button")).to_have_count(2)
    assert len(model.requests) == 2
    with pg[0].connect() as connection:
        count = connection.execute(text("SELECT count(*) FROM task_proposals")).scalar_one()
    assert count == 2


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_email_suggestions_fit_phones_and_pass_axe(email_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, _ = email_browser
    width = login_browser_context["viewport"]["width"]
    import_one(page, origin, provider)
    expect(ask_button(page)).to_be_visible()
    mobile.check(page, "Email with the AI choice", width)
    ask_button(page).click()
    expect(choices(page).get_by_role("button")).to_have_count(2)
    mobile.check(page, "Email suggestions", width)
