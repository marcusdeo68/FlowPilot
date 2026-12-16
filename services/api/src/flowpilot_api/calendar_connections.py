"""Connect and disconnect one person's Google Calendar, read-only (0117).

Off unless ``FLOWPILOT_CALENDAR=1``. It uses its own Google Cloud project, because
revoking one Google grant removes every scope the same project was given (decision
0057). The connection rules are in ``provider_connections.py``.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, text

from flowpilot_api.calendar_client import CALENDAR_READONLY, CalendarClient, HttpCalendarClient
from flowpilot_api.google_client import AUTHORIZE_URL, GOOGLE_ISSUER
from flowpilot_api.google_connections import GoogleConnectionService, google_settings
from flowpilot_api.plain_text import one_line
from flowpilot_api.provider_connections import (
    Account,
    ProviderSettings,
    ProviderSpec,
    delete_connections,
    revoke_deleted,
)
from flowpilot_api.token_crypto import TokenKeys

CALENDAR = ProviderSpec(
    name="calendar",
    label="Google Calendar",
    company="Google",
    scope=CALENDAR_READONLY,
    authorize_url=AUTHORIZE_URL,
    authorize_params=(
        ("response_type", "code"),
        ("scope", CALENDAR_READONLY),
        ("access_type", "offline"),
        ("prompt", "consent"),
    ),
    issuer=GOOGLE_ISSUER,
    scope_needed=(
        "FlowPilot needs permission to see the events on your calendar to import them."
        " Nothing was connected."
    ),
    disclosure_version=1,
    disclosure=(
        "Connecting lets FlowPilot see the events on the Google calendars you own."
        " FlowPilot only reads your main calendar, only when you choose Import, and never"
        " changes anything in Google. Importing copies the title, time and location of the"
        " next 14 days' events into the open workspace as private events, and they appear"
        " in your reminders. Importing again updates them, except events you changed or"
        " shared in FlowPilot. You can disconnect at any time; imported events stay until"
        " you delete them."
    ),
)


@dataclass(frozen=True)
class CalendarSettings(ProviderSettings):
    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "CalendarSettings":
        env = os.environ if environ is None else environ
        found = google_settings(
            env,
            label=CALENDAR.label,
            flag="FLOWPILOT_CALENDAR",
            client_id="FLOWPILOT_CALENDAR_CLIENT_ID",
            client_secret="FLOWPILOT_CALENDAR_CLIENT_SECRET",
        )
        if found is None:
            return cls(enabled=False)
        # A client ID starts with its project's number, then "-" or, in old ones, ".". One
        # project for both would make disconnecting either remove the other.
        gmail = env.get("FLOWPILOT_GOOGLE_CLIENT_ID", "")
        if re.split("[-.]", found[0])[0] == re.split("[-.]", gmail)[0]:
            raise ValueError("Google Calendar needs its own Google Cloud project and client")
        return cls(True, *found)


class CalendarConnectionService(GoogleConnectionService[CalendarClient]):
    spec = CALENDAR

    @classmethod
    def from_environment(cls, engine: Engine, origin: str | None) -> "CalendarConnectionService":
        return cls(engine, CalendarSettings.from_environment(), origin=origin)

    def _http_client(self, settings: ProviderSettings) -> CalendarClient:
        return HttpCalendarClient(settings.client_id, settings.client_secret)

    def _account(self, client: CalendarClient, access_token: str) -> Account:
        # This scope cannot read an address or the calendar itself, but a list of
        # events carries the calendar's title. It also proves the API works.
        now = datetime.now(UTC)
        page = client.list_events(access_token, now, now + timedelta(minutes=1), None)
        return Account(name=one_line(page.name or "", 200) or "Main calendar")


@dataclass(frozen=True)
class DeletedCalendarData:
    connections: int
    pending: int
    events: int
    imported: int
    revoked: bool


def delete_for_subject(
    engine: Engine,
    issuer: str,
    subject: str,
    *,
    keys: TokenKeys | None = None,
    client: CalendarClient | None = None,
) -> DeletedCalendarData:
    """Operator deletion of one identity's Calendar connection and import records.

    Imported events are ordinary work and go with their workspaces, not here.
    """
    with engine.begin() as c:
        deleted = delete_connections(c, issuer, subject, CALENDAR.name)
        imported = c.execute(
            text("""DELETE FROM calendar_imported_events e USING users u
            WHERE e.user_id=u.id AND u.issuer=:issuer AND u.subject=:subject"""),
            {"issuer": issuer, "subject": subject},
        ).rowcount
    return DeletedCalendarData(
        len(deleted.rows),
        deleted.pending,
        deleted.events,
        imported,
        revoke_deleted(deleted, CALENDAR.name, keys, client),
    )
