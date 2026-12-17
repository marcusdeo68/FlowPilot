"""Importing Google Calendar on PostgreSQL with a fake Google (0117). No network."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import test_gmail_connections as gc
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import calendar_import, delete_calendar_data, my_data, purge_expired
from flowpilot_api.calendar_client import FakeCalendarClient
from flowpilot_api.calendar_connections import (
    CalendarConnectionService,
    CalendarSettings,
    delete_for_subject,
)
from flowpilot_api.calendar_import import CalendarImportService, purge_calendar_imports
from flowpilot_api.gmail_connections import GmailConnectionService
from flowpilot_api.google_client import (
    FakeGoogleClient,
    GoogleGrantExpired,
    GoogleNotFound,
    GoogleRateLimited,
    GoogleUnavailable,
)
from flowpilot_api.work_service import Principal, WorkService
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres

ORIGIN = gc.ORIGIN
BASE = "/api/v2/connections/calendar"
SETTINGS = CalendarSettings(
    True, "456-synthetic.apps.googleusercontent.com", gc.SECRET, gc.SETTINGS.keys
)
rows = gc.rows


@pytest.fixture
def env(setup, token_tools):
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    gmail, calendar = FakeGoogleClient(), FakeCalendarClient()
    app = create_workspace_app(
        engine=engine,
        verifier=verifier,
        browser_origin=ORIGIN,
        gmail=lambda e: GmailConnectionService(e, gc.SETTINGS, origin=ORIGIN, client=gmail),
        calendar=lambda e: CalendarConnectionService(e, SETTINGS, origin=ORIGIN, client=calendar),
    )
    return SimpleNamespace(
        app=app,
        engine=engine,
        sign=sign,
        fake=calendar,
        gmail=gmail,
        users=users,
        workspace=workspace,
        issuer=config.issuer,
    )


def google_event(number, *, hours=None, **changes):
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start += timedelta(hours=hours or number + 1)
    return {
        "id": f"event{number}",
        "status": "confirmed",
        "eventType": "default",
        "summary": f"Meeting {number}",
        "start": {"dateTime": start.isoformat(), "timeZone": "Europe/Paris"},
        "end": {"dateTime": (start + timedelta(hours=1)).isoformat()},
    } | changes


def begin(client, headers):
    started = client.post(BASE + "/start", json={"disclosure_version": 1}, headers=headers)
    assert started.status_code == 200, started.text
    url = started.json()["authorization_url"]
    return {k: v[0] for k, v in gc.parse_qs(gc.urlsplit(url).query).items()}


def finish(client, state):
    back = {"state": state, "code": gc.CODE, "iss": gc.GOOGLE_ISSUER}
    page = client.get(BASE + "/callback?" + gc.urlencode(back))
    assert "Finish connecting Google Calendar" in page.text
    return client.post(
        BASE + "/complete",
        data=gc.hidden(page),
        headers={"Origin": ORIGIN},
        follow_redirects=False,
    )


@pytest.fixture
def connected(env):
    client, headers = gc.browser(env)
    assert finish(client, begin(client, headers)["state"]).status_code == 303
    return client, headers


def run(env, connected, workspace=None):
    client, headers = connected
    with env.engine.begin() as c:  # Skip the one-minute wait, which its own test covers.
        c.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    return client.post(
        BASE + "/import", json={"workspace_id": str(workspace or env.workspace)}, headers=headers
    )


def counts(response):
    assert response.status_code == 200, response.text
    return {k: v for k, v in response.json().items() if v}


def work(env):
    return rows(env, "SELECT * FROM work_items WHERE kind='event' ORDER BY starts_at, title")


def by_title(env):
    return {r["title"]: r for r in work(env)}


def test_import_adds_private_events_and_a_second_import_changes_nothing(env, connected):
    env.fake.listing = [
        google_event(1, location="Room 4"),
        google_event(2, eventType="birthday"),
        google_event(3, status="cancelled"),
        google_event(4, attendees=[{"self": True, "responseStatus": "declined"}]),
    ]
    assert counts(run(env, connected)) == {"added": 1, "skipped": 1}
    (stored,) = work(env)
    assert (stored["title"], stored["status"], stored["visibility"]) == (
        "Meeting 1",
        "scheduled",
        "private",
    )
    assert stored["creator_id"] == env.users["member"]
    assert stored["time_zone"] == "Europe/Paris" and "Room 4" in stored["description"]
    start, end = env.fake.windows[-1]
    assert end - start == timedelta(days=14)
    assert abs(datetime.now(UTC) - start) < timedelta(minutes=1)
    (audit,) = rows(
        env, "SELECT operation, version FROM audit_events WHERE work_id=:w", w=stored["id"]
    )
    assert (audit["operation"], audit["version"]) == ("created", 1)

    assert counts(run(env, connected)) == {"skipped": 1}
    assert work(env) == [stored]
    # Nobody else sees it.
    owner, owner_headers = gc.browser(env, "owner")
    path = f"/api/v2/workspaces/{env.workspace}/work"
    listed = owner.get(path, headers=owner_headers)
    assert listed.status_code == 200 and "Meeting 1" not in listed.text


def test_changes_and_cancellations_in_google_follow_untouched_events(env, connected):
    env.fake.listing = [google_event(n) for n in range(1, 5)]
    assert counts(run(env, connected)) == {"added": 4}
    moved = google_event(1, hours=50, summary="Moved")
    env.fake.listing = [google_event(2, status="cancelled"), moved]
    env.fake.single = {
        "event3": {"id": "event3", "status": "cancelled"},
        "event4": google_event(4, hours=24 * 20),  # Moved past the window.
    }
    assert counts(run(env, connected)) == {"updated": 2, "canceled": 2}
    assert env.fake.looked_up == ["event3", "event4"]
    stored = by_title(env)
    assert stored["Moved"]["version"] == 2 and stored["Moved"]["status"] == "scheduled"
    assert stored["Meeting 2"]["status"] == stored["Meeting 3"]["status"] == "canceled"
    assert stored["Meeting 4"]["starts_at"] > datetime.now(UTC) + timedelta(days=19)
    (audit,) = rows(
        env,
        "SELECT operation, from_status, to_status FROM audit_events WHERE work_id=:w AND version=2",
        w=stored["Meeting 3"]["id"],
    )
    assert tuple(audit.values()) == ("status_changed", "scheduled", "canceled")
    # FlowPilot keeps following events that only it changed.
    env.fake.listing = [google_event(1, summary="Again")]
    env.fake.single = {}
    assert counts(run(env, connected)) == {"updated": 1}


def test_an_event_the_import_canceled_returns_when_google_brings_it_back(env, connected):
    def invitation(answer):
        return google_event(1, attendees=[{"self": True, "responseStatus": answer}])

    env.fake.listing = [invitation("accepted")]
    assert counts(run(env, connected)) == {"added": 1}
    env.fake.listing = [invitation("declined")]
    assert counts(run(env, connected)) == {"canceled": 1}
    assert counts(run(env, connected)) == {}
    env.fake.listing = [invitation("accepted")]
    assert counts(run(env, connected)) == {"added": 1}
    assert counts(run(env, connected)) == {}
    # The canceled event stays as history; the new one is the one that is followed.
    assert sorted((r["status"], r["version"]) for r in work(env)) == [
        ("canceled", 2),
        ("scheduled", 1),
    ]
    env.fake.listing = [invitation("accepted") | {"summary": "Renamed"}]
    assert counts(run(env, connected)) == {"updated": 1}
    # After the person cancels the new one, it stays canceled.
    (current,) = [r for r in work(env) if r["status"] == "scheduled"]
    WorkService(env.engine).transition(
        Principal(env.issuer, "member"),
        env.workspace,
        current["id"],
        target="canceled",
        expected_version=2,
    )
    assert counts(run(env, connected)) == {}
    assert {r["status"] for r in work(env)} == {"canceled"}


def test_events_google_cannot_find_never_hide_a_later_cancellation(env, connected, monkeypatch):
    monkeypatch.setattr(calendar_import, "LOOKUP_LIMIT", 2)
    env.fake.listing = [google_event(n) for n in range(1, 6)]
    assert counts(run(env, connected)) == {"added": 5}
    env.fake.listing = []
    env.fake.single = {"event5": {"id": "event5", "status": "cancelled"}}
    assert counts(run(env, connected)) == {"more": True}
    assert counts(run(env, connected)) == {"more": True}
    assert counts(run(env, connected)) == {"canceled": 1}  # Every event has been asked about.
    assert env.fake.looked_up == ["event1", "event2", "event3", "event4", "event5", "event1"]
    # Later imports keep asking in turn, so a cancellation is still found.
    env.fake.single = {"event4": {"id": "event4", "status": "cancelled"}}
    assert counts(run(env, connected)) == {}
    assert counts(run(env, connected)) == {"canceled": 1}
    # An answer older than an hour counts as waiting again.
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE calendar_imported_events
            SET looked_up_at=looked_up_at - interval '2 hours'""")
        )
    assert counts(run(env, connected)) == {"more": True}


