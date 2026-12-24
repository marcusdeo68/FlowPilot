"""Reply to an imported email in Chromium, with a fake Google and a fake model (0127).

The page may only ever approve and save what it shows, and nothing sends email.
"""

import json
import re
import time

import pytest
import test_ai_suggestions_browser as ai
import test_gmail_browser as gm
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api import workspace_api
from flowpilot_api.ai_reply_draft import REPLY_TOOL_NAME
from flowpilot_api.ai_suggestions import (
    AiSuggestionService,
    FakeModelClient,
    ModelReply,
    ModelUnavailable,
)
from flowpilot_api.gmail_draft_client import DraftRefused, FakeGmailDraftClient
from flowpilot_api.gmail_drafts import GmailDraftConnectionService
from flowpilot_api.google_client import GoogleGrantExpired, GoogleNotFound, GoogleUnavailable
from sqlalchemy import text
from test_gmail_drafts import DSETTINGS, other_drafts
from test_gmail_text import message, part
from test_work_cards_browser import css, token

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context
gmail_browser = gm.gmail_browser

HOSTILE = gm.HOSTILE
TEXT = "Here is the plan."


class Reply:
    """The page with both connections, one imported email and its reply controls."""

    def __init__(self, parts, drafts, model, pg, *, still):
        self.still = still  # The test itself decides when the mouse moves.
        self.page, self.context, self.origin, self.provider = parts[:4]
        self.google, self.drafts, self.model, self.engine = parts[-1], drafts, model, pg[0]
        self.page.set_default_timeout(10_000)  # Fail fast: nothing here waits on a network.
        self.csp = ai.watch_csp(self.page)
        self.sent = []
        self.page.on(
            "request",
            lambda r: (
                self.sent.append((r.method, r.url.rsplit("/", 1)[1], r.post_data))
                if "/reply" in r.url and "/sources/" in r.url and r.method != "GET"
                else None
            ),
        )

    def look_away(self):
        """Move the mouse off the last button, as a hand does on its way to the next one.

        Playwright scrolls a button into view without the wheel and then puts the mouse on
        it, so two clicks in a row can land on the same point of the screen. The page
        ignores the second one if it scrolled itself in between, as it should.
        """
        self.page.mouse.move(0, 0)

    def button(self, name):
        if not self.still:
            self.look_away()
        return self.page.get_by_role("button", name=name, exact=True)

    def part(self, name):
        return self.page.locator("#reply-" + name)

    def sql(self, statement, **values):
        with self.engine.begin() as c:
            return c.execute(text(statement), values)

    def connect_drafts(self):
        self.button("Connect Gmail drafts").click()
        self.page.get_by_role("link", name="Allow").click()
        self.button("Finish connecting Gmail drafts").click()
        self.page.wait_for_url(self.origin + "/api/v2/workspace")
        lb.wait_for_workspace_list(self.page)
        self.inbox()

    def inbox(self):
        mobile.view(self.page, "Private inbox")
        # The status line is empty, so not visible, once emails are listed.
        self.page.locator("#inbox-status").filter(has_not_text="Loading").wait_for(state="attached")

    def open(self, index=0):
        self.page.locator("#source-items button").nth(index).click()
        self.page.locator("#preview-reference").filter(has_text="gmail:").wait_for()

    def start(self, name="Reply workspace", drafts=True, imported=1):
        from playwright.sync_api import expect

        gm.connect(self.page, self.origin, self.provider, name)
        if drafts:
            self.connect_drafts()
        gm.import_button(self.page).click()
        expect(self.page.locator("#source-items li")).to_have_count(imported)
        self.open()

    def prepare(self):
        from playwright.sync_api import expect

        self.look_away()
        self.button("Prepare reply").click()
        expect(self.part("status")).to_contain_text("Reply ready.")

    def write(self, body=TEXT):
        from playwright.sync_api import expect

        self.part("body").fill(body)
        self.look_away()
        self.button("Save text").click()
        expect(self.part("status")).to_contain_text("Saved your text.")

    def approve(self):
        from playwright.sync_api import expect

        self.look_away()
        self.button("Approve reply").click()
        expect(self.part("state")).to_contain_text("Approved until")

    def approved(self, **options):
        self.start(**options)
        self.prepare()
        self.write()
        self.approve()

    def save(self):
        self.look_away()
        self.button("Save as Gmail draft").click()

    def quiet(self):
        """Let the two minutes in which Google may still finish pass."""
        self.sql("UPDATE reply_drafts SET attempt_started_at=attempt_started_at - interval '3 min'")

    def reopen(self):
        self.button("Close source details").click()
        self.open()

    def saves(self):
        return [json.loads(body) for _, last, body in self.sent if last == "save"]


def answer(body=TEXT, *, abstain=False):
    return ModelReply([(REPLY_TOOL_NAME, {"abstain": abstain, "body": body})], "tool_use", 900, 90)


# After each step the buttons rest for a second. Tests about gestures and timing wait for
# all of it (``real_pause``). The others meet the same pauses, but short ones. Playwright's
# fake clock does not fit here: the page compares its clock with the time of real events.
SHORT_PAUSE = """
  const wait = window.setTimeout.bind(window);
  window.setTimeout = (act, ms, ...args) => wait(act, ms === 1000 ? 50 : ms, ...args);
"""


@pytest.fixture
def real_pause():
    """Ask for the page's own pause and a mouse that stays where it is, see ``build``."""


def build(request, monkeypatch, pg, *, drafts_on=True, ai_on=False):
    drafts = FakeGmailDraftClient(email='<b onclick="x">mail</b>@example.com')
    model = FakeModelClient(lambda _request: answer())

    class Drafts(GmailDraftConnectionService):
        @classmethod
        def from_environment(cls, engine, origin, *, hosted):
            return cls(engine, DSETTINGS, origin=origin, client=drafts)

    class Ai(AiSuggestionService):
        @classmethod
        def from_environment(cls, engine):
            return cls(engine, ai.SETTINGS, model)

    if drafts_on:
        monkeypatch.setattr(workspace_api, "GmailDraftConnectionService", Drafts)
    if ai_on:
        monkeypatch.setattr(workspace_api, "AiSuggestionService", Ai)
        monkeypatch.setenv("FLOWPILOT_AI_REPLIES", "1")
    parts = request.getfixturevalue("gmail_browser")
    real = "real_pause" in request.fixturenames
    if not real:
        parts[0].add_init_script(SHORT_PAUSE)
    parts[-1].messages = {
        "a1": message(
            part("text/plain", "Can you send the plan?"),
            Subject="Plans " + HOSTILE,
            From="Ana <ana@example.com>",
            **{"Message-ID": "<orig@mail.example>"},
        )
        | {"id": "a1", "threadId": "t1"}
    }
    return Reply(parts, drafts, model, pg, still=real)


@pytest.fixture
def reply(request, monkeypatch, pg):
    return build(request, monkeypatch, pg)


@pytest.fixture
def ai_reply(request, monkeypatch, pg):
    return build(request, monkeypatch, pg, ai_on=True)


def lose(page, pattern, *, status=None, content_type="text/html", times=1):
    """Let the server act, then lose or replace its answer."""

    def handle(route):
        route.fetch()
        if status is None:
            route.abort()
        else:
            detail = json.dumps({"detail": "x"}) if "json" in content_type else "<h1>Gateway</h1>"
            route.fulfill(status=status, content_type=content_type, body=detail)

    page.route(pattern, handle, times=times)


# Showing and hiding


def test_hidden_while_drafts_are_off(request, monkeypatch, pg):
    from playwright.sync_api import expect

    off = build(request, monkeypatch, pg, drafts_on=False)
    off.start(drafts=False)
    expect(off.page.locator("#suggest-task")).to_be_visible()
    expect(off.part("panel")).to_be_hidden()
    expect(off.page.locator("#gmaildraft-panel")).to_be_hidden()
    assert off.sent == [] and off.csp == []


