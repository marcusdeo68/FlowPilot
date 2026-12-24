"""Permanently delete a canceled private task or event (0092)."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from flowpilot_api.access import AccessDenied, Visibility
from flowpilot_api.domain import CommitmentStatus
from flowpilot_api.repository import InvalidTransition, VersionConflict
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work import Commitment, Task
from flowpilot_api.work_service import Principal, WorkNotFound
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres


def scalar(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def auth(sign, subject, scope=None):
    overrides = {"scope": scope} if scope else None
    return {"Authorization": "Bearer " + sign(subject, overrides=overrides)}


def create(client, base, headers, item, **extra):
    created = client.post(base + "/work", headers=headers, json={"item": item, **extra})
    assert created.status_code == 201, created.text
    return created.json()


def cancel(client, base, headers, item):
    moved = client.post(
        f"{base}/work/{item['id']}/transitions",
        headers=headers,
        json={"target": "canceled", "expected_version": item["version"]},
    )
    assert moved.status_code == 200, moved.text
    return moved.json()


def event_item(title):
    starts = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    return {
        "kind": "event",
        "title": title,
        "time_zone": "UTC",
        "starts_at": starts.isoformat(),
        "ends_at": (starts + timedelta(hours=1)).isoformat(),
    }


def test_delete_canceled_private_work_http_lifecycle(workspace_client, setup):
    client, workspace, other, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member, owner = auth(sign, "member"), auth(sign, "owner")
    task = create(client, base, member, {"kind": "task", "title": "Mistake <b>task</b>"})
    sibling = cancel(
        client, base, member, create(client, base, member, {"kind": "task", "title": "Sibling"})
    )
    url = f"{base}/work/{task['id']}"
    delete = url + "/delete"

    def post(path, headers, version):
        return client.post(path, headers=headers, json={"expected_version": version})

    assert post(delete, {}, 1).status_code == 401
    assert post(delete, auth(sign, "outsider"), 1).status_code == 403
    assert post(delete, auth(sign, "member", "flowpilot:read"), 1).status_code == 403
    assert post(delete, auth(sign, "observer"), 1).status_code == 403
    assert post(delete, owner, 1).status_code == 404  # someone else's private item
    assert (
        post(
            f"/api/v2/workspaces/{other}/work/{task['id']}/delete", auth(sign, "outsider"), 1
        ).status_code
        == 404
    )
    assert post(f"{base}/work/{uuid4()}/delete", member, 1).status_code == 404
    for invalid in (
        {},
        {"expected_version": "1"},
        {"expected_version": True},
        {"expected_version": 0},
        {"expected_version": 1, "target": "x"},
    ):
        assert client.post(delete, headers=member, json=invalid).status_code == 422
    # Open, active and completed tasks must be canceled first.
    assert post(delete, member, 1).status_code == 409
    started = client.post(
        url + "/transitions", headers=member, json={"target": "active", "expected_version": 1}
    ).json()
    assert post(delete, member, started["version"]).status_code == 409
    done = client.post(
        url + "/transitions",
        headers=member,
        json={"target": "completed", "expected_version": started["version"]},
    ).json()
    assert post(delete, member, done["version"]).status_code == 409
    reopened = client.post(
        url + "/transitions",
        headers=member,
        json={"target": "open", "expected_version": done["version"]},
    ).json()
    canceled = cancel(client, base, member, reopened)
    assert post(delete, member, canceled["version"] - 1).status_code == 409
    deleted = post(delete, member, canceled["version"])
    assert deleted.status_code == 204 and deleted.content == b""
    assert post(delete, member, canceled["version"]).status_code == 404
    for path in ("", "/history", "/evidence", "/share-preview"):
        assert client.get(url + path, headers=member).status_code == 404, path
    assert post(url + "/share", member, canceled["version"]).status_code == 404
    listed = client.get(base + "/work", headers=member).json()
    assert [item["id"] for item in listed] == [sibling["id"]]
    export = json.loads(client.get(base + "/export", headers=member).content)
    assert "Mistake" not in json.dumps(export)
    assert scalar(engine, "SELECT count(*) FROM audit_events WHERE work_id=:id", id=task["id"]) == 0
    assert (
        scalar(engine, "SELECT count(*) FROM audit_events WHERE work_id=:id", id=sibling["id"]) == 2
    )
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0

    # Events too; scheduled events and shared items are refused.
    event = create(client, base, member, event_item("Wrong day"))
    assert post(f"{base}/work/{event['id']}/delete", member, 1).status_code == 409
    event = cancel(client, base, member, event)
    assert post(f"{base}/work/{event['id']}/delete", member, event["version"]).status_code == 204
    shared = create(
        client, base, member, {"kind": "task", "title": "Team task"}, visibility="workspace"
    )
    shared = cancel(client, base, member, shared)
    assert post(f"{base}/work/{shared['id']}/delete", member, shared["version"]).status_code == 409
    assert post(f"{base}/work/{shared['id']}/delete", owner, shared["version"]).status_code == 403
    assert client.get(f"{base}/work/{shared['id']}", headers=owner).status_code == 200


def test_delete_keeps_sources_and_accepted_suggestion(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    source = client.post(
        base + "/sources",
        headers=member,
        json={"reference": "synthetic:mistake", "summary": "Plan", "excerpt": "Plan text"},
    ).json()["id"]
    proposal_url = f"{base}/sources/{source}/task-proposal"
    draft = client.put(proposal_url, headers=member).json()
    accepted = client.post(
        f"{base}/proposals/{draft['id']}/review",
        headers=member,
        json={"decision": "accept", "expected_version": draft["version"]},
    ).json()
    work_url = f"{base}/work/{accepted['work_id']}"
    task = client.get(work_url, headers=member).json()
    extra = client.post(
        base + "/sources",
        headers=member,
        json={"reference": "synthetic:extra", "summary": "Extra", "excerpt": "Extra text"},
    ).json()["id"]
    linked = client.post(
        work_url + "/evidence",
        headers=member,
        json={
            "source_id": extra,
            "visibility": "summary_shared",
            "expected_version": task["version"],
        },
    )
    assert linked.status_code == 200
    stepped = client.post(
        work_url + "/checklist",
        headers=member,
        json={"text": "First step", "expected_version": linked.json()["version"]},
    )
    assert stepped.status_code in (200, 201), stepped.text
    task = client.get(work_url, headers=member).json()
    events_before = scalar(
        engine, "SELECT count(*) FROM proposal_events WHERE proposal_id=:id", id=draft["id"]
    )
    canceled = cancel(client, base, member, task)
    deleted = client.post(
        work_url + "/delete", headers=member, json={"expected_version": canceled["version"]}
    )
    assert deleted.status_code == 204

    kept = client.get(f"{base}/proposals/{draft['id']}", headers=member).json()
    assert kept["state"] == "accepted" and kept["work_id"] is None
    assert kept["version"] == accepted["version"]
    assert (
        scalar(engine, "SELECT count(*) FROM proposal_events WHERE proposal_id=:id", id=draft["id"])
        == events_before
    )
    # Suggesting again from the same source returns the existing decision.
    assert client.put(proposal_url, headers=member).json() == kept
    for source_id in (source, extra):
        assert client.get(f"{base}/sources/{source_id}", headers=member).status_code == 200
    assert (
        scalar(engine, "SELECT count(*) FROM evidence_links WHERE work_id=:id", id=task["id"]) == 0
    )
    assert (
        scalar(engine, "SELECT count(*) FROM task_checklist_steps WHERE work_id=:id", id=task["id"])
        == 0
    )
    export = json.loads(client.get(base + "/export", headers=member).content)
    assert task["id"] not in json.dumps(export)


def test_work_item_foreign_keys_are_all_handled(pg):
    engine, _ = pg
    with engine.connect() as connection:
        # Another test schema can have the same constraint name (FP-099).
        connection.execute(
            text("""CREATE TEMP TABLE unrelated (
                n integer CONSTRAINT task_proposals_work_accepted CHECK (n > 0)
            ) ON COMMIT DROP""")
        )
        tables = set(
            connection.execute(
                text("""SELECT c.conrelid::regclass::text FROM pg_constraint c
                WHERE c.contype='f' AND c.confrelid='work_items'::regclass""")
            ).scalars()
        )
        check = connection.execute(
            text("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conrelid='task_proposals'::regclass
              AND conname='task_proposals_work_accepted'""")
        ).scalar_one()
    # A new reference to work_items must be handled by delete_work.
    # The calendar ledger handles itself: ON DELETE SET NULL leaves a tombstone (0117).
    assert tables == {
        "audit_events",
        "calendar_imported_events",
        "evidence_links",
        "task_checklist_steps",
        "task_proposals",
    }
    assert "work_id IS NULL" in check and "accepted" in check


