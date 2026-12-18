"""Permanently delete an archived note (0091)."""

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from alembic import command
from flowpilot_api.notes import NoteBody, NoteDelete, NotesService, NoteState
from flowpilot_api.repository import InvalidTransition, VersionConflict
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work import Task
from flowpilot_api.work_service import Principal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres


def scalar(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def test_delete_archived_note_http_lifecycle_and_boundaries(workspace_client, setup):
    client, workspace, other, _, sign = workspace_client
    engine = setup[0].engine
    path = f"/api/v2/workspaces/{workspace}/notes"

    def auth(subject, scope=None):
        overrides = {"scope": scope} if scope else None
        return {"Authorization": "Bearer " + sign(subject, overrides=overrides)}

    member, owner = auth("member"), auth("owner")
    note = client.post(path, headers=member, json={"body": "Delete me <b>later</b>"}).json()
    keep = client.post(path, headers=member, json={"body": "Keep me"}).json()
    observer_note = client.post(path, headers=auth("observer"), json={"body": "Mine"})
    assert observer_note.status_code == 403  # observers cannot write notes
    url = f"{path}/{note['id']}"
    delete = url + "/delete"
    version = {"expected_version": 1}

    assert client.post(delete, json=version).status_code == 401
    assert client.post(delete, headers=auth("outsider"), json=version).status_code == 403
    assert (
        client.post(delete, headers=auth("member", "flowpilot:read"), json=version).status_code
        == 403
    )
    assert client.post(delete, headers=auth("observer"), json=version).status_code == 403
    # Another member, even the workspace owner, cannot find the author's note.
    assert client.post(delete, headers=owner, json=version).status_code == 404
    wrong_workspace = f"/api/v2/workspaces/{other}/notes/{note['id']}/delete"
    assert client.post(wrong_workspace, headers=auth("outsider"), json=version).status_code == 404
    assert client.post(f"{path}/{uuid4()}/delete", headers=member, json=version).status_code == 404
    for invalid in (
        {},
        {"expected_version": "1"},
        {"expected_version": True},
        {"expected_version": 0},
        {"expected_version": 1, "archived": True},
    ):
        result = client.post(delete, headers=member, json=invalid)
        assert result.status_code == 422
        assert result.json() == {"detail": "Invalid note request"}

    # An active note must be archived first.
    assert client.post(delete, headers=member, json=version).status_code == 409
    archived = client.post(url + "/state", headers=member, json={**version, "archived": True})
    assert archived.status_code == 200 and archived.json()["version"] == 2
    assert client.post(delete, headers=member, json=version).status_code == 409
    deleted = client.post(delete, headers=member, json={"expected_version": 2})
    assert deleted.status_code == 204 and deleted.content == b""

    assert client.get(path + "?archived=true", headers=member).json()["items"] == []
    assert [item["id"] for item in client.get(path, headers=member).json()["items"]] == [keep["id"]]
    export = json.loads(
        client.get(f"/api/v2/workspaces/{workspace}/export", headers=member).content
    )
    assert "Delete me" not in json.dumps(export)
    assert client.post(delete, headers=member, json={"expected_version": 2}).status_code == 404
    assert client.patch(url, headers=member, json={"body": "x", **version}).status_code == 404
    assert (
        client.post(url + "/state", headers=member, json={**version, "archived": False}).status_code
        == 404
    )
    assert client.put(url + "/task-proposal", headers=member, json=version).status_code == 404
    assert scalar(engine, "SELECT count(*) FROM notes WHERE id=:id", id=note["id"]) == 0
    assert scalar(engine, "SELECT count(*) FROM note_events WHERE note_id=:id", id=note["id"]) == 0
    assert scalar(engine, "SELECT count(*) FROM note_events WHERE note_id=:id", id=keep["id"]) == 1
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_delete_keeps_inbox_copies_detached(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    author = {"Authorization": "Bearer " + sign("member")}
    note = client.post(base + "/notes", headers=author, json={"body": "Book the venue"}).json()
    note_url = f"{base}/notes/{note['id']}"
    # A manual source may legally use the reference a note copy would have had.
    manual = client.post(
        base + "/sources",
        headers=author,
        json={"reference": f"note:{note['id']}:v1", "summary": "Manual", "excerpt": "Manual"},
    )
    assert manual.status_code == 201
    first = client.put(note_url + "/task-proposal", headers=author, json={"expected_version": 1})
    draft = first.json()
    accepted = client.post(
        f"{base}/proposals/{draft['id']}/review",
        headers=author,
        json={"expected_version": draft["version"], "decision": "accept"},
    ).json()
    edited = client.patch(
        note_url, headers=author, json={"expected_version": 1, "body": "Book the bigger venue"}
    ).json()
    second = client.put(
        note_url + "/task-proposal", headers=author, json={"expected_version": edited["version"]}
    ).json()
    sources = [draft["source_id"], second["source_id"]]
    before = [client.get(f"{base}/sources/{s}", headers=author).json() for s in sources]
    task_url = f"{base}/work/{accepted['work_id']}/evidence"
    evidence = client.get(task_url, headers=author).json()
    archived = client.post(
        note_url + "/state",
        headers=author,
        json={"expected_version": edited["version"], "archived": True},
    ).json()
    deleted = client.post(
        note_url + "/delete", headers=author, json={"expected_version": archived["version"]}
    )
    assert deleted.status_code == 204

    after = [client.get(f"{base}/sources/{s}", headers=author).json() for s in sources]
    # Only the reference, which named the note, changes.
    assert [{**s, "reference": None} for s in after] == [{**s, "reference": None} for s in before]
    assert all(s["reference"].startswith("deleted-note:") for s in after)
    assert client.get(task_url, headers=author).json() == evidence
    proposal = client.get(f"{base}/proposals/{second['id']}", headers=author).json()
    assert proposal["state"] == "pending_review"
    with engine.connect() as connection:
        rows = connection.execute(
            text("""SELECT note_id, note_version, reference FROM source_items
                WHERE id = ANY(:ids) ORDER BY reference"""),
            {"ids": sources},
        ).all()
    assert [(row.note_id, row.note_version) for row in rows] == [(None, None), (None, None)]
    references = [row.reference for row in rows]
    assert all(reference.startswith("deleted-note:") for reference in references)
    assert len(set(references)) == 2
    assert note["id"] not in "".join(references)
    assert (
        scalar(engine, "SELECT count(*) FROM source_items WHERE owner_id=:u", u=users["member"])
        == 3
    )


def _archived_note(engine, workspace, user):
    service = NotesService(engine)
    return service, service.update(
        Principal("test", user),
        workspace,
        service.create(Principal("test", user), workspace, NoteBody(body="Synthetic")).id,
        NoteState(expected_version=1, archived=True),
    )


def test_service_delete_order_of_checks(setup):
    _, workspace, _, _ = setup
    engine = setup[0].engine
    member = Principal("test", "member")
    service = NotesService(engine)
    active = service.create(member, workspace, NoteBody(body="Active"))
    with pytest.raises(VersionConflict):
        service.delete(member, workspace, active.id, NoteDelete(expected_version=2))
    with pytest.raises(InvalidTransition):
        service.delete(member, workspace, active.id, NoteDelete(expected_version=1))
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_note_grant_requires_archived_note_by_active_author(setup):
    _, workspace, other, users = setup
    engine = setup[0].engine
    member, observer = users["member"], users["observer"]
    _, archived = _archived_note(engine, workspace, "member")
    active = NotesService(engine).create(
        Principal("test", "member"), workspace, NoteBody(body="Active")
    )
    grant = """INSERT INTO erasure_grants (scope, workspace_id, user_id, note_id)
        VALUES ('note', :w, :u, :n)"""
    for params in (
        {"w": workspace, "u": member, "n": active.id},  # not archived
        {"w": workspace, "u": observer, "n": archived.id},  # not the author
        {"w": other, "u": member, "n": archived.id},  # another workspace
        {"w": workspace, "u": member, "n": uuid4()},  # no such note
    ):
        with pytest.raises(DBAPIError, match="active author"), engine.begin() as connection:
            connection.execute(text(grant), params)
    with engine.begin() as connection:
        connection.execute(
            text("""UPDATE memberships SET active=false, left_at=now()
                WHERE workspace_id=:w AND user_id=:u"""),
            {"w": workspace, "u": member},
        )
    with pytest.raises(DBAPIError, match="active author"), engine.begin() as connection:
        connection.execute(text(grant), {"w": workspace, "u": member, "n": archived.id})
    # A note grant must name a note; a member grant (allowed now that the member
    # has left) must not.
    without_note = (
        "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('note', :w, :u)"
    )
    with pytest.raises(DBAPIError, match="active author"), engine.begin() as connection:
        connection.execute(text(without_note), {"w": workspace, "u": member})
    with pytest.raises(DBAPIError, match="erasure_grants_note_target"), engine.begin() as c:
        c.execute(
            text("""INSERT INTO erasure_grants (scope, workspace_id, user_id, note_id)
                VALUES ('member', :w, :u, :w)"""),
            {"w": workspace, "u": member},
        )
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_note_grant_allows_only_that_notes_history(setup):
    service, workspace, _, users = setup
    engine = service.engine
    member = users["member"]
    _, target = _archived_note(engine, workspace, "member")
    _, sibling = _archived_note(engine, workspace, "member")
    # A private task gives audit_events a row the grant must not reach.
    service.create_work(Principal("test", "member"), workspace, Task(title="Synthetic task"))
    NotesService(engine).create(Principal("test", "owner"), workspace, NoteBody(body="Owner"))
    grant = """INSERT INTO erasure_grants (scope, workspace_id, user_id, note_id)
        VALUES ('note', :w, :u, :n)"""
    params = {"w": workspace, "u": member, "n": target.id, "sibling": sibling.id}
    for sql in (
        "DELETE FROM note_events WHERE note_id=:sibling",
        "DELETE FROM note_events WHERE actor_id<>:u",
        "UPDATE note_events SET operation='edited' WHERE note_id=:n",
        "DELETE FROM audit_events",
        "TRUNCATE note_events CASCADE",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            connection.execute(text(grant), params)
            connection.execute(text(sql), params)
    with pytest.raises(DBAPIError, match="released before commit"), engine.begin() as connection:
        connection.execute(text(grant), params)
    assert scalar(engine, "SELECT count(*) FROM note_events") == 5
    # The real path deletes only the target note.
    NotesService(engine).delete(
        Principal("test", "member"), workspace, target.id, NoteDelete(expected_version=2)
    )
    assert scalar(engine, "SELECT count(*) FROM note_events") == 3
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_delete_races_with_restore_and_itself(setup):
    _, workspace, _, _ = setup
    engine = setup[0].engine
    member = Principal("test", "member")
    service, note = _archived_note(engine, workspace, "member")

    def outcome(call):
        try:
            call()
            return "ok"
        except (VersionConflict, InvalidTransition):
            return "conflict"
        except Exception as exc:  # noqa: BLE001 - classify the losing call
            return type(exc).__name__

    calls = (
        lambda: service.delete(member, workspace, note.id, NoteDelete(expected_version=2)),
        lambda: service.update(
            member, workspace, note.id, NoteState(expected_version=2, archived=False)
        ),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(outcome, calls))
    assert results in (["NoteNotFound", "ok"], ["conflict", "ok"])

    _, again = _archived_note(engine, workspace, "member")
    deletes = [
        lambda: service.delete(member, workspace, again.id, NoteDelete(expected_version=2))
    ] * 2
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(outcome, deletes)) == ["NoteNotFound", "ok"]
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_note_deletion_migration_roundtrip(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0022_evidence_event_audience")
        assert (
            connection.execute(
                text("""SELECT count(*) FROM information_schema.columns
                WHERE table_schema=current_schema() AND table_name='erasure_grants'
                AND column_name='note_id'""")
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
            assert "'note'" not in source and "'workspace'" in source
        with pytest.raises(DBAPIError, match="erasure_grants_scope_check"):
            with connection.begin_nested():
                connection.execute(
                    text("""INSERT INTO erasure_grants (scope, workspace_id, user_id)
                    VALUES ('note', gen_random_uuid(), gen_random_uuid())""")
                )
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            SCHEMA_REVISION
        )
    assert SCHEMA_REVISION == "0033_reply_checked_absent"