def test_other_sources_and_read_only_roles_have_no_reply(reply):
    from playwright.sync_api import expect

    reply.start()
    expect(reply.button("Prepare reply")).to_be_enabled()
    reply.button("Add source").click()
    for label, value in (("reference", "note-1"), ("summary", "Plain"), ("excerpt", "Text")):
        reply.page.locator(f"#source-{label}").fill(value)
    reply.button("Save source").click()
    reply.page.locator("#source-items button", has_text="Plain").click()
    expect(reply.page.locator("#preview-reference")).to_have_text("note-1")
    expect(reply.part("panel")).to_be_hidden()
    # A second owner keeps the workspace valid while this person becomes an observer.
    reply.sql("ALTER TABLE memberships DISABLE TRIGGER ALL")
    reply.sql("UPDATE memberships SET role='observer'")
    reply.sql("ALTER TABLE memberships ENABLE TRIGGER ALL")
    reply.page.reload()
    lb.wait_for_workspace_list(reply.page)
    reply.inbox()
    reply.page.locator("#source-items button", has_text="Plans").click()
    expect(reply.page.locator("#preview-reference")).to_have_text("gmail:a1")
    expect(reply.part("panel")).to_be_hidden()


def test_connect_shows_the_notice_and_disconnect_keeps_gmail(reply):
    from playwright.sync_api import expect

    reply.start(drafts=False)
    expect(reply.part("connect-hint")).to_have_text("Connect Gmail drafts below first.")
    expect(reply.button("Prepare reply")).to_be_disabled()
    expect(reply.page.locator("#gmaildraft-disclosure")).to_contain_text(
        "allows sending and changing email"
    )
    reply.connect_drafts()
    state = reply.page.locator("#gmaildraft-state")
    expect(state).to_have_text('Connected as <b onclick="x">mail</b>@example.com.')
    reply.open()
    expect(reply.part("connect-hint")).to_be_hidden()
    reply.button("Disconnect Gmail drafts").click()
    expect(state).to_contain_text("Gmail drafts disconnected.")
    expect(reply.page.locator("#gmaildraft-import-status")).to_contain_text("stay in Gmail")
    expect(reply.button("Prepare reply")).to_be_disabled()
    expect(reply.page.locator("#gmail-state")).to_contain_text("Connected as")
    assert len(reply.drafts.revoked) == 1 and reply.google.revoked == [] and reply.csp == []


# The whole path, and what an approval covers


@pytest.mark.usefixtures("real_pause")
def test_prepare_write_approve_and_save_one_draft_with_the_keyboard(reply):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    notice = reply.part("notice")
    expect(notice).to_contain_text("FlowPilot never sends email.")
    expect(reply.button("Prepare reply")).to_be_enabled()
    reply.button("Prepare reply").focus()
    page.keyboard.press("Enter")
    expect(reply.part("body")).to_be_focused()
    expect(reply.part("to")).to_have_text("ana@example.com")
    expect(reply.part("subject")).to_have_text("Re: Plans " + HOSTILE)
    expect(reply.part("state")).to_have_text("Write your reply.")
    expect(reply.button("Approve reply")).to_be_disabled()
    page.keyboard.type(HOSTILE)
    expect(reply.part("state")).to_have_text("Save the text before approving.")
    expect(reply.button("Save text")).to_be_enabled()
    page.keyboard.press("Tab")
    expect(reply.button("Save text")).to_be_focused()
    page.keyboard.press("Enter")
    # Each step ends on the state, not on the next button; Tab and Enter take the next one.
    expect(reply.part("state")).to_be_focused()
    expect(reply.button("Approve reply")).to_be_enabled()
    page.keyboard.press("Tab")
    expect(reply.button("Approve reply")).to_be_focused()
    page.keyboard.press("Enter")
    expect(reply.part("state")).to_contain_text("Approved until")
    expect(reply.part("state")).to_be_focused()
    expect(reply.button("Save as Gmail draft")).to_be_enabled()
    page.keyboard.press("Tab")
    expect(reply.button("Save as Gmail draft")).to_be_focused()
    expect(reply.part("state")).to_contain_text("Nothing is in Gmail yet.")
    assert reply.drafts.creates == 0
    page.keyboard.press("Enter")
    expect(reply.part("status")).to_have_text("Saved as a draft in Gmail. Nothing was sent.")
    expect(reply.part("state")).to_be_focused()
    expect(reply.part("state")).to_contain_text("Saved in your Gmail drafts.")
    expect(reply.part("body")).not_to_be_editable()
    expect(notice).to_be_visible()
    assert reply.drafts.creates == 1
    assert page.locator("#inbox-panel img, #reply-panel b").count() == 0
    assert reply.csp == []