def test_recurrence_neighbours_survive_deletion(setup):
    service, workspace, _, _ = setup
    member = Principal("test", "member")
    from flowpilot_api.work import TaskRepeat

    first = service.create_work(
        member,
        workspace,
        Task(title="Water plants", due_date=datetime(2030, 1, 6).date()),
        repeat=TaskRepeat(unit="weekly"),
    )
    active = service.transition(member, workspace, first.id, target="active", expected_version=1)
    service.transition(
        member, workspace, first.id, target="completed", expected_version=active.version
    )
    with service.engine.connect() as connection:
        successor_id = connection.execute(
            text("SELECT id FROM work_items WHERE recurrence_previous_id=:id"), {"id": first.id}
        ).scalar_one()
    # Delete the successor; reopening and completing the first creates a new one.
    successor = service.transition(
        member, workspace, successor_id, target="canceled", expected_version=1
    )
    service.delete_work(member, workspace, successor_id, expected_version=successor.version)
    reopened = service.transition(member, workspace, first.id, target="open", expected_version=3)
    assert reopened.repeat is not None
    started = service.transition(member, workspace, first.id, target="active", expected_version=4)
    service.transition(
        member, workspace, first.id, target="completed", expected_version=started.version
    )
    with service.engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM work_items WHERE recurrence_previous_id=:id"),
                {"id": first.id},
            ).scalar_one()
            == 1
        )


