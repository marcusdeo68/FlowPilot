"""Importing labelled Gmail messages on PostgreSQL with a fake Google (0113). No network."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
import test_gmail_connections as gc
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import delete_gmail_data, gmail_import, purge_expired
from flowpilot_api.gmail_connections import GmailConnectionService, delete_for_subject
from flowpilot_api.gmail_import import (
    IMPORT_LIMIT,
    GmailImportService,
    purge_gmail_imports_all,
    purge_imported_sources,
)
from flowpilot_api.google_client import (
    GmailLabel,
    GoogleGrantExpired,
    GoogleNotFound,
    GoogleRateLimited,
    GoogleRejected,
    GoogleTooLarge,
    GoogleUnavailable,
)
from flowpilot_api.provider_connections import ImportTooSoon
from flowpilot_api.work_service import ManualSource, Principal, WorkService
from flowpilot_api.workspace_api import create_workspace_app
from flowpilot_api.write_limits import WriteLimiter, WriteRateLimited
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError, SQLAlchemyError
from test_gmail_text import message, part

pytestmark = pytest.mark.postgres

env = gc.env
BASE, ORIGIN = gc.BASE, gc.ORIGIN
rows, events = gc.rows, gc.events


def mailbox(env, count, prefix="a"):
    """``count`` labelled emails, newest first as Gmail lists them."""
    env.fake.messages = {
        f"{prefix}{n}": message(part("text/plain", f"Body {prefix}{n}"), Subject=f"Email {n}")
        | {"id": f"{prefix}{n}"}
        for n in range(count)
    }


@pytest.fixture
def connected(env):
    client, headers = gc.browser(env)
    assert gc.connect(client, headers).status_code == 303
    mailbox(env, 3)
    return client, headers


def importer(env, **options):
    connections = GmailConnectionService(env.engine, gc.SETTINGS, origin=ORIGIN, client=env.fake)
    return GmailImportService(connections, WorkService(env.engine), **options)


def run(env, client, headers, workspace=None):
    return client.post(
        BASE + "/import", json={"workspace_id": str(workspace or env.workspace)}, headers=headers
    )


def cool(env):
    with env.engine.begin() as c:
        c.execute(
            text("UPDATE provider_connections SET last_import_at=now() - interval '61 seconds'")
        )


def inbox(env, client, headers, workspace=None):
    path = f"/api/v2/workspaces/{workspace or env.workspace}/sources?limit=50"
    return client.get(path, headers=headers).json()["items"]


def result(imported=0, skipped=0, more=False, label_found=True, stopped=None):
    return {
        "imported": imported,
        "skipped": skipped,
        "more": more,
        "label_found": label_found,
        "stopped": stopped,
    }


def test_import_stores_private_sources_newest_on_top(env, connected, caplog):
    caplog.set_level(logging.DEBUG)
    client, headers = connected
    done = run(env, client, headers)
    assert done.status_code == 200 and done.json() == result(3)
    items = inbox(env, client, headers)
    assert [i["summary"] for i in items] == ["Email 0", "Email 1", "Email 2"]
    stored = rows(env, "SELECT * FROM source_items ORDER BY reference")
    assert [s["reference"] for s in stored] == ["gmail:a0", "gmail:a1", "gmail:a2"]
    assert {s["owner_id"] for s in stored} == {env.users["member"]}
    assert stored[0]["excerpt"].endswith("Subject: Email 0\n\nBody a0")
    ledger = rows(env, "SELECT * FROM gmail_imported_messages ORDER BY message_id")
    assert [(r["message_id"], r["source_id"]) for r in ledger] == [
        (s["reference"].removeprefix("gmail:"), s["id"]) for s in stored
    ]
    assert client.get(BASE, headers=headers).json()["last_import_at"] is not None
    # One refresh with the sealed token; the list used the label's ID.
    assert env.fake.refreshed == [env.fake.refresh_token + "-1"]
    assert env.fake.listed == [("Label_7", None)]

    # Nobody else, not even the workspace owner, can see them.
    owner, owner_headers = gc.browser(env, "owner")
    assert inbox(env, owner, owner_headers) == []
    path = f"/api/v2/workspaces/{env.workspace}/sources/{stored[0]['id']}"
    assert owner.get(path, headers=owner_headers).status_code == 404

    logged = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    for private in ("ya29.", env.fake.refresh_token, "Body a0", "Email 0", "ana@example.com"):
        assert private not in logged


def test_an_email_is_imported_once_even_after_its_source_is_deleted(env, connected):
    client, headers = connected
    run(env, client, headers)
    path = f"/api/v2/workspaces/{env.workspace}/sources/{inbox(env, client, headers)[0]['id']}"
    assert client.post(path + "/delete", headers=headers).status_code == 204
    assert rows(env, "SELECT message_id FROM gmail_imported_messages WHERE source_id IS NULL") == [
        {"message_id": "a0"}
    ]
    cool(env)
    env.fake.fetched.clear()
    assert run(env, client, headers).json() == result(0)
    assert env.fake.fetched == []
    # Another of the person's workspaces does not get a second copy either.
    other = client.post("/api/v2/workspaces", json={"name": "Second"}, headers=headers)
    assert other.status_code == 201, other.text
    cool(env)
    assert run(env, client, headers, other.json()["id"]).json() == result(0)
    env.fake.messages["new1"] = message(part("text/plain", "x")) | {"id": "new1"}
    cool(env)
    assert run(env, client, headers, other.json()["id"]).json() == result(1)


def test_disconnecting_keeps_imports_and_reconnecting_adds_no_duplicates(env, connected):
    client, headers = connected
    run(env, client, headers)
    client.post(BASE + "/disconnect", headers=headers)
    assert run(env, client, headers).json()["detail"] == "Connect Gmail first."
    assert len(inbox(env, client, headers)) == 3
    gc.connect(client, headers)
    assert run(env, client, headers).json() == result(0)


def test_a_click_imports_twenty_and_says_more_wait(env, connected):
    client, headers = connected
    mailbox(env, 30)
    env.fake.page_size = 8
    assert run(env, client, headers).json() == result(IMPORT_LIMIT, more=True)
    assert len(env.fake.fetched) == IMPORT_LIMIT
    cool(env)
    assert run(env, client, headers).json() == result(10)
    assert len(inbox(env, client, headers)) == 30


def test_the_label_must_be_a_user_label_with_the_exact_name(env, connected):
    client, headers = connected
    env.fake.label_list = [
        GmailLabel("L1", "Work/FlowPilot", "user"),
        GmailLabel("L2", "flowpilot", "user"),
        GmailLabel("L3", "FlowPilot", "system"),
    ]
    assert run(env, client, headers).json() == result(0, label_found=False)
    assert env.fake.listed == [] and inbox(env, client, headers) == []


def test_an_expired_grant_drops_the_token_and_reconnecting_restores_it(env, connected):
    client, headers = connected
    env.fake.refresh_error = GoogleGrantExpired("invalid_grant")
    expired = run(env, client, headers)
    assert expired.status_code == 409
    assert expired.json()["detail"] == "Gmail access expired. Connect again to continue."
    (row,) = rows(env, "SELECT * FROM provider_connections")
    assert (row["status"], row["key_id"], row["token_nonce"], row["token_ciphertext"]) == (
        "expired",
        None,
        None,
        None,
    )
    assert events(env) == ["connected", "expired"]
    assert client.get(BASE, headers=headers).json()["status"] == "expired"
    assert run(env, client, headers).status_code == 409 and len(env.fake.refreshed) == 1
    env.fake.refresh_error = None
    gc.connect(client, headers)
    cool(env)
    assert run(env, client, headers).json() == result(3)


def test_expiry_never_overwrites_a_newer_connection(env, connected):
    (before,) = rows(env, "SELECT * FROM provider_connections")
    client, headers = connected
    gc.connect(client, headers)
    connections = importer(env).connections
    assert connections.mark_expired(before["id"], before["user_id"], before["version"]) is False
    (after,) = rows(env, "SELECT * FROM provider_connections")
    assert after["status"] == "active" and after["token_ciphertext"] is not None
    assert "expired" not in events(env)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("refresh_error", GoogleRejected("status_401")),
        ("refresh_error", GoogleUnavailable("timeout")),
        ("scopes", frozenset({"https://mail.google.com/"})),
        ("token_type", "mac"),
    ],
)
def test_other_refresh_problems_are_retryable_and_keep_the_connection(env, connected, name, value):
    client, headers = connected
    setattr(env.fake, name, value)
    assert run(env, client, headers).status_code == 503
    (row,) = rows(env, "SELECT * FROM provider_connections")
    assert row["status"] == "active" and row["token_ciphertext"] is not None
    assert inbox(env, client, headers) == [] and events(env) == ["connected"]


@pytest.mark.parametrize("name", ["label_error", "list_error"])
@pytest.mark.parametrize(
    "error",
    [GoogleRateLimited("status_429"), GoogleUnavailable("timeout"), GoogleRejected("status_400")],
)
def test_a_label_or_list_failure_is_retryable_and_keeps_the_connection(env, connected, name, error):
    client, headers = connected
    setattr(env.fake, name, error)
    assert run(env, client, headers).status_code == 503
    (row,) = rows(env, "SELECT * FROM provider_connections")
    assert row["status"] == "active" and row["token_ciphertext"] is not None
    assert inbox(env, client, headers) == [] and events(env) == ["connected"]


def test_a_reconnect_while_the_old_token_is_refused_is_not_called_expired(env, connected):
    client, headers = connected

    def refresh(_token):
        assert gc.connect(client, headers).status_code == 303
        raise GoogleGrantExpired("invalid_grant")

    env.fake.refresh = refresh
    refused = run(env, client, headers)
    assert refused.status_code == 409 and "expired" not in refused.json()["detail"]
    assert client.get(BASE, headers=headers).json()["status"] == "active"


def test_an_omitted_refresh_scope_means_unchanged(env, connected):
    client, headers = connected
    env.fake.scopes = frozenset()
    assert run(env, client, headers).json() == result(3)


def test_bad_messages_are_skipped_and_retried_later(env, connected):
    client, headers = connected
    env.fake.get_errors = {"a0": GoogleRejected("invalid_response"), "a1": GoogleNotFound("x")}
    assert run(env, client, headers).json() == result(1, skipped=2)
    env.fake.get_errors = {}
    cool(env)
    assert run(env, client, headers).json() == result(2)


def test_an_oversized_message_keeps_its_headers(env, connected):
    client, headers = connected
    env.fake.get_errors = {"a1": GoogleTooLarge("response_too_large")}
    assert run(env, client, headers).json() == result(3)
    assert env.fake.fetched.count(("a1", True)) == 1
    (row,) = rows(env, "SELECT excerpt FROM source_items WHERE reference='gmail:a1'")
    assert row["excerpt"].endswith("(This email was too large to import its text.)")


def test_oversized_headers_never_block_the_emails_behind_them(env, connected):
    client, headers = connected
    env.fake.large_headers = {"a0"}
    assert run(env, client, headers).json() == result(3)
    (row,) = rows(env, "SELECT summary, excerpt FROM source_items WHERE reference='gmail:a0'")
    assert row["summary"] == "(no subject)" and "(unknown sender)" in row["excerpt"]
    assert row["excerpt"].endswith("(This email was too large to import its text.)")
    cool(env)
    assert run(env, client, headers).json() == result(0)


@pytest.mark.parametrize(
    ("error", "stopped"),
    [(GoogleRateLimited("status_429"), "busy"), (GoogleUnavailable("status_401"), "unavailable")],
)
def test_a_refusal_midway_keeps_what_was_read(env, connected, error, stopped):
    client, headers = connected
    env.fake.get_errors = {"a1": error}
    assert run(env, client, headers).json() == result(1, more=True, stopped=stopped)
    assert [i["summary"] for i in inbox(env, client, headers)] == ["Email 0"]
    assert events(env) == ["connected"]  # Only a refused refresh proves expiry.


def test_a_slow_mailbox_stops_at_the_time_budget(env, connected):
    # The start, then one look before each email.
    ticks = iter([0.0, 1.0, 19.0, 21.0])
    service = importer(env, clock=lambda: next(ticks))
    done = service.import_labelled(Principal(env.issuer, "member"), env.workspace)
    assert (done.imported, done.more, done.stopped) == (2, True, "deadline")


def test_one_import_a_minute_and_parallel_clicks_run_once(env, connected):
    client, headers = connected
    assert run(env, client, headers).status_code == 200
    again = run(env, client, headers)
    assert again.status_code == 409 and "a moment ago" in again.json()["detail"]
    assert len(env.fake.refreshed) == 1

    cool(env)
    mailbox(env, 3, prefix="b")
    service = importer(env)
    gate = Barrier(2)

    def click():
        gate.wait()
        try:
            return service.import_labelled(Principal(env.issuer, "member"), env.workspace).imported
        except ImportTooSoon:
            return None

    with ThreadPoolExecutor(2) as pool:
        outcomes = [f.result() for f in [pool.submit(click) for _ in range(2)]]
    assert sorted(outcomes, key=str) == [3, None]


@pytest.mark.parametrize("reconnect", [False, True])
def test_disconnecting_midway_stores_nothing(env, connected, reconnect):
    client, headers = connected

    def leave(message_id):
        env.fake.on_get = None
        assert client.post(BASE + "/disconnect", headers=headers).status_code == 200
        if reconnect:
            assert gc.connect(client, headers).status_code == 303

    env.fake.on_get = leave
    gone = run(env, client, headers)
    assert gone.status_code == 409 and "nothing was imported" in gone.json()["detail"]
    assert rows(env, "SELECT * FROM source_items") == []
    assert rows(env, "SELECT * FROM gmail_imported_messages") == []


def test_losing_write_access_midway_stores_nothing(env, connected):
    client, headers = connected

    def demote(message_id):
        with env.engine.begin() as c:
            c.execute(
                text("UPDATE memberships SET role='observer' WHERE user_id=:user"),
                {"user": env.users["member"]},
            )

    env.fake.on_get = demote
    assert run(env, client, headers).status_code == 403
    assert rows(env, "SELECT * FROM source_items") == []


def test_a_hand_made_source_with_the_same_reference_is_left_alone(env, connected):
    client, headers = connected
    WorkService(env.engine).create_source(
        Principal(env.issuer, "member"),
        env.workspace,
        ManualSource(reference="gmail:a1", summary="Mine", excerpt="Typed"),
    )
    assert run(env, client, headers).json() == result(2, skipped=1)
    (mine,) = rows(env, "SELECT summary FROM source_items WHERE reference='gmail:a1'")
    assert mine["summary"] == "Mine"
    assert rows(env, "SELECT * FROM gmail_imported_messages WHERE message_id='a1'") == []


def test_only_a_writing_browser_session_of_a_writing_member_can_import(env, connected, monkeypatch):
    client, headers = connected
    body = {"workspace_id": str(env.workspace)}
    bearer = TestClient(env.app, base_url=ORIGIN)
    auth = {"Authorization": f"Bearer {env.sign('member')}"}
    assert bearer.post(BASE + "/import", json=body, headers=auth).status_code == 401
    reader, reader_headers = gc.browser(env, scope="flowpilot:read")
    assert reader.post(BASE + "/import", json=body, headers=reader_headers).status_code == 403
    assert client.post(BASE + "/import", json=body, headers={"Origin": ORIGIN}).status_code == 403
    assert run(env, client, headers, uuid4()).status_code == 403
    for subject in ("outsider", "observer"):
        other, other_headers = gc.browser(env, subject)
        assert run(env, other, other_headers).status_code == 403
    for bad in ({}, {"workspace_id": "x"}, body | {"label": "INBOX"}):
        assert client.post(BASE + "/import", json=bad, headers=headers).status_code == 422

    def refuse(self, principal):
        raise WriteRateLimited(30)

    monkeypatch.setattr(WriteLimiter, "admit", refuse)
    assert run(env, client, headers).status_code == 429
    assert env.fake.refreshed == []
    (row,) = rows(env, "SELECT last_import_at FROM provider_connections")
    assert row["last_import_at"] is None


def test_import_is_absent_when_gmail_is_off(setup, token_tools):
    service, workspace, *_ = setup
    _, verifier, sign = token_tools
    app = create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=ORIGIN)
    answer = TestClient(app, base_url=ORIGIN).post(
        BASE + "/import",
        json={"workspace_id": str(workspace)},
        headers={"Authorization": f"Bearer {sign('member')}"},
    )
    assert answer.status_code == 404


def test_a_database_failure_is_retryable(env, connected, monkeypatch):
    client, headers = connected

    def fail(self, *args):
        raise SQLAlchemyError("down")

    with monkeypatch.context() as broken:
        broken.setattr(GmailImportService, "_store", fail)
        assert run(env, client, headers).status_code == 503
    cool(env)
    assert run(env, client, headers).json() == result(3)


def test_export_lists_imports_without_a_token(env, connected):
    client, headers = connected
    run(env, client, headers)
    path = f"/api/v2/workspaces/{env.workspace}/export"
    exported = client.get(path, headers=headers).json()
    assert {s["reference"] for s in exported["sources"]} == {"gmail:a0", "gmail:a1", "gmail:a2"}
    assert {m["message_id"] for m in exported["gmail"]["imported_messages"]} == {"a0", "a1", "a2"}
    assert env.fake.refresh_token not in str(exported) and "ya29." not in str(exported)
    owner, owner_headers = gc.browser(env, "owner")
    assert owner.get(path, headers=owner_headers).json()["gmail"]["imported_messages"] == []


def age(env, days, where="TRUE"):
    with env.engine.begin() as c:
        c.execute(
            text(
                "UPDATE gmail_imported_messages"
                f" SET imported_at=now() - make_interval(days => :days) WHERE {where}"
            ),
            {"days": days},
        )


def test_retention_deletes_only_old_unused_imports(env, connected, monkeypatch, capsys):
    client, headers = connected
    mailbox(env, 5)
    run(env, client, headers)
    by_ref = {r["reference"]: r["id"] for r in rows(env, "SELECT id, reference FROM source_items")}
    base = f"/api/v2/workspaces/{env.workspace}"
    # a0 becomes a task, so it is evidence; a1 only has a suggestion; a2 is recent.
    for ref in ("gmail:a0", "gmail:a1"):
        proposed = client.put(f"{base}/sources/{by_ref[ref]}/task-proposal", headers=headers)
        assert proposed.status_code in (200, 201), proposed.text
        if ref == "gmail:a0":
            accepted = client.post(
                f"{base}/proposals/{proposed.json()['id']}/review",
                json={"expected_version": proposed.json()["version"], "decision": "accept"},
                headers=headers,
            )
            assert accepted.status_code == 200, accepted.text
    age(env, 91, "message_id <> 'a2'")
    monkeypatch.setattr(purge_expired, "create_database_engine", lambda: gc._Undisposed(env.engine))
    assert purge_expired.main([]) == 0
    out = capsys.readouterr().out
    assert "Deleted 3 imported Gmail source(s) and 0 Gmail import record(s)." in out
    left = {r["reference"] for r in rows(env, "SELECT reference FROM source_items")}
    assert left == {"gmail:a0", "gmail:a2"}
    assert len(rows(env, "SELECT * FROM task_proposals")) == 1
    audit = rows(env, "SELECT source_id FROM audit_events WHERE operation='source_created'")
    assert {a["source_id"] for a in audit} == {by_ref["gmail:a0"], by_ref["gmail:a2"]}
    assert rows(env, "SELECT * FROM erasure_grants") == []
    # The emails are not imported again while their records remain.
    cool(env)
    assert run(env, client, headers).json() == result(0)
    age(env, 366)
    assert purge_gmail_imports_all(env.engine) == {"sources": 1, "records": 4}
    assert purge_expired.main([]) == 0
    assert "imported Gmail" not in capsys.readouterr().out


def set_role(env, role):
    with env.engine.begin() as c:
        c.execute(
            text("UPDATE memberships SET role=:role WHERE user_id=:user"),
            {"user": env.users["member"], "role": role},
        )


def test_retention_passes_over_people_who_cannot_write_and_still_finishes(env, connected):
    client, headers = connected
    run(env, client, headers)
    age(env, 91)
    set_role(env, "observer")
    assert purge_imported_sources(env.engine, batch=1) == 0
    set_role(env, "member")
    assert purge_imported_sources(env.engine, user_id=env.users["owner"]) == 0
    assert purge_imported_sources(env.engine, batch=1) == 3


def test_a_source_that_changes_during_the_purge_is_passed_over(env, connected, monkeypatch):
    client, headers = connected
    run(env, client, headers)
    age(env, 91)
    real = gmail_import.delete_source_rows
    (busy,) = rows(env, "SELECT id FROM source_items WHERE reference='gmail:a1'")

    def deleting(c, workspace_id, owner_id, source_id, **options):
        if source_id == busy["id"]:
            raise gmail_import.SourceInUse
        real(c, workspace_id, owner_id, source_id, **options)

    monkeypatch.setattr(gmail_import, "delete_source_rows", deleting)
    assert purge_imported_sources(env.engine, batch=1) == 2
    assert [r["id"] for r in rows(env, "SELECT id FROM source_items")] == [busy["id"]]


def test_each_import_also_cleans_up_the_persons_old_ones(env, connected):
    client, headers = connected
    run(env, client, headers)
    age(env, 91)
    cool(env)
    assert run(env, client, headers).json() == result(0)
    assert inbox(env, client, headers) == []
    assert len(rows(env, "SELECT * FROM gmail_imported_messages WHERE source_id IS NULL")) == 3


def test_each_import_deletes_only_the_persons_year_old_tombstones(env, connected):
    client, headers = connected
    run(env, client, headers)
    with env.engine.begin() as c:
        c.execute(
            text("""INSERT INTO gmail_imported_messages (user_id, message_id, imported_at)
            VALUES (:me, 'old1', now() - interval '366 days'),
                   (:me, 'new1', now() - interval '364 days'),
                   (:other, 'old2', now() - interval '366 days')"""),
            {"me": env.users["member"], "other": env.users["owner"]},
        )
    cool(env)
    assert run(env, client, headers).json() == result(0)
    left = rows(env, "SELECT message_id FROM gmail_imported_messages")
    assert {r["message_id"] for r in left} == {"a0", "a1", "a2", "new1", "old2"}


@pytest.fixture
def delete_data(env, monkeypatch, capsys):
    """Run the operator command for the importing person and return what it printed."""
    monkeypatch.setattr(
        delete_gmail_data, "create_database_engine", lambda: gc._Undisposed(env.engine)
    )
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", env.issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", env.issuer + "/jwks")

    def delete(code=0):
        assert delete_gmail_data.main(["--subject", "member"]) == code
        return capsys.readouterr().out

    return delete


def test_operator_deletion_removes_unused_emails_and_their_records(env, connected, delete_data):
    client, headers = connected
    run(env, client, headers)
    # Someone else's emails, records and connection are not touched.
    owner, owner_headers = gc.browser(env, "owner")
    gc.connect(owner, owner_headers)
    assert run(env, owner, owner_headers).json() == result(3)
    with env.engine.begin() as c:  # The record of an email they deleted stops its return.
        c.execute(
            text("INSERT INTO gmail_imported_messages (user_id, message_id) VALUES (:u, 'gone')"),
            {"u": env.users["owner"]},
        )
    of_owner = "SELECT * FROM {} WHERE {}='" + str(env.users["owner"]) + "' ORDER BY 1, 2"
    before = [
        rows(env, of_owner.format(*table))
        for table in (
            ("source_items", "owner_id"),
            ("gmail_imported_messages", "user_id"),
            ("provider_connections", "user_id"),
        )
    ]
    assert [len(found) for found in before] == [3, 4, 1]
    out = delete_data()
    assert "and 3 imported-email record(s)." in out
    assert "Deleted 3 imported email(s) that no task uses and kept 0." in out
    # Everything that is left is the owner's, unchanged.
    assert [
        rows(env, f"SELECT * FROM {table} ORDER BY 1, 2")
        for table in ("source_items", "gmail_imported_messages", "provider_connections")
    ] == before
    assert "Deleted 0 imported email(s) that no task uses and kept 0." in delete_data()


def test_an_email_the_command_keeps_is_still_cleaned_up_later(env, connected, delete_data):
    """FP-089: a kept email keeps its record, which the 90-day cleanup needs."""
    client, headers = connected
    run(env, client, headers)
    by_ref = {r["reference"]: r["id"] for r in rows(env, "SELECT id, reference FROM source_items")}
    base = f"/api/v2/workspaces/{env.workspace}"
    path = f"{base}/sources/{by_ref['gmail:a0']}/task-proposal"
    proposed = client.put(path, headers=headers).json()
    accepted = client.post(
        f"{base}/proposals/{proposed['id']}/review",
        json={"expected_version": proposed["version"], "decision": "accept"},
        headers=headers,
    )
    assert accepted.status_code == 200, accepted.text
    out = delete_data()
    assert "and 2 imported-email record(s)." in out
    assert "Deleted 2 imported email(s) that no task uses and kept 1." in out
    assert [r["message_id"] for r in rows(env, "SELECT * FROM gmail_imported_messages")] == ["a0"]
    age(env, 91)
    assert purge_imported_sources(env.engine) == 0  # The task still uses it.
    with env.engine.begin() as c:
        c.execute(text("DELETE FROM evidence_links"))
    assert purge_imported_sources(env.engine) == 1
    assert rows(env, "SELECT * FROM source_items") == []


def test_operator_deletion_keeps_what_the_person_may_not_delete_now(env, connected, delete_data):
    client, headers = connected
    run(env, client, headers)
    set_role(env, "observer")
    assert "Deleted 0 imported email(s) that no task uses and kept 3." in delete_data()
    assert len(rows(env, "SELECT * FROM source_items")) == 3
    set_role(env, "member")
    age(env, 91)
    assert purge_imported_sources(env.engine) == 3


@pytest.mark.parametrize("problem", ["database", "interrupted"])
def test_the_access_is_revoked_before_the_emails_are_deleted(env, connected, monkeypatch, problem):
    client, headers = connected
    run(env, client, headers)

    def fail(*args, **kwargs):
        assert len(env.fake.revoked) == 1
        if problem == "interrupted":
            raise KeyboardInterrupt
        raise OperationalError("SELECT 1", {}, Exception("down"))

    def delete():
        return delete_for_subject(
            env.engine, env.issuer, "member", keys=gc.SETTINGS.keys, client=env.fake
        )

    with monkeypatch.context() as patch:
        patch.setattr(gmail_import, "purge_imported_sources", fail)
        if problem == "interrupted":
            with pytest.raises(KeyboardInterrupt):
                delete()
        else:
            partial = delete()
            assert partial.revoked and not partial.complete
    again = delete()
    assert again.complete and again.sources == 3


def test_a_partial_deletion_says_so_and_can_be_finished(env, connected, monkeypatch, delete_data):
    client, headers = connected
    run(env, client, headers)

    def fail(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("down"))

    with monkeypatch.context() as patch:
        patch.setattr(gmail_import, "purge_imported_sources", fail)
        out = delete_data(code=1)
    assert "Deleted 1 Gmail connection(s)" in out
    assert "some may remain. Run this command again." in out
    assert "The person can remove FlowPilot in their Google Account." in out
    assert "Deleted 3 imported email(s) that no task uses and kept 0." in delete_data()


def test_erasing_the_sources_by_any_route_leaves_tombstones(env, connected):
    client, headers = connected
    other = client.post("/api/v2/workspaces", json={"name": "Second"}, headers=headers).json()["id"]
    assert run(env, client, headers, other).json() == result(3)
    with env.engine.begin() as c:
        c.execute(
            text("""INSERT INTO erasure_grants (scope, workspace_id, user_id)
            VALUES ('workspace', :workspace, :user)"""),
            {"workspace": other, "user": env.users["member"]},
        )
        c.execute(text("DELETE FROM audit_events WHERE workspace_id=:w"), {"w": other})
        c.execute(text("DELETE FROM source_items WHERE workspace_id=:w"), {"w": other})
        c.execute(text("DELETE FROM erasure_grants"))
    assert {r["source_id"] for r in rows(env, "SELECT * FROM gmail_imported_messages")} == {None}


def test_migration_downgrade_refuses_while_import_records_exist(env, connected, pg):
    _, config = pg
    client, headers = connected
    run(env, client, headers)
    with pytest.raises(DBAPIError, match="Cannot downgrade"), env.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0026_gmail_connections")
    delete_for_subject(env.engine, env.issuer, "member")
    with env.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0026_gmail_connections")
        table = text("SELECT to_regclass('gmail_imported_messages')")
        assert connection.execute(table).scalar() is None
        command.upgrade(config, "head")
        assert connection.execute(table).scalar()
