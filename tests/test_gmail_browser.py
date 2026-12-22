"""Connect, import and disconnect Gmail in Chromium with an injected fake Google (0111, 0113)."""

import json
from html import escape
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import test_ai_suggestions_browser as ai
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api import workspace_api
from flowpilot_api.gmail_connections import GmailConnectionService
from flowpilot_api.google_client import GOOGLE_ISSUER, FakeGoogleClient, GoogleGrantExpired
from sqlalchemy import text
from test_gmail_connections import SETTINGS
from test_gmail_text import message, part

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


@pytest.fixture
def gmail_browser(request, monkeypatch):
    google = FakeGoogleClient(email='<b onclick="x">mail</b>@example.com')

    class Injected(GmailConnectionService):
        @classmethod
        def from_environment(cls, engine, origin):
            return cls(engine, SETTINGS, origin=origin, client=google)

    monkeypatch.setattr(workspace_api, "GmailConnectionService", Injected)
    return (*request.getfixturevalue("login_browser"), google)


def fake_consent(page, *, deny=False):
    """Stand in for Google's consent page: link back to the callback it was given."""
    seen = []

    def answer(route):
        query = {k: v[0] for k, v in parse_qs(urlsplit(route.request.url).query).items()}
        seen.append(query)
        back = {"state": query["state"], "iss": GOOGLE_ISSUER}
        back |= {"error": "access_denied"} if deny else {"code": "4/0Asynthetic-code"}
        link = query["redirect_uri"] + "?" + urlencode(back)
        route.fulfill(
            content_type="text/html",
            body='<!doctype html><title>Synthetic Google</title><a href="'
            + escape(link, quote=True)
            + '">Allow</a>',
        )

    page.route("https://accounts.google.com/**", answer)
    return seen