def _canceled_commitment(service, workspace):
    """A canceled private commitment; set directly so only its kind differs."""
    item = service.create_work(Principal("test", "member"), workspace, Commitment(title="Promise"))
    with service.engine.begin() as connection:
        connection.execute(
            text("UPDATE work_items SET status=:status WHERE id=:id"),
            {"status": CommitmentStatus.CANCELED.value, "id": item.id},
        )
    return item


def _canceled(service, workspace, subject="member", *, shared=False):
    item = service.create_work(
        Principal("test", subject),
        workspace,
        Task(title="Synthetic"),
        visibility=Visibility.WORKSPACE if shared else Visibility.PRIVATE,
    )
    return service.transition(
        Principal("test", subject), workspace, item.id, target="canceled", expected_version=1
    )


def test_service_refuses_commitments_and_other_creators(setup):
    service, workspace, _, _ = setup
    member, owner = Principal("test", "member"), Principal("test", "owner")
    commitment = _canceled_commitment(service, workspace)
    with pytest.raises(InvalidTransition):
        service.delete_work(member, workspace, commitment.id, expected_version=1)
    shared = _canceled(service, workspace, shared=True)
    with pytest.raises(AccessDenied):
        service.delete_work(owner, workspace, shared.id, expected_version=shared.version)
    with pytest.raises(InvalidTransition):
        service.delete_work(member, workspace, shared.id, expected_version=shared.version)
    private = _canceled(service, workspace)
    with pytest.raises(WorkNotFound):
        service.delete_work(owner, workspace, private.id, expected_version=private.version)
    with pytest.raises(VersionConflict):
        service.delete_work(member, workspace, private.id, expected_version=1)
    assert scalar(service.engine, "SELECT count(*) FROM erasure_grants") == 0


