"""Suggest tasks from an imported email in Chromium, with a fake Google and model (0114)."""

import threading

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


# The page sees a failure at once, while the server goes on with the request.
DROP_NEXT_ANSWER = """() => {
    const real = window.fetch;
    window.fetch = (...request) => {
        window.fetch = real;
        void real(...request);
        return Promise.reject(new TypeError("connection lost"));
    };
}"""


def test_checking_a_running_request_never_sends_the_email_twice(email_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, model = email_browser
    import_one(page, origin, provider)
    started, finish = threading.Event(), threading.Event()

    def slowly(request):
        started.set()
        assert finish.wait(30)
        return reply(request)

    model.respond = slowly
    status = page.locator("#email-ai-status")
    try:
        page.evaluate(DROP_NEXT_ANSWER)
        ask_button(page).click()
        expect(status).to_contain_text("Could not confirm the request.")
        assert started.wait(10)
        for _ in range(2):
            with page.expect_response("**/ai/task-suggestions") as checked:
                ask_button(page).click()
            assert checked.value.status == 409
            expect(status).to_contain_text("Still working on this email.")
        # A refusal of a check says nothing about the first request.
        pattern = "**/ai/task-suggestions"
        page.route(pattern, lambda route: route.fulfill(status=503, json={"detail": "x"}))
        ask_button(page).click()
        expect(status).to_contain_text("temporarily unavailable")
        page.unroute(pattern)
        # Looking at another view does not forget the request.
        page.get_by_role("button", name="Notes", exact=True).click()
        page.get_by_role("button", name="Private inbox", exact=True).click()
        page.locator("#source-items button").click()
        ask_button(page).click()
        expect(status).to_contain_text("Still working on this email.")
    finally:
        finish.set()
    with pg[0].connect() as c:
        for _ in range(100):
            if c.execute(text("SELECT bool_and(settled_at IS NOT NULL) FROM ai_usage")).scalar():
                break
            c.rollback()
            page.wait_for_timeout(100)
    ask_button(page).click()
    expect(status).to_have_text("This email already has AI suggestions. They are shown here.")
    assert len(model.requests) == 1


def test_typing_is_never_replaced_by_arriving_or_switched_suggestions(email_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, model = email_browser
    import_one(page, origin, provider)
    page.get_by_role("button", name="Suggest task", exact=True).click()
    title = page.get_by_label("Suggested task title", exact=True)
    expect(title).to_be_editable()

    # The answer is lost, and the check's settings request is slow.
    pattern = "**/ai/task-suggestions"

    def lose(route):
        route.fetch()
        route.abort()

    page.route(pattern, lose)
    ask_button(page).click()
    expect(page.locator("#email-ai-status")).to_contain_text("Could not confirm the request.")
    page.unroute(pattern)
    waiting = []
    page.route("**/ai/settings", lambda route: waiting.append(route))
    with page.expect_request("**/ai/settings"):
        ask_button(page).click()
    expect(title).not_to_be_editable()
    waiting[0].continue_()
    page.unroute("**/ai/settings")
    buttons = choices(page).get_by_role("button")
    expect(buttons).to_have_count(3)
    expect(title).to_be_editable()

    # A partly typed date is not an input value yet, but switching would still drop it.
    due = page.locator("#proposal-due-date")
    due.evaluate("field => { field.value = ''; }")
    due.focus()
    page.keyboard.press("1")
    assert due.evaluate("field => field.validity.badInput")
    expect(buttons.nth(0)).to_be_disabled()
    expect(page.locator("#proposal-draft-hint")).to_have_text("Enter a complete due date.")
    assert len(model.requests) == 1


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


def test_a_proxy_timeout_and_a_failed_settings_check_still_find_the_suggestions(email_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _, model = email_browser
    import_one(page, origin, provider)
    pattern = "**/ai/task-suggestions"

    sent = []
    page.on(
        "request",
        lambda r: "/ai/task-suggestions" in r.url and sent.append(r.post_data_json["request_id"]),
    )

    def time_out(route):
        route.fetch()
        route.fulfill(status=504, content_type="text/html", body="Gateway timeout")

    page.route(pattern, time_out)
    ask_button(page).click()
    status = page.locator("#email-ai-status")
    expect(status).to_contain_text("Could not confirm the request.")
    page.unroute(pattern)
    page.route("**/ai/settings", lambda route: route.abort())
    ask_button(page).click()
    expect(status).to_have_text("This email already has AI suggestions. They are shown here.")
    expect(choices(page).get_by_role("button")).to_have_count(2)
    assert len(model.requests) == 1
    assert len(sent) == 2 and sent[0] == sent[1]

    # Another suggestion must not replace a partly typed date either.
    due = page.locator("#proposal-due-date")
    due.evaluate("field => { field.value = ''; }")
    due.focus()
    page.keyboard.press("1")
    assert due.evaluate("field => field.validity.badInput")
    expect(page.get_by_role("button", name="Suggest task", exact=True)).to_be_disabled()
