"""What startup refuses for the Google features (0129). No network or PostgreSQL."""

import hashlib

import pytest
from flowpilot_api import gmail_drafts
from flowpilot_api.gmail_drafts import GMAIL_DRAFTS, GmailDraftSettings
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import create_engine

SECRET = "synthetic-client-secret-value"
GMAIL_ID = "FLOWPILOT_GOOGLE_CLIENT_ID"
CALENDAR_ID = "FLOWPILOT_CALENDAR_CLIENT_ID"
DRAFTS_ID = "FLOWPILOT_GMAIL_DRAFTS_CLIENT_ID"


def client_id(start):
    return f"{start}.apps.googleusercontent.com"


# All three features on, each with its own project.
ENV = {
    "FLOWPILOT_GMAIL": "1",
    GMAIL_ID: client_id("123-reading"),
    "FLOWPILOT_GOOGLE_CLIENT_SECRET": SECRET,
    "FLOWPILOT_CALENDAR": "1",
    CALENDAR_ID: client_id("456-calendar"),
    "FLOWPILOT_CALENDAR_CLIENT_SECRET": SECRET,
    "FLOWPILOT_GMAIL_DRAFTS": "1",
    DRAFTS_ID: client_id("789-drafts"),
    "FLOWPILOT_GMAIL_DRAFTS_CLIENT_SECRET": SECRET,
    "FLOWPILOT_TOKEN_KEYS": "k1:" + "A" * 43,
}


@pytest.fixture
def start(token_tools, monkeypatch):
    """Build the app as a deployment does, from environment variables only."""
    engine = create_engine("sqlite://")

    def build(*, hosted, **changes):
        for name, value in (ENV | changes).items():
            monkeypatch.setenv(name, value)
        origin = "https://workspace.example" if hosted else "http://127.0.0.1"
        return create_workspace_app(
            engine=engine, verifier=token_tools[1], hosted=hosted, browser_origin=origin
        )

    yield build
    engine.dispose()


def test_three_projects_start_locally(start):
    assert start(hosted=False)


@pytest.mark.parametrize(
    ("changed", "value", "other"),
    [
        (DRAFTS_ID, "123-another", GMAIL_ID),
        (DRAFTS_ID, "123-reading", GMAIL_ID),  # The very same client.
        (DRAFTS_ID, "123", GMAIL_ID),  # The old form.
        (DRAFTS_ID, "456-another", CALENDAR_ID),
        (DRAFTS_ID, "456", CALENDAR_ID),
        (CALENDAR_ID, "123-another", GMAIL_ID),
    ],
)
def test_two_features_in_one_project_stop_startup(start, changed, value, other):
    with pytest.raises(ValueError, match="its own Google Cloud project") as caught:
        start(hosted=False, **{changed: client_id(value)})
    message = str(caught.value)
    assert changed in message and other in message
    for hidden in (SECRET, "123", "456", "789", "googleusercontent"):
        assert hidden not in message


def test_a_feature_that_is_off_is_not_compared(start):
    shared = {DRAFTS_ID: client_id("456-another")}
    assert start(hosted=False, FLOWPILOT_CALENDAR="0", **shared)
    assert start(hosted=False, FLOWPILOT_CALENDAR="1", FLOWPILOT_GMAIL_DRAFTS="0", **shared)


def test_hosted_mode_refuses_drafts_until_the_notice_is_approved(start, monkeypatch):
    monkeypatch.setattr(gmail_drafts, "NOTICE_APPROVED", False)
    with pytest.raises(ValueError, match="FLOWPILOT_GMAIL_DRAFTS needs the owner to approve"):
        start(hosted=True)


def test_hosted_mode_starts_with_drafts_off_or_approved(start, monkeypatch):
    monkeypatch.setattr(gmail_drafts, "NOTICE_APPROVED", False)
    assert start(hosted=True, FLOWPILOT_GMAIL_DRAFTS="0")
    monkeypatch.setattr(gmail_drafts, "NOTICE_APPROVED", True)
    assert start(hosted=True)


def test_deleting_data_does_not_need_an_approved_notice(monkeypatch):
    """``delete_gmail_draft_data`` reads only the settings, so it works before approval."""
    monkeypatch.setattr(gmail_drafts, "NOTICE_APPROVED", False)
    assert GmailDraftSettings.from_environment(ENV).enabled


# The text the owner is asked to approve. It is NOT approved yet. Approving it means setting
# NOTICE_APPROVED and this test to True together; changing the text needs a new
# disclosure_version, a new pin, and approval of the new text.
PROPOSED_NOTICE_SHA256 = "407a070f1ca0e97206182f644eafeb80fd77be5e0ad5eaa338fda5042cd4f958"


def test_the_notice_is_pinned_and_not_approved_yet():
    digest = hashlib.sha256(GMAIL_DRAFTS.disclosure.encode()).hexdigest()
    assert gmail_drafts.NOTICE_APPROVED is False
    assert (digest, GMAIL_DRAFTS.disclosure_version) == (PROPOSED_NOTICE_SHA256, 1)