def test_hidden_when_off(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = ai.watch_csp(page)
    ai.open_inbox(page, origin, provider)
    expect(page.locator("#gmail-panel")).to_be_hidden()
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    assert (
        lb.fetch(page, "/api/v2/connections/gmail", headers={"X-CSRF-Token": csrf})["status"] == 404
    )
    assert csp == []


def test_connect_finish_and_disconnect(gmail_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = gmail_browser
    csp = ai.watch_csp(page)
    seen = fake_consent(page)
    ai.open_inbox(page, origin, provider, "Gmail workspace")
    panel = page.locator("#gmail-panel")
    expect(panel).to_be_visible()
    expect(page.locator("#gmail-disclosure")).to_contain_text("never changes, sends or deletes")
    expect(page.locator("#gmail-state")).to_have_text("Not connected.")
    expect(page.get_by_role("button", name="Disconnect Gmail", exact=True)).to_be_hidden()

    page.get_by_role("button", name="Connect Gmail", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    assert seen[0]["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
    assert seen[0]["redirect_uri"] == origin + "/api/v2/connections/gmail/callback"
    # The return page changes nothing until the person confirms in FlowPilot.
    expect(page.get_by_role("button", name="Finish connecting Gmail")).to_be_focused()
    assert google.exchanges == []
    page.get_by_role("button", name="Finish connecting Gmail", exact=True).click()
    page.wait_for_url(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(page)
    assert len(google.exchanges) == 1

    mobile.view(page, "Private inbox")
    state = page.locator("#gmail-state")
    expect(state).to_have_text('Connected as <b onclick="x">mail</b>@example.com.')
    assert page.locator("#gmail-panel b").count() == 0
    page.get_by_role("button", name="Disconnect Gmail", exact=True).click()
    expect(state).to_contain_text("Gmail disconnected. Google no longer gives FlowPilot access.")
    expect(page.get_by_role("button", name="Connect Gmail", exact=True)).to_be_visible()
    assert len(google.revoked) == 1
    assert csp == []


def test_denied_consent_explains_and_returns(gmail_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = gmail_browser
    fake_consent(page, deny=True)
    ai.open_inbox(page, origin, provider, "Gmail workspace")
    page.get_by_role("button", name="Connect Gmail", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    page.get_by_role("button", name="Finish connecting Gmail", exact=True).click()
    expect(page.get_by_text("Google did not grant access")).to_be_visible()
    assert google.exchanges == []


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_gmail_panel_fits_phones_and_passes_axe(gmail_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, _ = gmail_browser
    width = login_browser_context["viewport"]["width"]
    fake_consent(page)
    ai.open_inbox(page, origin, provider, mobile.LONG)
    expect(page.locator("#gmail-state")).to_have_text("Not connected.")
    mobile.check(page, "Gmail not connected", width)
    page.get_by_role("button", name="Connect Gmail", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    mobile.check(page, "Finish connecting Gmail", width)
    page.get_by_role("button", name="Finish connecting Gmail", exact=True).click()
    page.wait_for_url(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(page)
    mobile.view(page, "Private inbox")
    expect(page.locator("#gmail-state")).to_contain_text("Connected as")
    page.get_by_role("button", name="Import labelled emails", exact=True).click()
    expect(page.locator("#gmail-import-status")).to_have_text("No new emails labelled FlowPilot.")
    mobile.check(page, "Gmail connected", width)


def connect(page, origin, provider, name="Gmail workspace"):
    from playwright.sync_api import expect

    fake_consent(page)
    ai.open_inbox(page, origin, provider, name)
    expect(page.get_by_role("button", name="Connect Gmail", exact=True)).to_be_visible()
    expect(import_button(page)).to_be_hidden()  # Nothing to import from yet.
    page.get_by_role("button", name="Connect Gmail", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    page.get_by_role("button", name="Finish connecting Gmail", exact=True).click()
    page.wait_for_url(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(page)
    mobile.view(page, "Private inbox")
    page.locator("#inbox-status").filter(has_not_text="Loading").wait_for()


def import_button(page):
    return page.get_by_role("button", name="Import labelled emails", exact=True)


HOSTILE = '<img src="https://evil.example/x.gif" onerror="document.title=1">'


def test_import_shows_email_as_text_and_deletes_for_good(gmail_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = gmail_browser
    csp = ai.watch_csp(page)
    google.messages = {
        "a1": message(part("text/plain", "Hello " + HOSTILE), Subject=HOSTILE) | {"id": "a1"},
        "a2": message(part("text/html", "<p>Rich <b>text</b></p>"), Subject="Plan") | {"id": "a2"},
    }
    connect(page, origin, provider)
    status = page.locator("#gmail-import-status")
    expect(status).to_have_text("")
    import_button(page).click()
    expect(status).to_have_text("Imported 2 emails into your Private inbox.")
    items = page.locator("#source-items li")
    expect(items).to_have_count(2)
    expect(items.first.locator("button")).to_have_text(HOSTILE)
    items.first.locator("button").click()
    excerpt = page.locator("#preview-excerpt")
    expect(excerpt).to_contain_text("Hello " + HOSTILE)
    assert page.locator("#inbox-panel img").count() == 0

    page.locator("#delete-source").click()
    expect(page.locator("#source-delete-prompt")).to_have_text(
        "Delete this source permanently? This cannot be undone. "
        "The email stays in Gmail, and FlowPilot will not import it again for a year after it was first imported."
    )
    page.get_by_role("group").get_by_role("button", name="Delete source", exact=True).click()
    expect(page.locator("#inbox-feedback")).to_have_text("Source deleted.")
    expect(items).to_have_count(1)
    import_button(page).click()
    expect(status).to_contain_text("You started an import a moment ago.")
    expect(import_button(page)).to_be_enabled()
    assert csp == []


def test_import_explains_a_missing_label_and_an_expired_connection(gmail_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = gmail_browser
    google.label_list = []
    connect(page, origin, provider)
    status = page.locator("#gmail-import-status")
    import_button(page).click()
    expect(status).to_contain_text("No Gmail label named FlowPilot.")

    with pg[0].begin() as connection:
        connection.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    google.refresh_error = GoogleGrantExpired("invalid_grant")
    import_button(page).click()
    expect(status).to_have_text("Gmail access expired. Connect again to continue.")
    expect(page.locator("#gmail-state")).to_contain_text("expired. Connect again to continue.")
    expect(page.get_by_role("button", name="Connect again", exact=True)).to_be_visible()
    expect(import_button(page)).to_be_hidden()


def test_an_import_never_discards_an_unsaved_suggestion(gmail_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = gmail_browser
    google.messages = {"a1": message(part("text/plain", "One"), Subject="First") | {"id": "a1"}}
    connect(page, origin, provider)
    import_button(page).click()
    page.locator("#source-items button", has_text="First").click()
    page.get_by_role("button", name="Suggest task", exact=True).click()
    title = page.get_by_label("Suggested task title", exact=True)
    expect(title).to_have_value("First")
    title.fill("My draft")
    with pg[0].begin() as connection:
        connection.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    google.messages["a2"] = message(part("text/plain", "Two"), Subject="Second") | {"id": "a2"}
    import_button(page).click()
    expect(page.locator("#inbox-feedback")).to_have_text("Refresh the inbox to see what changed.")
    expect(title).to_have_value("My draft")


def test_an_import_never_discards_a_half_typed_date(gmail_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = gmail_browser
    google.messages = {"a1": message(part("text/plain", "One"), Subject="First") | {"id": "a1"}}
    connect(page, origin, provider)
    import_button(page).click()
    page.locator("#source-items button", has_text="First").click()
    page.get_by_role("button", name="Suggest task", exact=True).click()
    due = page.get_by_label("Suggested due date", exact=True)
    expect(page.get_by_label("Suggested task title", exact=True)).to_have_value("First")
    due.focus()
    due.press("1")  # Only the month: the value is still empty.
    assert due.evaluate("field => field.validity.badInput")
    with pg[0].begin() as connection:
        connection.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    google.messages["a2"] = message(part("text/plain", "Two"), Subject="Second") | {"id": "a2"}
    import_button(page).click()
    expect(page.locator("#inbox-feedback")).to_have_text("Refresh the inbox to see what changed.")
    assert due.evaluate("field => field.validity.badInput")
