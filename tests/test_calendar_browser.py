"""Connect, import and disconnect Google Calendar in Chromium with a fake Google (0117)."""

import pytest
import test_ai_suggestions_browser as ai
import test_gmail_browser as gb
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api import workspace_api
from flowpilot_api.calendar_client import FakeCalendarClient
from flowpilot_api.calendar_connections import CalendarConnectionService
from sqlalchemy import text
from test_calendar_import import SETTINGS, google_event

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


@pytest.fixture
def calendar_browser(request, monkeypatch):
    google = FakeCalendarClient(name='<b onclick="x">Main</b>')

    class Injected(CalendarConnectionService):
        @classmethod
        def from_environment(cls, engine, origin):
            return cls(engine, SETTINGS, origin=origin, client=google)

    monkeypatch.setattr(workspace_api, "CalendarConnectionService", Injected)
    return (*request.getfixturevalue("login_browser"), google)


def connect(page, origin):
    page.get_by_role("button", name="Connect Google Calendar", exact=True).click()
    page.get_by_role("link", name="Allow").click()
    page.get_by_role("button", name="Finish connecting Google Calendar", exact=True).click()
    page.wait_for_url(origin + "/api/v2/workspace")
    page.get_by_role("button", name="Private inbox", exact=True).click()


def test_connect_import_and_disconnect(calendar_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = calendar_browser
    csp = ai.watch_csp(page)
    gb.fake_consent(page)
    ai.open_inbox(page, origin, provider, "Calendar workspace")
    expect(page.locator("#gmail-panel")).to_be_hidden()  # Each panel has its own switch.
    expect(page.locator("#calendar-disclosure")).to_contain_text("never changes anything")
    import_now = page.get_by_role("button", name="Import next 14 days", exact=True)
    expect(import_now).to_be_hidden()
    connect(page, origin)
    expect(page.locator("#calendar-state")).to_have_text('Connected as <b onclick="x">Main</b>.')

    hostile = '<img src=x onerror="document.title=1">Planning'
    google.listing = [
        google_event(1, summary=hostile),
        google_event(2),
        google_event(3, eventType="birthday"),
    ]
    import_now.click()
    status = page.locator("#calendar-import-status")
    expect(status).to_have_text(
        "Added 2 private events. Skipped 1 entry such as birthdays or focus time."
    )
    page.get_by_role("button", name="Today", exact=True).click()
    expect(page.locator("#today-events").get_by_text(hostile)).to_be_visible()
    assert page.locator("#today-events img").count() == 0

    page.get_by_role("button", name="Private inbox", exact=True).click()
    import_now.click()
    expect(status).to_contain_text("a moment ago")
    with pg[0].begin() as c:
        c.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    google.listing = [google_event(1, summary="Renamed"), google_event(2, status="cancelled")]
    import_now.click()
    expect(status).to_have_text("Updated 1 event. Canceled 1 event.")

    page.get_by_role("button", name="Disconnect Google Calendar", exact=True).click()
    expect(page.locator("#calendar-state")).to_contain_text("Google Calendar disconnected.")
    expect(status).to_have_text("Events you already imported stay in FlowPilot.")
    expect(import_now).to_be_hidden()
    assert google.revoked == ["1//synthetic-calendar-token-1"]
    assert csp == []


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_calendar_panel_fits_phones_and_passes_axe(calendar_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _, google = calendar_browser
    width = login_browser_context["viewport"]["width"]
    gb.fake_consent(page)
    ai.open_inbox(page, origin, provider, mobile.LONG)
    expect(page.locator("#calendar-state")).to_have_text("Not connected.")
    mobile.check(page, "Calendar not connected", width)
    connect(page, origin)
    expect(page.locator("#calendar-state")).to_contain_text("Connected as")
    google.listing = [google_event(1)]
    page.get_by_role("button", name="Import next 14 days", exact=True).click()
    expect(page.locator("#calendar-import-status")).to_have_text("Added 1 private event.")
    mobile.check(page, "Calendar connected", width)
