"""Connect a separate Gmail permission that can only be used to save reply drafts (0121a).

Off unless ``FLOWPILOT_GMAIL_DRAFTS=1``. It uses its own Google Cloud project, so
removing it never removes Gmail reading, and the reverse (decision 0064). Google's
``gmail.compose`` permission could also send; FlowPilot's code never does.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import Engine

from flowpilot_api.gmail_draft_client import GMAIL_COMPOSE, GmailDraftClient, HttpGmailDraftClient
from flowpilot_api.google_client import AUTHORIZE_URL, GOOGLE_ISSUER
from flowpilot_api.google_connections import GoogleConnectionService, google_settings
from flowpilot_api.provider_connections import Account, ProviderSettings, ProviderSpec

GMAIL_DRAFTS = ProviderSpec(
    name="gmaildraft",
    label="Gmail drafts",
    company="Google",
    scope=GMAIL_COMPOSE,
    authorize_url=AUTHORIZE_URL,
    authorize_params=(
        ("response_type", "code"),
        ("scope", GMAIL_COMPOSE),
        ("access_type", "offline"),
        ("prompt", "consent"),
    ),
    issuer=GOOGLE_ISSUER,
    scope_needed=(
        "FlowPilot needs permission to manage drafts to save the replies you approve."
        " Nothing was connected."
    ),
    disclosure_version=1,
    # Awaiting the owner's approval before the feature is turned on (0121a).
    disclosure=(
        "Connecting lets FlowPilot save reply drafts in your Gmail. Google's permission also"
        " allows sending and changing email; FlowPilot only creates a draft after you approve"
        " its exact recipient, subject and text, and never sends, changes or deletes anything."
        " You send the draft yourself from Gmail. Disconnecting leaves saved drafts in Gmail."
    ),
)


@dataclass(frozen=True)
class GmailDraftSettings(ProviderSettings):
    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "GmailDraftSettings":
        env = os.environ if environ is None else environ
        found = google_settings(
            env,
            label=GMAIL_DRAFTS.label,
            flag="FLOWPILOT_GMAIL_DRAFTS",
            client_id="FLOWPILOT_GMAIL_DRAFTS_CLIENT_ID",
            client_secret="FLOWPILOT_GMAIL_DRAFTS_CLIENT_SECRET",
        )
        if found is not None and env.get("FLOWPILOT_GMAIL", "0") != "1":
            raise ValueError("FLOWPILOT_GMAIL_DRAFTS requires FLOWPILOT_GMAIL=1")
        return cls(enabled=False) if found is None else cls(True, *found)


class GmailDraftConnectionService(GoogleConnectionService[GmailDraftClient]):
    spec = GMAIL_DRAFTS

    @classmethod
    def from_environment(cls, engine: Engine, origin: str | None) -> "GmailDraftConnectionService":
        return cls(engine, GmailDraftSettings.from_environment(), origin=origin)

    def _http_client(self, settings: ProviderSettings) -> GmailDraftClient:
        return HttpGmailDraftClient(settings.client_id, settings.client_secret)

    def _account(self, client: GmailDraftClient, access_token: str) -> Account:
        return Account(email=client.profile(access_token))