def test_a_cancellation_over_the_write_limit_is_asked_about_again_first(
    env, connected, monkeypatch
):
    env.fake.listing = [google_event(n) for n in range(1, 4)]
    run(env, connected)
    monkeypatch.setattr(calendar_import, "WRITE_LIMIT", 1)
    monkeypatch.setattr(calendar_import, "LOOKUP_LIMIT", 2)
    env.fake.listing = []
    env.fake.single = {f"event{n}": {"id": f"event{n}", "status": "cancelled"} for n in (1, 2)}
    assert counts(run(env, connected)) == {"canceled": 1, "more": True}
    assert counts(run(env, connected)) == {"canceled": 1}
    assert env.fake.looked_up == ["event1", "event2", "event2", "event3"]


def test_an_event_that_google_cannot_find_is_never_canceled(env, connected):
    env.fake.listing = [google_event(1), google_event(2)]
    run(env, connected)
    env.fake.listing = []
    env.fake.single = {"event1": GoogleNotFound("status_404")}
    assert counts(run(env, connected)) == {}
    assert env.fake.looked_up == ["event1", "event2"]
    assert [r["status"] for r in work(env)] == ["scheduled"] * 2


def test_edited_shared_canceled_and_deleted_events_are_left_alone(env, connected):
    env.fake.listing = [google_event(n) for n in range(1, 5)]
    run(env, connected)
    ids = {title: row["id"] for title, row in by_title(env).items()}
    client, headers = connected
    base = f"/api/v2/workspaces/{env.workspace}/work/"
    edited = client.patch(
        f"{base}{ids['Meeting 1']}/event-details",
        json={"details": {"title": "Mine", "description": None}, "expected_version": 1},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    member = Principal(env.issuer, "member")
    service = WorkService(env.engine)
    with env.engine.begin() as c:  # Sharing raises the version in the same way.
        c.execute(
            text("UPDATE work_items SET visibility='workspace', version=2 WHERE id=:id"),
            {"id": ids["Meeting 2"]},
        )
    for title in ("Meeting 3", "Meeting 4"):
        service.transition(member, env.workspace, ids[title], target="canceled", expected_version=1)
    service.delete_work(member, env.workspace, ids["Meeting 4"], expected_version=2)
    before = work(env)
    assert len(before) == 3
    env.fake.listing = [google_event(n, summary="Changed in Google") for n in range(1, 5)]
    assert counts(run(env, connected)) == {"kept": 2, "deleted": 1}
    env.fake.listing = [google_event(n, status="cancelled") for n in range(1, 5)]
    assert counts(run(env, connected)) == {"kept": 2}
    assert work(env) == before
    ledger = rows(env, "SELECT * FROM calendar_imported_events WHERE event_id='event4'")
    assert [r["work_id"] for r in ledger] == [None]


def test_another_workspace_gets_no_second_copy(env, connected):
    other = uuid4()
    with env.engine.begin() as c:
        c.execute(text("INSERT INTO workspaces (id, name) VALUES (:w, 'Second')"), {"w": other})
        c.execute(
            text("""INSERT INTO memberships (user_id, workspace_id, role, active)
            VALUES (:u, :w, 'member', true)"""),
            {"u": env.users["member"], "w": other},
        )
    env.fake.listing = [google_event(1)]
    run(env, connected)
    env.fake.listing = [google_event(1, summary="Changed"), google_event(2)]
    assert counts(run(env, connected, other)) == {"added": 1, "elsewhere": 1}
    assert set(by_title(env)) == {"Meeting 1", "Meeting 2"}
    # The event of the other workspace is not looked up or canceled from here either.
    env.fake.listing = []
    assert counts(run(env, connected, other)) == {}
    assert env.fake.looked_up == ["event2"]


def test_limits_per_click(env, connected, monkeypatch):
    monkeypatch.setattr(calendar_import, "WRITE_LIMIT", 3)
    monkeypatch.setattr(calendar_import, "LOOKUP_LIMIT", 2)
    env.fake.page_size = 2
    env.fake.listing = [google_event(n) for n in range(1, 6)]
    assert counts(run(env, connected)) == {"added": 3, "more": True}
    assert set(by_title(env)) == {"Meeting 1", "Meeting 2", "Meeting 3"}
    assert counts(run(env, connected)) == {"added": 2}
    env.fake.listing = []
    env.fake.single = {f"event{n}": {"id": f"event{n}", "status": "cancelled"} for n in range(1, 6)}
    assert counts(run(env, connected)) == {"canceled": 2, "more": True}
    # A list that is too long is incomplete, so nothing is looked up.
    env.fake.looked_up.clear()
    env.fake.listing = [google_event(n) for n in range(10, 20)]
    assert counts(run(env, connected)) == {"added": 3, "more": True}
    assert env.fake.looked_up == []


@pytest.mark.parametrize(
    ("error", "stopped"),
    [(GoogleRateLimited("status_429"), "busy"), (GoogleUnavailable("timeout"), "unavailable")],
)
def test_a_failure_midway_keeps_what_was_read_and_cancels_nothing(env, connected, error, stopped):
    env.fake.page_size = 1
    env.fake.listing = [google_event(1), google_event(2)]
    env.fake.list_errors = {1: error}
    assert counts(run(env, connected)) == {"added": 1, "more": True, "stopped": stopped}
    assert env.fake.looked_up == []
    env.fake.list_errors = {}
    env.fake.listing = [google_event(3)]
    env.fake.single = {"event1": error}
    assert counts(run(env, connected)) == {"added": 1, "more": True, "stopped": stopped}
    assert [r["status"] for r in work(env)] == ["scheduled"] * 2
    env.fake.list_errors = {0: error}
    assert run(env, connected).status_code == 503


def test_a_slow_calendar_stops_at_the_time_budget(env, connected):
    ticks = iter([0.0, 21.0])
    connections = CalendarConnectionService(env.engine, SETTINGS, origin=ORIGIN, client=env.fake)
    service = CalendarImportService(connections, WorkService(env.engine), clock=lambda: next(ticks))
    env.fake.page_size = 1
    env.fake.listing = [google_event(1), google_event(2)]
    result = service.import_window(Principal(env.issuer, "member"), env.workspace)
    assert (result.added, result.more, result.stopped) == (1, True, "deadline")


def test_an_expired_grant_and_the_cooldown_are_explained(env, connected):
    client, headers = connected
    body = {"workspace_id": str(env.workspace)}
    assert client.post(BASE + "/import", json=body, headers=headers).status_code == 200
    again = client.post(BASE + "/import", json=body, headers=headers)
    assert again.status_code == 409 and "a moment ago" in again.json()["detail"]
    env.fake.refresh_error = GoogleGrantExpired("invalid_grant")
    expired = run(env, connected)
    assert expired.status_code == 409
    assert expired.json()["detail"] == "Google Calendar access expired. Connect again to continue."
    assert client.get(BASE, headers=headers).json()["status"] == "expired"


@pytest.mark.parametrize("change", ["disconnect", "reconnect", "role"])
def test_a_change_while_google_is_read_stores_nothing(env, connected, change):
    client, headers = connected
    env.fake.listing = [google_event(1)]

    def interrupt():
        env.fake.on_list = None
        if change == "role":
            with env.engine.begin() as c:
                c.execute(
                    text("UPDATE memberships SET role='observer' WHERE user_id=:u"),
                    {"u": env.users["member"]},
                )
        elif change == "disconnect":
            assert client.post(BASE + "/disconnect", headers=headers).status_code == 200
        else:
            # Only a name identifies a calendar, so any reconnect may be another account.
            assert finish(client, begin(client, headers)["state"]).status_code == 303

    env.fake.on_list = interrupt
    response = run(env, connected)
    assert response.status_code == (403 if change == "role" else 409), response.text
    assert work(env) == [] and rows(env, "SELECT * FROM calendar_imported_events") == []


def test_only_a_writing_member_in_a_browser_session_can_import(env):
    for subject in ("observer", "outsider"):
        assert run(env, gc.browser(env, subject)).status_code == 403
    client = TestClient(env.app, base_url=ORIGIN)
    bearer = {"Authorization": f"Bearer {env.sign('member')}"}
    assert run(env, (client, bearer)).status_code == 401
    unconnected = run(env, gc.browser(env))
    assert unconnected.status_code == 409
    assert unconnected.json()["detail"] == "Connect Google Calendar first."


def test_gmail_and_calendar_connect_side_by_side(env):
    client, headers = gc.browser(env)
    # Two starts are pending at once, each with its own cookie and state.
    query = begin(client, headers)
    assert query["scope"] == "https://www.googleapis.com/auth/calendar.events.owned.readonly"
    assert query["client_id"] == SETTINGS.client_id
    assert query["redirect_uri"] == ORIGIN + BASE + "/callback"
    assert gc.connect(client, headers).status_code == 303
    assert finish(client, query["state"]).status_code == 303
    status = client.get(BASE, headers=headers).json()
    assert (status["account_name"], status["account_email"]) == (env.fake.name, None)
    assert client.post(BASE + "/disconnect", headers=headers).json()["revoked"] is True
    assert env.fake.revoked == ["1//synthetic-calendar-token-1"] and env.gmail.revoked == []
    assert client.get(gc.BASE, headers=headers).json()["connected"] is True


def test_calendar_is_off_by_default(setup, token_tools):
    _, verifier, sign = token_tools
    app = create_workspace_app(engine=setup[0].engine, verifier=verifier, browser_origin=ORIGIN)
    client = TestClient(app, base_url=ORIGIN)
    auth = {"Authorization": f"Bearer {sign('member')}"}
    assert client.get(BASE, headers=auth).status_code == 404
    assert client.get(BASE + "/callback?state=x").status_code == 404


def test_export_has_the_connection_and_records_but_no_token(env, connected, monkeypatch):
    client, headers = connected
    env.fake.listing = [google_event(1), google_event(2)]
    run(env, connected)
    path = f"/api/v2/workspaces/{env.workspace}/export"
    response = client.get(path, headers=headers)
    document = response.json()
    assert [c["account_name"] for c in document["calendar"]["connections"]] == [env.fake.name]
    assert {r["event_id"] for r in document["calendar"]["imported_events"]} == {"event1", "event2"}
    assert document["gmail"]["connections"] == [] and "synthetic-calendar" not in response.text
    # Work has its own, higher limit, so a busy calendar cannot block the export.
    assert my_data.WORK_LIMIT == 5000 and my_data.HISTORY_LIMIT == 25_000
    monkeypatch.setattr(my_data, "WORK_LIMIT", 1)
    assert client.get(path, headers=headers).status_code == 413


def test_operator_deletion_and_retention(env, connected, monkeypatch, capsys):
    env.fake.listing = [google_event(1), google_event(2)]
    run(env, connected)
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE calendar_imported_events SET imported_at=now() - interval '366 days',
            work_id=CASE WHEN event_id='event1' THEN NULL ELSE work_id END""")
        )
    # Only records whose event is gone expire.
    monkeypatch.setattr(purge_expired, "create_database_engine", lambda: gc._Undisposed(env.engine))
    assert purge_expired.main([]) == 0
    assert (
        "Deleted 0 pending Google Calendar connection(s), 0 Google Calendar connection event(s)"
        " and 1 imported-event record(s)."
    ) in capsys.readouterr().out
    left = rows(env, "SELECT * FROM calendar_imported_events")
    assert [r["event_id"] for r in left] == ["event2"]
    assert purge_calendar_imports(env.engine) == 0

    monkeypatch.setattr(
        delete_calendar_data, "create_database_engine", lambda: gc._Undisposed(env.engine)
    )
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", env.issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", env.issuer + "/jwks")
    assert delete_calendar_data.main(["--subject", "member"]) == 0
    assert capsys.readouterr().out == (
        "Deleted 1 Google Calendar connection(s), 1 pending connection(s), 1 connection event(s)"
        " and 1 imported-event record(s).\n"
        "Google Calendar is turned off here, so Google was not asked to revoke the access. The person can"
        " remove FlowPilot in their Google Account.\n"
    )
    assert len(work(env)) == 2  # The events are the person's work and stay.


def test_migration_downgrade_refuses_while_calendar_records_exist(env, connected, pg):
    _, config = pg
    env.fake.listing = [google_event(1)]
    run(env, connected)
    for allowed in (False, True):
        refused = pytest.raises(DBAPIError, match="Cannot downgrade")
        with nullcontext() if allowed else refused, env.engine.begin() as c:
            config.attributes["connection"] = c
            command.downgrade(config, "0028_provider_connect")
            command.upgrade(config, "head")
        delete_for_subject(env.engine, env.issuer, "member")
    assert rows(env, "SELECT * FROM calendar_imported_events") == []
    assert isinstance(work(env)[0]["id"], UUID)


def test_overlapping_imports_bring_a_returned_event_back_once(env, connected, monkeypatch):
    env.fake.listing = [google_event(1)]
    run(env, connected)
    env.fake.listing = [google_event(1, status="cancelled")]
    run(env, connected)
    env.fake.listing = [google_event(1)]
    real = calendar_import.CalendarImportService._refresh
    stale = []

    def overtaken(self, c, member, event_id, row, event, full):
        # Another import that read the same ledger row gets there first.
        stale.append(real(self, c, member, event_id, row, event, full))
        return real(self, c, member, event_id, row, event, full)

    monkeypatch.setattr(calendar_import.CalendarImportService, "_refresh", overtaken)
    run(env, connected)
    assert stale == ["added"]
    assert sorted(w["status"] for w in work(env)) == ["canceled", "scheduled"]