def test_approval_covers_exactly_what_is_shown(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.write()
    reply.approve()
    shown = reply.sql("SELECT version FROM reply_drafts").scalar_one()
    sent = json.loads(next(body for _, last, body in reply.sent if last == "approve"))
    assert sent["version"] == shown and re.fullmatch("[0-9a-f]{64}", sent["payload_sha256"])

    save, state = reply.button("Save as Gmail draft"), reply.part("state")
    reply.part("body").fill(TEXT + " More")
    expect(state).to_have_text("You changed the text. Save it, then approve it again.")
    expect(save).to_be_disabled()
    reply.part("body").fill(TEXT)  # The approved text again, so the approval still fits.
    expect(state).to_contain_text("Approved until")
    expect(save).to_be_enabled()
    reply.write(TEXT + " More")
    expect(save).to_be_hidden()
    reply.approve()
    reply.save()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")
    [first] = reply.saves()
    assert first["version"] == shown + 1 and reply.drafts.creates == 1


CHANGED = """UPDATE reply_drafts SET body='From another tab', version=version+1,
    state='editing', approval_id=NULL"""


def test_a_change_in_another_tab_is_never_approved_unseen(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.write()
    reply.sql(CHANGED)
    reply.button("Approve reply").click()
    expect(reply.part("status")).to_contain_text("The latest version is shown; review it again.")
    expect(reply.part("body")).to_have_value("From another tab")
    assert reply.sql("SELECT state FROM reply_drafts").scalar_one() == "editing"


@pytest.mark.parametrize("keep_mine", [True, False])
def test_a_change_in_another_tab_never_replaces_typed_text(reply, keep_mine):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.write()
    reply.sql(CHANGED)
    body = reply.part("body")
    body.fill("Mine")
    reply.button("Save text").click()
    expect(reply.part("status")).to_contain_text("Your text is kept")
    expect(body).to_have_value("Mine")
    expect(reply.part("other-text")).to_have_text("From another tab")
    if keep_mine:
        reply.write("Mine")
    else:
        reply.button("Use the saved text").click()
        expect(body).to_have_value("From another tab")
        expect(reply.part("state")).to_be_focused()
    expect(reply.part("other")).to_be_hidden()
    stored = reply.sql("SELECT body FROM reply_drafts").scalar_one()
    assert stored == ("Mine" if keep_mine else "From another tab")


def test_an_expired_approval_can_be_given_again(reply):
    from playwright.sync_api import expect

    reply.approved()
    reply.sql("ALTER TABLE reply_draft_approvals DISABLE TRIGGER ALL")
    reply.sql(
        "UPDATE reply_draft_approvals SET approved_at=approved_at - interval '1 hour',"
        " expires_at=expires_at - interval '1 hour'"
    )
    reply.sql("ALTER TABLE reply_draft_approvals ENABLE TRIGGER ALL")
    reply.save()
    expect(reply.part("status")).to_contain_text("The approval expired.")
    expect(reply.button("Save as Gmail draft")).to_be_hidden()
    reply.button("Approve again").click()
    expect(reply.part("state")).to_contain_text("Approved until")
    reply.save()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")
    first, second = reply.saves()
    assert first["request_id"] != second["request_id"] and reply.drafts.creates == 1


# Lost answers, uncertain saves and failures


@pytest.mark.parametrize(
    ("status", "kind"), [(None, ""), (504, "text/html"), (503, "application/json")]
)
def test_a_lost_save_that_worked_is_shown_as_saved(reply, status, kind):
    from playwright.sync_api import expect

    reply.approved()
    lose(reply.page, "**/reply/save", status=status, content_type=kind)
    reply.save()
    expect(reply.part("status")).to_have_text("Saved as a draft in Gmail. Nothing was sent.")
    assert reply.drafts.creates == 1


def test_a_lost_save_keeps_its_request_id_until_it_is_known(reply):
    from playwright.sync_api import expect

    reply.approved()
    lose(reply.page, "**/reply/save")
    # Reading the reply fails too, so the page still shows it as approved.
    reply.page.route("**/reply", lambda route: route.abort(), times=1)
    reply.save()
    expect(reply.part("status")).to_contain_text("It will not make a second draft.")
    reply.save()
    expect(reply.part("status")).to_have_text("Saved as a draft in Gmail. Nothing was sent.")
    first, second = reply.saves()
    assert first["request_id"] == second["request_id"] and reply.drafts.creates == 1


def test_a_double_click_saves_once_and_a_running_save_can_be_checked(reply):
    from playwright.sync_api import expect

    reply.approved()
    reply.button("Save as Gmail draft").dblclick()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")
    assert len(reply.saves()) == 1

    reply.sql(
        "UPDATE reply_drafts SET state='saving', saved_at=NULL, provider_draft_id=NULL,"
        " provider_message_id=NULL, threaded=NULL, attempt_started_at=now()"
    )
    reply.reopen()
    expect(reply.part("state")).to_have_text("Still saving to Gmail.")
    expect(reply.part("delete")).to_be_hidden()
    reply.button("Check again").click()
    expect(reply.part("status")).to_contain_text("Still saving this draft.")
    reply.quiet()
    reply.button("Check again").click()
    expect(reply.part("state")).to_contain_text("may or may not be in Gmail")
    expect(reply.button("Check Gmail")).to_be_enabled()


@pytest.mark.parametrize("found", [True, False])
def test_an_uncertain_save_offers_check_gmail_before_delete(reply, found):
    from playwright.sync_api import expect

    reply.drafts.lose_answer = True
    reply.approved()
    if not found:  # The answer is lost too, so only reading the reply shows the outcome.
        lose(reply.page, "**/reply/save")
    reply.save()
    expect(reply.part("status")).to_have_text("Could not confirm whether Gmail saved the draft.")
    expect(reply.part("state")).to_contain_text("You can check in about 2 minutes.")
    expect(reply.button("Check Gmail")).to_be_disabled()
    expect(reply.part("delete")).to_be_disabled()

    reply.quiet()
    reply.reopen()
    check = reply.button("Check Gmail")
    expect(check).to_be_enabled()
    order = reply.page.evaluate(
        "document.querySelector('#reply-check').compareDocumentPosition("
        "document.querySelector('#reply-delete')) & Node.DOCUMENT_POSITION_FOLLOWING"
    )
    assert order
    reply.part("delete").click()
    expect(reply.page.locator("#reply-delete-prompt")).to_contain_text("Choose Check Gmail first")
    reply.page.keyboard.press("Escape")
    expect(reply.part("delete")).to_be_focused()

    reply.drafts.hidden = not found
    check.click()
    status = reply.part("status")
    if found:
        expect(status).to_have_text("Saved as a draft in Gmail. Nothing was sent.")
        return
    expect(status).to_contain_text("The draft is not in Gmail.")
    # The same version is approved again: a new save, never the old request's answer.
    reply.drafts.hidden = reply.drafts.lose_answer = False
    reply.button("Approve again").click()
    expect(reply.part("state")).to_contain_text("Approved until")
    reply.save()
    expect(status).to_have_text("Saved as a draft in Gmail. Nothing was sent.")
    first, second = reply.saves()
    assert first["version"] == second["version"] and first["request_id"] != second["request_id"]
    assert reply.drafts.creates == 1  # The earlier draft was found, not made twice.


@pytest.mark.usefixtures("real_pause")
def test_the_wait_before_checking_ends_on_the_page(reply):
    from playwright.sync_api import expect

    reply.drafts.lose_answer = True
    reply.approved()
    reply.save()
    expect(reply.button("Check Gmail")).to_be_disabled()
    reply.sql("UPDATE reply_drafts SET attempt_started_at=now() - interval '117 seconds'")
    reply.reopen()
    expect(reply.part("status")).to_have_text("You can check Gmail now.", timeout=8000)
    expect(reply.button("Check Gmail")).to_be_enabled()


def test_too_many_drafts_to_check_stays_uncertain(reply):
    from playwright.sync_api import expect

    reply.drafts.lose_answer = True
    reply.approved()
    reply.save()
    expect(reply.part("status")).to_contain_text("Could not confirm")
    reply.quiet()
    reply.drafts.hidden = True
    other_drafts(reply, 31)
    reply.reopen()
    reply.button("Check Gmail").click()
    expect(reply.part("status")).to_contain_text("There are too many drafts to check.")
    expect(reply.button("Check Gmail")).to_be_enabled()


def test_a_refused_draft_can_be_approved_and_saved_again(reply):
    from playwright.sync_api import expect

    reply.drafts.create_error = DraftRefused("refused")
    reply.approved()
    reply.save()
    expect(reply.part("status")).to_have_text("Could not save the draft in Gmail.")
    expect(reply.part("state")).to_contain_text("This attempt did not save a draft.")
    reply.drafts.create_error = None
    reply.button("Approve again").click()
    reply.save()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")


def test_an_expired_connection_offers_connect_again(reply):
    from playwright.sync_api import expect

    reply.approved()
    reply.drafts.refresh_error = GoogleGrantExpired("invalid_grant")
    reply.save()
    expect(reply.part("status")).to_have_text("Could not save the draft in Gmail.")
    expect(reply.part("connect-hint")).to_contain_text("Connect again below")
    expect(reply.page.locator("#gmaildraft-connect")).to_have_text("Connect again")


# Preparing, writing and keeping text


@pytest.mark.parametrize("case", ["account", "gone", "down", "address", "lost"])
def test_each_way_preparing_ends(reply, case):
    from playwright.sync_api import expect

    if case == "account":
        reply.drafts.email = "other@example.com"
    if case == "address":
        reply.google.messages["a1"]["payload"]["headers"] = [
            {"name": "From", "value": "undisclosed:;"},
            {"name": "Subject", "value": "Plans"},
        ]
    reply.start()
    if case == "gone":
        reply.google.get_errors["a1"] = GoogleNotFound("gone")
    if case == "down":
        reply.google.get_errors["a1"] = GoogleUnavailable("down")
    if case == "lost":
        lose(reply.page, "**/reply")
    reply.button("Prepare reply").click()
    expected = {
        "account": "connected to different accounts",
        "gone": "This email is no longer in the connected Gmail.",
        "down": "Gmail drafts are temporarily unavailable.",
        "address": "no single address to reply to. Reply from Gmail.",
        "lost": "Reply ready.",
    }[case]
    expect(reply.part("status")).to_contain_text(expected)
    if case != "lost":
        expect(reply.button("Prepare reply")).to_be_enabled()


@pytest.mark.parametrize(
    ("status", "headers", "shown"),
    [
        (422, {}, "Could not save this text."),
        (429, {"Retry-After": "60"}, "too many requests. Try again in about 1 minute."),
        (503, {}, "Gmail drafts are temporarily unavailable."),
        (None, {}, "It is still here; save it again."),
    ],
)
def test_a_failed_text_save_keeps_the_text(reply, status, headers, shown):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()

    def fail(route):
        if route.request.method != "PUT":
            route.fallback()
        elif status is None:
            route.abort()
        else:
            body = json.dumps({"detail": [{"input": "secret"}]})
            route.fulfill(
                status=status, headers=headers, content_type="application/json", body=body
            )

    reply.page.route("**/reply", fail)
    reply.part("body").fill("Keep me")
    reply.button("Save text").click()
    expect(reply.part("status")).to_contain_text(shown)
    expect(reply.part("panel")).not_to_contain_text("secret")
    expect(reply.part("body")).to_have_value("Keep me")
    reply.page.unroute("**/reply")
    reply.write("Keep me")


def test_a_reply_that_cannot_be_read_can_be_checked_again(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.page.route("**/reply", lambda route: route.abort(), times=1)
    reply.reopen()
    expect(reply.part("status")).to_contain_text("Could not load the reply.")
    expect(reply.button("Prepare reply")).to_be_hidden()
    reply.button("Check again").click()
    expect(reply.part("to")).to_have_text("ana@example.com")
    expect(reply.part("state")).to_be_focused()


def test_unsaved_text_survives_moving_around(reply):
    from playwright.sync_api import expect

    reply.google.messages["a2"] = message(
        part("text/plain", "Two"), Subject="Second", From="Bo <bo@example.com>"
    ) | {"id": "a2", "threadId": "t2"}
    reply.start(imported=2)
    reply.prepare()
    body = reply.part("body")
    body.fill("Not saved yet")
    first = reply.page.locator("#source-items button").first.inner_text()
    reply.sql("UPDATE provider_connections SET last_import_at=NULL")
    reply.google.messages["a3"] = message(part("text/plain", "3"), Subject="Third") | {"id": "a3"}
    gm.import_button(reply.page).click()  # New email arrives; nothing open is closed.
    expect(reply.page.locator("#inbox-feedback")).to_have_text(
        "Refresh the inbox to see what changed."
    )
    expect(body).to_have_value("Not saved yet")
    reply.open(1)
    expect(reply.button("Prepare reply")).to_be_visible()
    expect(body).to_be_hidden()
    reply.open(0)
    expect(body).to_have_value("Not saved yet")
    expect(reply.part("status")).to_have_text("Your unsaved text was restored.")
    mobile.view(reply.page, "Notes")
    reply.inbox()
    reply.page.locator("#source-items button", has_text=first).click()
    expect(body).to_have_value("Not saved yet")


def test_leaving_and_signing_out_warn_about_unsaved_text(reply):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.part("body").fill("Not saved yet")
    seen = []

    def answer_dialog(dialog):
        seen.append(dialog.type)
        dialog.dismiss() if len(seen) < 3 else dialog.accept()

    page.on("dialog", answer_dialog)
    page.evaluate("setTimeout(() => { location.href = '/api/v2/help'; }, 0)")
    page.wait_for_function("true")
    expect(reply.part("body")).to_have_value("Not saved yet")
    lb.open_navigation(page)
    reply.button("Sign out").click()
    expect(reply.part("body")).to_have_value("Not saved yet")
    reply.button("Sign out").click()
    expect(page.locator("#session-status")).to_contain_text("signed out")
    assert seen == ["beforeunload", "confirm", "confirm"]
    expect(reply.part("body")).to_have_value("")


def test_an_expired_session_clears_the_text_and_says_so(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.part("body").fill("Private words")
    reply.page.route(
        "**/reply",
        lambda route: route.fulfill(
            status=401, content_type="application/json", body='{"detail":"x"}'
        ),
    )
    reply.button("Save text").click()
    expect(reply.page.locator("#session-status")).to_contain_text("Unsaved reply text was cleared.")
    expect(reply.part("body")).to_have_value("")


def test_an_answer_that_arrives_after_an_expired_session_changes_nothing(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    held = []
    reply.page.route("**/reply", lambda route: held.append(route), times=1)
    reply.part("body").fill("Private words")
    reply.button("Save text").click()
    expect(reply.part("status")).to_have_text("Saving your text…")
    expect(reply.part("body")).not_to_be_editable()
    expect(reply.button("Close source details")).to_be_disabled()
    reply.page.evaluate("signedOut('Synthetic end.')")
    held[0].continue_()
    reply.page.wait_for_timeout(300)
    expect(reply.part("panel")).to_be_hidden()
    expect(reply.part("body")).to_have_value("")
    expect(reply.part("status")).to_have_text("")


def test_text_is_kept_when_the_reply_was_deleted_elsewhere(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.part("body").fill("Still mine")
    reply.sql("DELETE FROM reply_drafts")
    reply.button("Save text").click()
    expect(reply.part("status")).to_contain_text("Your text is still here, but it is not saved.")
    expect(reply.part("body")).to_have_value("Still mine")
    reply.button("Prepare reply").click()
    expect(reply.part("status")).to_contain_text("Your text is kept; save it to continue.")
    reply.write("Still mine")


# Deleting


def test_delete_the_reply_then_the_email(reply):
    from playwright.sync_api import expect

    reply.approved()
    reply.part("delete").click()
    expect(reply.button("Keep reply")).to_be_focused()
    expect(reply.button("Save as Gmail draft")).to_be_disabled()
    reply.button("Delete reply").click()
    expect(reply.part("status")).to_have_text("Deleted the reply from FlowPilot.")
    expect(reply.part("heading")).to_be_focused()

    reply.prepare()
    reply.write()
    reply.approve()
    reply.save()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")
    reply.page.locator("#delete-source").click()
    prompt = reply.page.locator("#source-delete-prompt")
    expect(prompt).to_contain_text("A draft already saved in Gmail stays there.")
    expect(reply.part("delete")).to_be_disabled()
    reply.button("Keep source").click()
    reply.part("delete").click()
    expect(reply.page.locator("#reply-delete-prompt")).to_contain_text("The draft stays in Gmail.")
    reply.button("Delete reply").click()
    expect(reply.part("status")).to_contain_text("A draft in Gmail stays there.")
    assert len(reply.drafts.drafts) == 1


# AI


def turn_on(reply):
    from playwright.sync_api import expect

    expect(reply.part("ai-disclosure")).to_contain_text("Anthropic")
    reply.button("Turn on AI replies").click()
    expect(reply.part("state")).to_be_focused()


def test_the_ai_writes_only_after_its_own_consent(ai_reply):
    from playwright.sync_api import expect

    ai_reply.model.respond = lambda _request: answer(TEXT)
    ai_reply.start()
    expect(ai_reply.part("ai")).to_be_hidden()  # There is no reply to write yet.
    ai_reply.prepare()
    expect(ai_reply.button("Write with AI")).to_be_hidden()
    turn_on(ai_reply)
    assert ai_reply.model.requests == []
    ai_reply.part("body").fill("x")
    expect(ai_reply.button("Write with AI")).to_be_hidden()
    ai_reply.part("body").fill("")
    ai_reply.button("Write with AI").click()
    expect(ai_reply.part("status")).to_contain_text("Check every word before you approve it.")
    expect(ai_reply.part("body")).to_have_value(TEXT)
    expect(ai_reply.part("body")).to_be_focused()
    expect(ai_reply.part("state")).to_contain_text("The AI wrote this text.")
    assert len(ai_reply.model.requests) == 1 and ai_reply.drafts.creates == 0
    ai_reply.button("Turn off AI replies").click()
    expect(ai_reply.part("status")).to_have_text("AI replies are off.")
    expect(ai_reply.part("ai")).to_be_hidden()
    ai_reply.approve()
    ai_reply.save()
    expect(ai_reply.part("status")).to_contain_text("Nothing was sent.")
    assert ai_reply.csp == []


def test_ai_replies_stay_hidden_when_only_they_are_off(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    expect(reply.part("ai")).to_be_hidden()


def test_ai_answers_that_change_nothing_are_explained(ai_reply):
    from playwright.sync_api import expect

    model, status = ai_reply.model, ai_reply.part("status")
    ai_reply.start()
    ai_reply.prepare()
    turn_on(ai_reply)

    def unavailable(_request):
        raise ModelUnavailable("timeout")

    for respond, shown in (
        (lambda _r: answer("", abstain=True), "Write the reply yourself."),
        (lambda _r: answer("See https://evil.example/x"), "could not be used"),
        (unavailable, "Could not reach the AI."),
    ):
        model.respond = respond
        ai_reply.button("Write with AI").click()
        expect(status).to_contain_text(shown)
        expect(ai_reply.part("body")).to_have_value("")
    assert len(model.requests) == 3


@pytest.mark.parametrize(
    ("status", "headers", "shown"),
    [
        (429, {"Retry-After": "7200"}, "daily limit for AI requests. Try again in about 2 hours."),
        (503, {"Retry-After": "900000"}, "budget is used up. Try again next month."),
        (422, {}, "Check your device's date"),
    ],
)
def test_ai_limits_say_when_to_try_again(ai_reply, status, headers, shown):
    from playwright.sync_api import expect

    ai_reply.start()
    ai_reply.prepare()
    turn_on(ai_reply)
    ai_reply.page.route(
        "**/reply/ai-draft",
        lambda route: route.fulfill(
            status=status, headers=headers, content_type="application/json", body='{"detail":"x"}'
        ),
    )
    ai_reply.button("Write with AI").click()
    expect(ai_reply.part("status")).to_contain_text(shown)


def test_a_lost_ai_answer_is_not_asked_twice(ai_reply):
    from playwright.sync_api import expect

    ai_reply.start()
    ai_reply.prepare()
    turn_on(ai_reply)
    lose(ai_reply.page, "**/reply/ai-draft")
    ai_reply.page.route("**/reply", lambda route: route.abort(), times=1)
    ai_reply.button("Write with AI").click()
    expect(ai_reply.part("status")).to_contain_text("without sending the email twice")
    ai_reply.button("Write with AI").click()
    expect(ai_reply.part("body")).to_have_value(TEXT)
    ids = [json.loads(b)["request_id"] for _, last, b in ai_reply.sent if last == "ai-draft"]
    assert len(ids) == 2 and len(set(ids)) == 1 and len(ai_reply.model.requests) == 1


def test_consent_withdrawn_elsewhere_shows_the_notice_again(ai_reply):
    from playwright.sync_api import expect

    ai_reply.start()
    ai_reply.prepare()
    turn_on(ai_reply)
    ai_reply.sql("DELETE FROM ai_reply_consents")
    ai_reply.button("Write with AI").click()
    expect(ai_reply.part("status")).to_have_text("Turn on AI reply drafts first.")
    expect(ai_reply.button("Turn on AI replies")).to_be_visible()
    assert ai_reply.model.requests == []


# Phones


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_the_reply_fits_phones_and_passes_axe(ai_reply, login_browser_context):
    from playwright.sync_api import expect

    page, width = ai_reply.page, login_browser_context["viewport"]["width"]
    ai_reply.drafts.lose_answer = True
    ai_reply.start(name=mobile.LONG)
    mobile.check(page, "No reply", width)
    ai_reply.prepare()
    expect(ai_reply.part("ai-disclosure")).to_be_visible()
    mobile.check(page, "AI notice", width)
    ai_reply.write("x" * 400)
    ai_reply.sql(CHANGED)
    ai_reply.part("body").fill("y" * 300)
    ai_reply.button("Save text").click()
    expect(ai_reply.part("other")).to_be_visible()
    mobile.check(page, "Changed elsewhere", width)
    ai_reply.button("Use the saved text").click()
    ai_reply.approve()
    ai_reply.save()
    expect(ai_reply.part("state")).to_contain_text("may or may not")
    mobile.check(page, "Uncertain", width)


# The strip board look (0135)


def suggest(reply):
    """Open a task suggestion for the same email, ready to accept."""
    reply.button("Suggest task").click()
    reply.page.get_by_label("Suggested task title").fill("Send Ana the plan")
    reply.button("Save suggestion changes").click()
    reply.page.locator("#accept-proposal:enabled").wait_for()


def test_the_next_step_is_the_only_filled_button(ai_reply):
    from playwright.sync_api import expect

    page = ai_reply.page

    def next_is(*names):
        ai_reply.look_away()  # A button under the mouse has another fill.
        expect(page.locator("#reply-panel")).not_to_have_attribute("data-state", "saving")
        page.wait_for_function(
            "names => JSON.stringify(names) === JSON.stringify("
            "[...document.querySelectorAll('#inbox-panel button')].filter(b =>"
            " b.checkVisibility() && FILLS.has(getComputedStyle(b).backgroundColor))"
            ".map(b => b.textContent))",
            arg=list(names),
        )

    ai_reply.start(drafts=False)
    # The fills of the main button and of a deletion, as this browser writes them.
    page.evaluate(FILLS)
    next_is("Add source")  # Preparing is not possible before connecting.
    ai_reply.connect_drafts()
    ai_reply.open()
    page.evaluate(FILLS)
    next_is("Prepare reply")
    suggest(ai_reply)
    next_is("Accept and create task")
    ai_reply.prepare()  # From here on the person is writing a reply.
    next_is("Save text")
    ai_reply.button("Turn on AI replies").click()
    expect(ai_reply.button("Write with AI")).to_be_enabled()
    next_is("Save text")  # Sending the email to the AI is offered, never urged.
    ai_reply.write()
    next_is("Approve reply")
    ai_reply.approve()
    next_is("Save as Gmail draft")
    ai_reply.part("body").fill("Another text")
    next_is("Save text")
    ai_reply.sql(CHANGED)
    ai_reply.button("Save text").click()
    expect(ai_reply.part("other")).to_be_visible()
    next_is()  # Two texts: only the person can choose.
    ai_reply.button("Use the saved text").click()
    next_is("Approve reply")
    ai_reply.button("Delete reply…").click()
    next_is("Delete reply")
    ai_reply.button("Keep reply").click()
    ai_reply.button("Add source").click()
    next_is("Save source")
    ai_reply.button("Close source form").click()
    ai_reply.approve()
    ai_reply.drafts.lose_answer = True
    ai_reply.save()
    expect(ai_reply.part("state")).to_contain_text("may or may not")
    next_is("Check Gmail")
    ai_reply.quiet()
    ai_reply.reopen()
    ai_reply.button("Check Gmail").click()
    expect(ai_reply.part("state")).to_contain_text("Saved in your Gmail drafts.")
    next_is("Accept and create task")  # The reply is done.


FILLS = """() => {
  const probe = document.body.appendChild(document.createElement("i"));
  const read = name => { probe.style.color = `var(${name})`; return getComputedStyle(probe).color; };
  window.FILLS = new Set([read("--fp-accent"), read("--fp-late")]);
  probe.remove();
}"""


def test_what_leaves_flowpilot_is_a_button_with_a_box(ai_reply):
    """Never underlined words, which are for rare and harmless actions."""
    page = ai_reply.page
    ai_reply.start(drafts=False)
    connect = ai_reply.button("Connect Gmail drafts")
    assert css(connect, "borderTopWidth") == "1px"
    ai_reply.connect_drafts()
    ai_reply.open()
    ai_reply.prepare()
    for name in ("Turn on AI replies", "Write with AI"):
        button = ai_reply.button(name)
        button.wait_for()
        assert css(button, "borderTopWidth") == "1px", name
        assert css(button, "textDecorationLine") == "none", name
        if name.startswith("Turn"):
            button.click()
    ai_reply.write()
    ai_reply.approve()
    save = ai_reply.button("Save as Gmail draft")
    assert css(save, "backgroundColor") == token(page, "--fp-accent")
    assert css(save, "textDecorationLine") == "none"


@pytest.mark.parametrize("width", [1440, 1280, 1024, 768, 390, 320])
def test_the_email_stays_in_view_while_its_reply_is_written(reply, width):
    page = reply.page
    page.set_viewport_size({"width": width, "height": 900})
    reply.start()
    reply.prepare()
    reply.write()

    def box(selector):
        return page.locator(selector).bounding_box()

    email, letter = box("#source-preview"), box("#reply-form")
    panel, sheet = box("#reply-panel"), box("#source-detail")
    if width >= 1216:  # Beside each other, and the letter starts near the top.
        assert email["x"] + email["width"] < panel["x"]
        assert panel["y"] < email["y"] + 40
    else:
        assert letter["y"] > email["y"] + email["height"]
        assert abs(letter["x"] - email["x"]) < 1
    # Account, recipient and subject are the head of the letter: no gap before the text.
    fields = box("#reply-fields")
    assert abs(fields["y"] + fields["height"] - letter["y"]) <= 1
    assert panel["y"] + panel["height"] <= sheet["y"] + sheet["height"]
    mobile.assert_no_overflow(page, f"reply at {width}", width)


# One gesture, one step (audit of #143)


def on_screen(page, locator):
    """Where a mouse would click, once the page has stopped moving."""
    locator.scroll_into_view_if_needed()
    box = locator.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def press(page, at, made):
    """Click with the real mouse, saying when the person pressed (seconds since 1970).

    The browser passes this on as the event's time, so a gap between two presses is exact
    even when this process or the browser is slow to deliver the second one.
    """
    page.mouse.move(*at)
    cdp = page.context.new_cdp_session(page)
    for kind in ("mousePressed", "mouseReleased"):
        event = {"type": kind, "x": at[0], "y": at[1], "button": "left", "clickCount": 1}
        cdp.send("Input.dispatchMouseEvent", event | {"timestamp": made})
    cdp.detach()


def gesture(page, button, kind):
    """A double-click with a real mouse, or a key that is held for over two seconds."""
    from playwright.sync_api import expect

    expect(button).to_be_enabled()
    if isinstance(kind, int):
        at, first = on_screen(page, button), time.time()
        press(page, at, first)
        page.wait_for_timeout(max(0, kind - (time.time() - first) * 1000))
        press(page, at, first + kind / 1000)
        return
    if kind == "double":  # The browser counts these two as one double-click.
        page.mouse.dblclick(*on_screen(page, button))
        return
    button.focus()
    end = time.monotonic() + 2.1
    while time.monotonic() < end:  # Without a key up, each press after the first repeats.
        page.keyboard.down(kind)
        page.wait_for_timeout(30)
    page.keyboard.up(kind)


GESTURES = [100, 200, 300, 450, 800, "double", "Enter", "Space"]


@pytest.mark.usefixtures("real_pause")
@pytest.mark.parametrize("kind", GESTURES)
def test_one_gesture_never_approves_and_saves(reply, kind):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.write()
    gesture(page, reply.button("Approve reply"), kind)
    expect(reply.part("state")).to_contain_text("Approved until")
    page.wait_for_timeout(500)
    assert [last for _, last, _ in reply.sent] == ["reply", "reply", "approve"]
    assert reply.drafts.creates == 0
    # A deliberate second step still works, and the keyboard is on the state until then.
    expect(reply.part("state")).to_be_focused()
    save = reply.button("Save as Gmail draft")
    expect(save).to_be_enabled()
    if kind in ("Enter", "Space"):
        page.keyboard.press("Tab")
        expect(save).to_be_focused()
        page.keyboard.press(kind)
    else:
        page.mouse.click(*on_screen(page, save))
    expect(reply.part("status")).to_have_text("Saved as a draft in Gmail. Nothing was sent.")
    assert len(reply.saves()) == 1 and reply.drafts.creates == 1


@pytest.mark.usefixtures("real_pause")
@pytest.mark.parametrize("kind", GESTURES)
def test_one_gesture_never_turns_on_ai_and_sends_the_email(ai_reply, kind):
    from playwright.sync_api import expect

    page = ai_reply.page
    consents = []
    page.on(
        "request",
        lambda r: consents.append((r.method, r.url)) if r.url.endswith("consent") else None,
    )
    ai_reply.start()
    ai_reply.prepare()
    gesture(page, ai_reply.button("Turn on AI replies"), kind)
    expect(ai_reply.part("status")).to_contain_text("AI replies are on.")
    page.wait_for_timeout(500)
    assert ai_reply.model.requests == []
    # The page scrolls to the state, which can bring another section's button to the mouse.
    assert len(consents) == 1, consents
    assert [last for _, last, _ in ai_reply.sent] == ["reply"]
    expect(ai_reply.part("state")).to_be_focused()
    write = ai_reply.button("Write with AI")
    expect(write).to_be_enabled()
    page.mouse.click(*on_screen(page, write))
    expect(ai_reply.part("body")).to_have_value(TEXT)
    assert len(ai_reply.model.requests) == 1


@pytest.mark.usefixtures("real_pause")
def test_a_button_rests_when_it_appears(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.write()
    expect(reply.button("Approve reply")).to_be_enabled()
    # Press Save in the first frame that shows it, wherever the mouse or keyboard is.
    announced = reply.page.evaluate(
        """() => new Promise(done => {
          const save = document.querySelector("#reply-save");
          const look = () => {
            if (save.hidden || save.disabled) return requestAnimationFrame(look);
            const state = save.getAttribute("aria-disabled");
            save.click();
            done(state);
          };
          document.querySelector("#reply-approve").click();
          look();
        })"""
    )
    assert announced == "true"
    save = reply.button("Save as Gmail draft")
    expect(save).to_be_enabled()
    assert reply.saves() == [] and reply.drafts.creates == 0
    save.click()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")
    assert len(reply.saves()) == 1


@pytest.mark.usefixtures("real_pause")
@pytest.mark.parametrize("gap", [100, 300, 800])
@pytest.mark.parametrize("flow", ["Approve reply", "Turn on AI replies"])
def test_a_second_click_leaves_the_keyboard_on_the_state(ai_reply, flow, gap):
    """Nothing scrolls on a tall screen, so the second click meets the button just used."""
    from playwright.sync_api import expect

    page = ai_reply.page
    page.set_viewport_size({"width": 1280, "height": 3000})
    ai_reply.start()
    ai_reply.prepare()
    if flow == "Approve reply":
        ai_reply.write()
    before = len(ai_reply.sent)
    gesture(page, ai_reply.button(flow), gap)
    follows = "Save as Gmail draft" if flow == "Approve reply" else "Write with AI"
    expect(ai_reply.button(follows)).to_be_enabled()
    expect(ai_reply.part("state")).to_be_focused()
    assert ai_reply.drafts.creates == 0 and ai_reply.model.requests == []
    assert [last for _, last, _ in ai_reply.sent[before:]] in (["approve"], [])


@pytest.mark.usefixtures("real_pause")
def test_a_press_made_during_the_pause_does_not_count_later(reply):
    """A busy computer can deliver a click after the pause that it was made in."""
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.write()
    approve, save = reply.button("Approve reply"), reply.button("Save as Gmail draft")
    expect(approve).to_be_enabled()
    first = time.time()
    press(page, on_screen(page, approve), first)
    expect(save).to_be_enabled()
    press(page, on_screen(page, save), first + 0.45)
    page.wait_for_timeout(500)
    assert reply.saves() == [] and reply.drafts.creates == 0
    press(page, on_screen(page, save), time.time())
    expect(reply.part("status")).to_contain_text("Nothing was sent.")
    assert len(reply.saves()) == 1


@pytest.mark.usefixtures("real_pause")
def test_the_pause_starts_when_the_result_is_drawn(reply):
    """A slow first draw must not use up the pause before the button can be seen."""
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.write()
    expect(reply.button("Approve reply")).to_be_enabled()
    announced = reply.page.evaluate(
        """() => new Promise(done => {
          const save = document.querySelector("#reply-save");
          const shown = new MutationObserver(() => {
            if (save.hidden || save.disabled) return;
            shown.disconnect();
            requestAnimationFrame(() => {
              const end = performance.now() + 1200;
              while (performance.now() < end);
              const look = () => done(save.getAttribute("aria-disabled"));
              requestAnimationFrame(() => setTimeout(look, 100));
            });
          });
          shown.observe(save, { attributes: true });
          document.querySelector("#reply-approve").click();
        })"""
    )
    assert announced == "true"
    expect(reply.button("Save as Gmail draft")).to_be_enabled()


DECOY = """([x, y]) => {
  let decoy = document.querySelector("#decoy");
  if (!decoy) {
    decoy = document.createElement("button");
    decoy.id = "decoy";
    decoy.addEventListener("click", () => { decoy.count += 1; });
    document.body.append(decoy);
  }
  decoy.count = 0;
  Object.assign(decoy.style, { position: "fixed", zIndex: 9, width: "40px", height: "40px",
    left: `${x - 20}px`, top: `${y - 20}px` });
}"""


def presses(page, at, act):
    """How many presses reach a button that is under the mouse at `at` when `act` runs."""
    page.evaluate(DECOY, list(at))
    act()
    count = page.evaluate("document.querySelector('#decoy').count")
    page.evaluate("document.querySelector('#decoy').remove()")
    return count


@pytest.mark.usefixtures("real_pause")
def test_a_mouse_that_has_not_moved_presses_nothing_that_scrolled_under_it(ai_reply):
    from playwright.sync_api import expect

    page = ai_reply.page
    ai_reply.start()
    ai_reply.prepare()
    others = []
    page.on("request", lambda r: others.append(r.url) if r.url.endswith("/ai/consent") else None)
    turn, write = ai_reply.button("Turn on AI replies"), ai_reply.button("Write with AI")
    # Each way in which the person shows that they are looking at the page again.
    ways = {
        "move": lambda at: page.mouse.move(at[0] + 30, at[1]),
        "wheel": lambda at: page.mouse.wheel(0, 1),
        "key": lambda at: page.keyboard.press("Shift"),
    }
    places = [(300, "start", way) for way in ways] + [(720, "start", "move"), (720, "end", "move")]
    for height, place, way in places:
        page.set_viewport_size({"width": 1280, "height": height})
        ai_reply.sql("DELETE FROM ai_reply_consents")
        ai_reply.reopen()
        expect(turn).to_be_enabled()
        turn.evaluate("(e, block) => e.scrollIntoView({ block })", place)
        box, before = turn.bounding_box(), page.evaluate("scrollY")
        at = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        press(page, at, time.time())
        expect(write).to_be_enabled()
        page.wait_for_timeout(50)
        press(page, at, time.time())  # After the pause, on whatever is there by now.
        page.wait_for_timeout(300)
        assert others == [] and ai_reply.model.requests == [], place
        if height == 300:  # The state text was above the screen, so the page scrolled.
            assert page.evaluate("scrollY") != before
        elif page.evaluate("scrollY") == before:
            continue
        assert presses(page, at, lambda at=at: press(page, at, time.time())) == 0
        # A script click, as a screen reader makes, and a mouse that has moved both work.
        assert presses(page, at, lambda: page.evaluate("decoy.click()")) == 1
        ways[way](at)
        page.wait_for_timeout(50)
        assert presses(page, at, lambda at=at: press(page, at, time.time())) == 1, way


@pytest.mark.usefixtures("real_pause")
def test_a_finger_can_press_the_same_place_again(ai_reply):
    """A finger does not move over the page first, so it is held back by the pause only."""
    from playwright.sync_api import expect

    page = ai_reply.page
    page.set_viewport_size({"width": 1280, "height": 720})
    ai_reply.start()
    ai_reply.prepare()
    cdp = ai_reply.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
    turn = ai_reply.button("Turn on AI replies")
    expect(turn).to_be_enabled()
    turn.evaluate("e => e.scrollIntoView({ block: 'end' })")
    box, before = turn.bounding_box(), page.evaluate("scrollY")
    at = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def tap():
        point = {"x": at[0], "y": at[1]}
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(100)

    tap()
    expect(ai_reply.part("status")).to_contain_text("AI replies are on.")
    assert presses(page, at, tap) == 0
    expect(ai_reply.button("Write with AI")).to_be_enabled()
    assert page.evaluate("scrollY") != before
    page.wait_for_timeout(400)  # Two taps in quick succession would zoom instead.
    assert presses(page, at, tap) == 1


@pytest.mark.usefixtures("real_pause")
def test_the_mouse_is_only_held_back_by_its_own_step(reply):
    from playwright.sync_api import expect

    page = reply.page
    page.set_viewport_size({"width": 1280, "height": 3000})
    reply.start()
    reply.prepare()
    reply.write()

    def pressed(at):
        return presses(page, at, lambda: press(page, at, time.time()))

    approve, save = reply.button("Approve reply"), reply.button("Save as Gmail draft")
    expect(approve).to_be_enabled()
    at = on_screen(page, approve)
    press(page, at, time.time())
    expect(reply.part("state")).to_contain_text("Approved until")
    assert pressed(at) == 0
    expect(save).to_be_enabled()
    assert pressed(at) == 1  # The page did not scroll, so the pause was all there is to it.

    held = []
    page.route("**/reply/save", lambda route: held.append(route))
    at = on_screen(page, save)
    press(page, at, time.time())
    page.wait_for_timeout(1300)
    assert held and pressed(at) == 1  # Saving takes long; the rest of the page still works.
    held[0].continue_()
    expect(reply.part("status")).to_contain_text("Nothing was sent.")

    # The email is closed and opened by voice control while the mouse stays where it was.
    reply.button("Close source details").evaluate("e => e.click()")
    page.locator("#source-items button").first.evaluate("e => e.click()")
    expect(reply.part("to")).to_have_text("ana@example.com")
    assert pressed(at) == 1


@pytest.mark.parametrize("approved", [False, True])
def test_unsaved_text_can_be_neither_approved_nor_saved_to_gmail(reply, approved):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.write()
    if approved:
        reply.approve()
    reply.part("body").fill(TEXT + " Not saved")
    expect(reply.button("Save text")).to_be_enabled()  # The pause is over.
    before = len(reply.sent)
    names = ["save", "approve"] if approved else ["approve"]
    for name in names:
        button = reply.part(name)
        page.mouse.click(*on_screen(page, button))
        for key in ("Enter", "Space"):
            button.evaluate("e => { document.activeElement.blur(); e.focus(); }")
            page.keyboard.press(key)
        button.evaluate("e => e.click()")
        button.evaluate("e => e.dispatchEvent(new MouseEvent('click', { bubbles: true }))")
    page.wait_for_timeout(300)
    assert reply.sent[before:] == [] and reply.drafts.creates == 0
    expect(reply.part("body")).to_have_value(TEXT + " Not saved")
    stored = reply.sql("SELECT state FROM reply_drafts").scalar_one()
    assert stored == ("approved" if approved else "editing")


@pytest.mark.usefixtures("real_pause")
@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_a_key_held_from_save_text_takes_one_step(reply, key):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.part("body").fill(TEXT)
    gesture(reply.page, reply.button("Save text"), key)
    expect(reply.part("status")).to_contain_text("Saved your text.")
    reply.page.wait_for_timeout(500)
    assert [last for _, last, _ in reply.sent] == ["reply", "reply"]
    assert reply.sql("SELECT state FROM reply_drafts").scalar_one() == "editing"


@pytest.mark.usefixtures("real_pause")
@pytest.mark.parametrize("kind", [300, "Enter"])
def test_one_gesture_never_retries_or_discards(reply, kind):
    from playwright.sync_api import expect

    reply.drafts.create_error = DraftRefused("refused")
    reply.approved()
    gesture(reply.page, reply.button("Save as Gmail draft"), kind)
    expect(reply.part("status")).to_have_text("Could not save the draft in Gmail.")
    reply.page.wait_for_timeout(500)
    steps = [last for _, last, _ in reply.sent]
    assert steps == ["reply", "reply", "approve", "save"]
    expect(reply.page.locator("#reply-delete-prompt")).to_have_count(0)
    gesture(reply.page, reply.part("delete"), kind)
    expect(reply.page.locator("#reply-delete-prompt")).to_be_visible()
    assert len(reply.sent) == 4
    reply.button("Delete reply").click()
    expect(reply.part("status")).to_have_text("Deleted the reply from FlowPilot.")


# What stays on the page


@pytest.mark.usefixtures("real_pause")
@pytest.mark.parametrize("again", [False, True], ids=["connect", "connect-again"])
def test_staying_after_connect_keeps_the_connection_usable(reply, again):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    if again:
        reply.sql(
            "UPDATE provider_connections SET status='expired', key_id=NULL, token_nonce=NULL, token_ciphertext=NULL"
            " WHERE provider='gmaildraft'"
        )
        page.reload()
        lb.wait_for_workspace_list(page)
        reply.inbox()
        reply.open()
    else:
        reply.button("Disconnect Gmail drafts").click()
        expect(page.locator("#gmaildraft-state")).to_contain_text("disconnected")
    reply.part("body").fill("Not saved yet")
    seen = []

    def stay_once(dialog):
        seen.append(dialog.type)
        dialog.dismiss() if len(seen) == 1 else dialog.accept()

    page.on("dialog", stay_once)
    connect = page.locator("#gmaildraft-connect")
    expect(connect).to_have_text("Connect again" if again else "Connect Gmail drafts")
    connect.click()
    expect(connect).to_be_enabled()
    expect(page.locator("#gmaildraft-state")).not_to_contain_text("Opening")
    expect(reply.part("body")).to_have_value("Not saved yet")
    assert seen == ["beforeunload"]
    connect.click()
    page.get_by_role("link", name="Allow").wait_for()


@pytest.mark.parametrize("late", ["disconnect", "read"])
def test_disconnecting_while_the_connection_is_read_again(reply, late):
    """A failed save reads the connection again, which must not lose the disconnection."""
    from playwright.sync_api import expect

    page = reply.page
    reply.drafts.create_error = DraftRefused("refused")
    reply.approved()
    held = {}
    page.route("**/reply/save", lambda route: held.update(save=route))
    page.route("**/gmaildraft/disconnect", lambda route: held.update(disconnect=route))
    page.route("**/connections/gmaildraft", lambda route: held.update(read=route))
    reply.save()
    if late == "disconnect":
        reply.button("Disconnect Gmail drafts").click()
        page.wait_for_function("document.querySelector('#gmaildraft-disconnect').disabled")
    page.wait_for_timeout(200)
    held["save"].fulfill(response=held["save"].fetch())
    expect(reply.part("status")).to_have_text("Could not save the draft in Gmail.")
    if late == "read":
        page.wait_for_timeout(200)
        before = held["read"].fetch()  # Still connected when this was read.
        reply.button("Disconnect Gmail drafts").click()
        page.wait_for_timeout(200)
    elif "read" in held:
        held["read"].continue_()
    held["disconnect"].fulfill(response=held["disconnect"].fetch())
    state = page.locator("#gmaildraft-state")
    expect(state).to_contain_text("Gmail drafts disconnected.")
    if late == "read":
        held["read"].fulfill(response=before)
        page.wait_for_timeout(300)
    expect(state).to_contain_text("Gmail drafts disconnected.")
    expect(reply.button("Connect Gmail drafts")).to_be_enabled()
    expect(reply.part("connect-hint")).to_have_text("Connect Gmail drafts below first.")


PERSONAL = ["account", "to", "subject", "other-text", "state", "body"]


@pytest.mark.parametrize("way", ["signed-out", "switched"])
def test_nothing_of_the_reply_stays_in_the_page(reply, way):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.write()
    reply.sql(CHANGED)
    reply.part("body").fill("Mine")
    reply.button("Save text").click()
    expect(reply.part("other-text")).to_have_text("From another tab")
    if way == "signed-out":
        page.evaluate("signedOut('Synthetic end.')")
    else:
        lb.create_workspace_in_browser(page, reply.origin, "Another workspace")
    expect(reply.part("panel")).to_be_hidden()
    left = page.evaluate(
        "names => names.map(n => document.querySelector('#reply-' + n))"
        ".map(e => e.value ?? e.textContent)",
        PERSONAL,
    )
    assert left == [""] * len(PERSONAL)


@pytest.mark.parametrize("differs", [True, False])
def test_a_different_reply_address_is_pointed_out(reply, differs):
    from playwright.sync_api import expect

    if differs:
        reply.google.messages["a1"]["payload"]["headers"].append(
            {"name": "Reply-To", "value": "other@elsewhere.example"}
        )
    reply.start()
    reply.prepare()
    warning = reply.page.locator("#reply-to-warning")
    if differs:
        expect(reply.part("to")).to_have_text("other@elsewhere.example")
        expect(warning).to_be_visible()
    else:
        expect(warning).to_be_hidden()


def test_signing_out_forgets_text_kept_from_closed_emails(reply):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.part("body").fill("Kept in a closed email")
    reply.button("Close source details").click()
    assert page.evaluate("inbox.unsaved()") is True
    page.evaluate("signedOut('Synthetic end.')")
    expect(page.locator("#session-status")).to_contain_text("Unsaved reply text was cleared.")
    assert page.evaluate("inbox.unsaved()") is False
    dialogs = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.accept()))
    page.goto(reply.origin + "/api/v2/help")
    assert dialogs == []


def test_text_for_an_email_that_is_gone_does_not_linger(reply):
    from playwright.sync_api import expect

    page = reply.page
    reply.start()
    reply.prepare()
    reply.part("body").fill("No home")
    page.locator("#delete-source").click()
    page.route("**/sources/*/delete", lambda route: route.fulfill(status=404, json={"detail": "x"}))
    reply.button("Delete source").click()
    expect(page.locator("#inbox-status")).to_contain_text("Unsaved reply text was cleared.")
    assert page.evaluate("inbox.unsaved()") is False


def test_the_email_delete_prompt_allows_for_an_unread_reply(reply):
    from playwright.sync_api import expect

    reply.start()
    reply.prepare()
    reply.page.route("**/reply", lambda route: route.abort(), times=1)
    reply.reopen()
    expect(reply.part("status")).to_contain_text("Could not load the reply.")
    reply.page.locator("#delete-source").click()
    prompt = reply.page.locator("#source-delete-prompt")
    expect(prompt).to_contain_text("It may have a reply, which is deleted too.")
    expect(prompt).to_contain_text("A draft already saved in Gmail stays there.")


# The AI switch


@pytest.mark.parametrize("on", [True, False])
def test_a_lost_consent_answer_reports_the_setting(ai_reply, on):
    from playwright.sync_api import expect

    ai_reply.start()
    ai_reply.prepare()
    if on:
        lose(ai_reply.page, "**/ai/reply-consent")
        ai_reply.button("Turn on AI replies").click()
        expect(ai_reply.part("status")).to_contain_text("AI replies are on.")
        expect(ai_reply.button("Write with AI")).to_be_visible()
    else:
        turn_on(ai_reply)
        lose(ai_reply.page, "**/ai/reply-consent/withdraw")
        ai_reply.button("Turn off AI replies").click()
        expect(ai_reply.part("status")).to_have_text("AI replies are off.")
    stored = ai_reply.sql("SELECT count(*) FROM ai_reply_consents").scalar_one()
    assert stored == int(on)


@pytest.mark.parametrize("role", ["owner", "observer"])
def test_ai_replies_can_be_turned_off_without_a_reply(ai_reply, role):
    from playwright.sync_api import expect

    page = ai_reply.page
    ai_reply.start()
    ai_reply.prepare()
    turn_on(ai_reply)
    if role == "observer":
        ai_reply.sql("ALTER TABLE memberships DISABLE TRIGGER ALL")
        ai_reply.sql("UPDATE memberships SET role='observer'")
        ai_reply.sql("ALTER TABLE memberships ENABLE TRIGGER ALL")
    page.reload()
    lb.wait_for_workspace_list(page)
    ai_reply.inbox()
    panel = page.locator("#ai-replies-panel")
    expect(panel).to_contain_text("AI replies are on.")
    ai_reply.button("Turn off AI replies").click()
    expect(page.locator("#ai-replies-status")).to_have_text("AI replies are off.")
    expect(page.locator("#ai-replies-state")).to_be_focused()
    expect(ai_reply.button("Turn off AI replies")).to_be_hidden()
    assert ai_reply.sql("SELECT count(*) FROM ai_reply_consents").scalar_one() == 0
