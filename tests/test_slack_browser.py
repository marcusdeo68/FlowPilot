"""Connect, import and disconnect Slack in Chromium with a fake Slack (0118)."""

from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import test_ai_suggestions_browser as ai
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api import workspace_api
from flowpilot_api.slack_client import FakeSlackClient
from flowpilot_api.slack_connections import SlackConnectionService
from sqlalchemy import text
from test_slack_import import SETTINGS, reacted

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


@pytest.fixture
def slack_browser(request, monkeypatch):
    slack = FakeSlackClient(team_name='<b onclick="x">Team</b>')

    class Injected(SlackConnectionService):
        @classmethod
        def from_environment(cls, engine, origin):
            return cls(engine, SETTINGS, origin=origin, client=slack)

    monkeypatch.setattr(workspace_api, "SlackConnectionService", Injected)
    return (*request.getfixturevalue("login_browser"), slack)


def fake_consent(page):
    def answer(route):
        query = {k: v[0] for k, v in parse_qs(urlsplit(route.request.url).query).items()}
        back = query["redirect_uri"] + "?" + urlencode({"code": "c", "state": query["state"]})
        href = back.replace("&", "&amp;")
        route.fulfill(content_type="text/html", body=f'<a href="{href}">Allow</a>')

    page.route("https://slack.com/**", answer)


def connect(page, origin):
    page.get_by_role("button", name="Connect Slack", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    page.get_by_role("button", name="Finish connecting Slack", exact=True).click()
    page.wait_for_url(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(page)
    mobile.view(page, "Private inbox")


def test_connect_import_and_disconnect(slack_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, slack = slack_browser
    csp = ai.watch_csp(page)
    fake_consent(page)
    ai.open_inbox(page, origin, provider, "Slack workspace")
    expect(page.locator("#gmail-panel")).to_be_hidden()
    expect(page.locator("#slack-disclosure")).to_contain_text("never posts or changes anything")
    other = page.context.new_page()
    other.goto(origin + "/api/v2/workspace")
    other.get_by_role("button", name="Private inbox", exact=True).click()
    late = other.get_by_role("button", name="Connect Slack", exact=True)
    expect(late).to_be_visible()
    connect(page, origin)
    expect(page.locator("#slack-state")).to_have_text('Connected as <b onclick="x">Team</b>.')
    # A tab from before the connection gets the reason and the button it names.
    late.click()
    expect(other.locator("#slack-state")).to_contain_text("already connected. Disconnect it first")
    expect(other.get_by_role("button", name="Disconnect Slack", exact=True)).to_be_visible()
    other.close()
    hostile = '&lt;img src=x onerror="document.title=1"&gt;Plan'
    slack.reacted = [reacted(2, hostile), reacted(1)]
    page.get_by_role("button", name="Import marked messages", exact=True).click()
    status = page.locator("#slack-import-status")
    expect(status).to_have_text("Imported 2 messages into your Private inbox.")
    shown = '<img src=x onerror="document.title=1">Plan'
    expect(page.locator("#inbox-panel").get_by_text(shown).first).to_be_visible()
    assert page.locator("#inbox-panel img").count() == 0

    with pg[0].begin() as c:
        c.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    slack.reacted = [reacted(n % 60, emoji="+1") for n in range(501)]
    page.get_by_role("button", name="Import marked messages", exact=True).click()
    expect(status).to_contain_text("among your recent reactions")

    page.get_by_role("button", name="Disconnect Slack", exact=True).click()
    expect(page.locator("#slack-state")).to_have_text(
        "Slack disconnected. Slack no longer gives FlowPilot access."
    )
    expect(status).to_contain_text("were deleted from FlowPilot")
    expect(page.locator("#inbox-panel").get_by_text(shown)).to_have_count(0)
    assert slack.revoked == ["synthetic-slack-token-1"]
    assert csp == []


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_slack_panel_fits_phones_and_passes_axe(slack_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, slack = slack_browser
    width = login_browser_context["viewport"]["width"]
    fake_consent(page)
    ai.open_inbox(page, origin, provider, mobile.LONG)
    expect(page.locator("#slack-state")).to_have_text("Not connected.")
    mobile.check(page, "Slack not connected", width)
    connect(page, origin)
    page.get_by_role("button", name="Import marked messages", exact=True).click()
    expect(page.locator("#slack-import-status")).to_contain_text("No new messages marked")
    mobile.check(page, "Slack connected", width)