def test_work_grant_requires_canceled_private_item_by_active_creator(setup):
    service, workspace, other, users = setup
    engine = service.engine
    member, observer = users["member"], users["observer"]
    canceled = _canceled(service, workspace)
    shared = _canceled(service, workspace, shared=True)
    open_task = service.create_work(Principal("test", "member"), workspace, Task(title="Open"))
    commitment = _canceled_commitment(service, workspace)
    grant = """INSERT INTO erasure_grants (scope, workspace_id, user_id, work_id)
        VALUES ('work', :w, :u, :id)"""
    for params in (
        {"w": workspace, "u": member, "id": open_task.id},
        {"w": workspace, "u": member, "id": shared.id},
        {"w": workspace, "u": member, "id": commitment.id},
        {"w": workspace, "u": observer, "id": canceled.id},
        {"w": other, "u": member, "id": canceled.id},
        {"w": workspace, "u": member, "id": uuid4()},
    ):
        with pytest.raises(DBAPIError, match="active creator"), engine.begin() as connection:
            connection.execute(text(grant), params)
    # A creator who became an observer can no longer delete.
    with pytest.raises(DBAPIError, match="active creator"), engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=:w AND user_id=:u"),
            {"w": workspace, "u": member},
        )
        connection.execute(text(grant), {"w": workspace, "u": member, "id": canceled.id})
    with engine.begin() as connection:
        connection.execute(
            text("""UPDATE memberships SET active=false, left_at=now()
                WHERE workspace_id=:w AND user_id=:u"""),
            {"w": workspace, "u": member},
        )
    with pytest.raises(DBAPIError, match="active creator"), engine.begin() as connection:
        connection.execute(text(grant), {"w": workspace, "u": member, "id": canceled.id})
    without_target = (
        "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('work', :w, :u)"
    )
    with pytest.raises(DBAPIError, match="active creator"), engine.begin() as connection:
        connection.execute(text(without_target), {"w": workspace, "u": member})
    # A departed member's grant passes its trigger check, so the target check decides.
    with pytest.raises(DBAPIError, match="erasure_grants_work_target"), engine.begin() as c:
        c.execute(
            text("""INSERT INTO erasure_grants (scope, workspace_id, user_id, work_id)
                VALUES ('member', :w, :u, :w)"""),
            {"w": workspace, "u": member},
        )
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_work_grant_allows_only_that_items_history(setup):
    service, workspace, _, users = setup
    engine = service.engine
    member = users["member"]
    target = _canceled(service, workspace)
    sibling = _canceled(service, workspace)
    from flowpilot_api.notes import NoteBody, NotesService

    NotesService(engine).create(Principal("test", "member"), workspace, NoteBody(body="Note"))
    grant = """INSERT INTO erasure_grants (scope, workspace_id, user_id, work_id)
        VALUES ('work', :w, :u, :id)"""
    params = {"w": workspace, "u": member, "id": target.id, "sibling": sibling.id}
    for sql in (
        "DELETE FROM audit_events WHERE work_id=:sibling",
        "UPDATE audit_events SET operation='x' WHERE work_id=:id",
        "DELETE FROM note_events",
        "TRUNCATE audit_events CASCADE",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            connection.execute(text(grant), params)
            connection.execute(text(sql), params)
    # The branch re-checks the item, so a grant made before it was reopened or
    # shared cannot delete its history afterwards.
    for change in ("status='open'", "visibility='workspace'"):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            connection.execute(text(grant), params)
            connection.execute(text(f"UPDATE work_items SET {change} WHERE id=:id"), params)
            connection.execute(text("DELETE FROM audit_events WHERE work_id=:id"), params)
    with pytest.raises(DBAPIError, match="released before commit"), engine.begin() as connection:
        connection.execute(text(grant), params)
    assert scalar(engine, "SELECT count(*) FROM audit_events") == 4
    service.delete_work(
        Principal("test", "member"), workspace, target.id, expected_version=target.version
    )
    assert scalar(engine, "SELECT count(*) FROM audit_events") == 2
    assert scalar(engine, "SELECT count(*) FROM note_events") == 1


def test_delete_races_with_other_writes(setup):
    service, workspace, _, _ = setup
    member = Principal("test", "member")

    def outcome(call):
        try:
            call()
            return "ok"
        except (VersionConflict, InvalidTransition, WorkNotFound):
            return "lost"

    for rival in (
        lambda item: service.transition(
            member, workspace, item.id, target="open", expected_version=item.version
        ),
        lambda item: service.share_work(member, workspace, item.id, expected_version=item.version),
        lambda item: service.delete_work(member, workspace, item.id, expected_version=item.version),
    ):
        item = _canceled(service, workspace)
        calls = (
            lambda item=item: service.delete_work(
                member, workspace, item.id, expected_version=item.version
            ),
            lambda item=item, rival=rival: rival(item),
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(outcome, calls)) == ["lost", "ok"]
    assert scalar(service.engine, "SELECT count(*) FROM erasure_grants") == 0


def test_work_deletion_migration_roundtrip(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0023_note_deletion")
        assert (
            connection.execute(
                text("""SELECT count(*) FROM information_schema.columns
                WHERE table_schema=current_schema() AND table_name='erasure_grants'
                AND column_name='work_id'""")
            ).scalar_one()
            == 0
        )
        for function in ("check_erasure_grant", "guard_history_delete"):
            source = connection.execute(
                text(
                    """SELECT prosrc FROM pg_proc WHERE proname=:name
                    AND pronamespace = CAST(current_schema() AS regnamespace)"""
                ),
                {"name": function},
            ).scalar_one()
            assert "'work'" not in source and "'note'" in source
        assert (
            connection.execute(
                text("SELECT count(*) FROM pg_constraint WHERE conname='task_proposals_check'")
            ).scalar_one()
            == 1
        )
        with pytest.raises(DBAPIError, match="erasure_grants_scope_check"):
            with connection.begin_nested():
                connection.execute(
                    text("""INSERT INTO erasure_grants (scope, workspace_id, user_id)
                    VALUES ('work', gen_random_uuid(), gen_random_uuid())""")
                )
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            SCHEMA_REVISION
        )
    assert SCHEMA_REVISION == "0035_ai_usage_candidates"


def test_downgrade_refuses_accepted_suggestion_without_task(workspace_client, setup, pg):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    source = client.post(
        base + "/sources",
        headers=member,
        json={"reference": "synthetic:downgrade", "summary": "S", "excerpt": "E"},
    ).json()["id"]
    draft = client.put(f"{base}/sources/{source}/task-proposal", headers=member).json()
    accepted = client.post(
        f"{base}/proposals/{draft['id']}/review",
        headers=member,
        json={"decision": "accept", "expected_version": draft["version"]},
    ).json()
    task = client.get(f"{base}/work/{accepted['work_id']}", headers=member).json()
    canceled = cancel(client, base, member, task)
    assert (
        client.post(
            f"{base}/work/{task['id']}/delete",
            headers=member,
            json={"expected_version": canceled["version"]},
        ).status_code
        == 204
    )
    engine, config = pg
    with pytest.raises(DBAPIError, match="deleted tasks"), engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0023_note_deletion")
