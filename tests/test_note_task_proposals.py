from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from flowpilot_api.notes import NoteBody, NotesService
from flowpilot_api.proposals import ProposalService
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work_service import ManualSource, Principal
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.postgres


def test_review_saved_note_snapshot_and_accept_private_task(workspace_client):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    author = {"Authorization": "Bearer " + sign("member")}
    teammate = {"Authorization": "Bearer " + sign("owner")}
    # Include whitespace, literal instructions, and more than both display-field limits.
    body = " \r\n" + "Send the draft tomorrow. " * 30 + "End.  "
    created = client.post(base + "/notes", headers=author, json={"body": body})
    assert created.status_code == 201
    note = created.json()
    note_url = f"{base}/notes/{note['id']}"
    suggest = note_url + "/task-proposal"
    version = {"expected_version": 1}
    result = client.put(suggest, headers=author, json=version)
    assert result.status_code == 200
    draft = result.json()
    assert draft["state"] == "pending_review" and draft["work_id"] is None
    assert draft["title"] == body.strip()[:200].rstrip() and draft["due_date"] is None
    assert client.put(suggest, headers=author, json=version).json() == draft
    assert client.get(base + "/work", headers=author).json() == []
    assert client.get(base + "/proposals", headers=author).json() == [draft]
    source_url = f"{base}/sources/{draft['source_id']}"
    snapshot = client.get(source_url, headers=author).json()
    assert snapshot["summary"] == body.strip()[:500].rstrip()
    assert snapshot["excerpt"] == body
    proposal_url = f"{base}/proposals/{draft['id']}"
    assert client.get(source_url, headers=teammate).status_code == 404
    assert client.get(proposal_url, headers=teammate).status_code == 404

    corrected = client.patch(
        proposal_url,
        headers=author,
        json={**version, "title": "Prepare the draft", "due_date": None},
    )
    assert corrected.status_code == 200
    review_url = proposal_url + "/review"
    assert (
        client.post(review_url, headers=author, json={**version, "decision": "accept"}).status_code
        == 409
    )
    assert client.get(base + "/work", headers=author).json() == []
    accepted = client.post(
        review_url,
        headers=author,
        json={"expected_version": corrected.json()["version"], "decision": "accept"},
    )
    assert accepted.status_code == 200
    decision = accepted.json()
    assert decision["state"] == "accepted" and decision["work_id"]
    assert client.put(suggest, headers=author, json=version).json() == decision
    (task,) = client.get(base + "/work", headers=author).json()
    assert (task["id"], task["visibility"], task["data"]["title"]) == (
        decision["work_id"],
        "private",
        "Prepare the draft",
    )
    task_url = f"{base}/work/{task['id']}"
    assert client.get(task_url, headers=teammate).status_code == 404

    # A later revision has its own suggestion and never changes the earlier evidence.
    updated = client.patch(note_url, headers=author, json={**version, "body": "Second draft"})
    assert updated.status_code == 200
    assert client.put(suggest, headers=author, json=version).status_code == 409
    second_version = {"expected_version": updated.json()["version"]}
    second = client.put(suggest, headers=author, json=second_version).json()
    assert second["source_id"] != draft["source_id"] and second["id"] != draft["id"]
    assert second["title"] == "Second draft" and second["state"] == "pending_review"
    dismissed = client.post(
        f"{base}/proposals/{second['id']}/review",
        headers=author,
        json={"expected_version": second["version"], "decision": "dismiss"},
    ).json()
    assert dismissed["state"] == "dismissed" and dismissed["work_id"] is None
    assert client.put(suggest, headers=author, json=second_version).json() == dismissed
    assert client.get(source_url, headers=author).json() == snapshot
    assert client.get(task_url + "/evidence", headers=author).json() == [
        {"summary": snapshot["summary"], "excerpt": body}
    ]
    assert client.get(base + "/work", headers=author).json() == [task]


def test_note_suggestion_requires_author_current_active_note_and_write_access(
    workspace_client, setup
):
    client, workspace, other, users, sign = workspace_client
    work, _, _, _ = setup
    base = f"/api/v2/workspaces/{workspace}"
    author = {"Authorization": "Bearer " + sign("member")}
    readonly = {"Authorization": "Bearer " + sign("member", overrides={"scope": "flowpilot:read"})}
    owner = {"Authorization": "Bearer " + sign("owner")}
    outsider = {"Authorization": "Bearer " + sign("outsider")}
    note = client.post(base + "/notes", headers=author, json={"body": "Private draft"}).json()
    note_path = f"/notes/{note['id']}"
    path = note_path + "/task-proposal"
    version = {"expected_version": note["version"]}
    assert client.put(base + path, json=version).status_code == 401
    assert client.put(base + path, headers=readonly, json=version).status_code == 403
    assert client.put(base + path, headers=outsider, json=version).status_code == 403
    assert client.put(base + path, headers=owner, json=version).status_code == 404
    assert (
        client.put(f"/api/v2/workspaces/{other}" + path, headers=outsider, json=version).status_code
        == 404
    )
    for invalid in (
        {},
        {"expected_version": "1"},
        {"expected_version": True},
        {"expected_version": 0},
        {**version, "body": "Unsaved draft"},
        {**version, "owner_id": str(users["owner"])},
        {**version, "decision": "accept"},
        {**version, "visibility": "workspace"},
    ):
        assert client.put(base + path, headers=author, json=invalid).status_code == 422
    assert client.put(base + path, headers=author, json={"expected_version": 2}).status_code == 409
    assert client.get(base + "/sources", headers=author).json()["items"] == []
    assert client.get(base + "/proposals", headers=author).json() == []
    result = client.put(base + path, headers=author, json=version)
    assert result.status_code == 200
    archived = client.post(
        base + note_path + "/state", headers=author, json={**version, "archived": True}
    ).json()
    assert client.put(base + path, headers=author, json=version).status_code == 409
    assert (
        client.put(
            base + path, headers=author, json={"expected_version": archived["version"]}
        ).status_code
        == 409
    )
    restored = client.post(
        base + note_path + "/state",
        headers=author,
        json={"expected_version": archived["version"], "archived": False},
    ).json()
    current_version = {"expected_version": restored["version"]}
    with work.engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=:ws AND user_id=:user"),
            {"ws": workspace, "user": users["member"]},
        )
    assert client.put(base + path, headers=author, json=current_version).status_code == 403
    assert client.get(base + "/proposals", headers=author).json() == [result.json()]
    with work.engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET active=false WHERE workspace_id=:ws AND user_id=:user"),
            {"ws": workspace, "user": users["member"]},
        )
    assert client.put(base + path, headers=author, json=current_version).status_code == 403


def test_note_snapshot_rolls_back_with_proposal_audit_and_deduplicates_concurrent_retries(setup):
    work, workspace, _, users = setup
    engine = work.engine
    principal = Principal("test", "member")
    note = NotesService(engine).create(principal, workspace, NoteBody(body="Original note"))
    service = ProposalService(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "ALTER TABLE proposal_events ADD CONSTRAINT fail_suggestion CHECK (operation <> 'suggested')"
            )
        )
    with pytest.raises(IntegrityError, match="fail_suggestion"):
        service.suggest_from_note(principal, workspace, note.id, note.version)
    with engine.begin() as connection:
        for table in (
            "source_items",
            "task_proposals",
            "proposal_events",
            "audit_events",
            "work_items",
        ):
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
        connection.execute(text("ALTER TABLE proposal_events DROP CONSTRAINT fail_suggestion"))
    barrier = Barrier(2)

    def suggest():
        barrier.wait(timeout=10)
        return service.suggest_from_note(principal, workspace, note.id, note.version)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(suggest) for _ in range(2)]
        first, second = (future.result(timeout=20) for future in futures)
    assert first == second
    assert service.queue(principal, workspace, 50) == [first]
    assert work.list_work(principal, workspace) == []
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT id, workspace_id, owner_id, note_id, note_version FROM source_items")
        ).one() == (first.source_id, workspace, users["member"], note.id, note.version)
        assert connection.execute(
            text("SELECT operation, actor_id, source_id FROM audit_events")
        ).one() == ("source_created", users["member"], first.source_id)
        assert connection.execute(
            text("SELECT operation, actor_id, proposal_id FROM proposal_events")
        ).one() == ("suggested", users["member"], first.id)


def test_migration_preserves_manual_sources_and_guards_snapshot_provenance(setup, pg):
    work, workspace, _, users = setup
    engine, config = pg
    principal = Principal("test", "member")
    note = NotesService(engine).create(principal, workspace, NoteBody(body="Retain saved note"))
    manual = ManualSource(reference="synthetic:manual", summary="Manual", excerpt="Manual evidence")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0011_task_priorities")
        source_id = uuid4()
        connection.execute(
            text("""INSERT INTO source_items(id, workspace_id, owner_id, reference, summary, excerpt)
                    VALUES (:id, :ws, :owner, :reference, :summary, :excerpt)"""),
            {"id": source_id, "ws": workspace, "owner": users["member"], **manual.model_dump()},
        )
        command.upgrade(config, "head")
    assert work.get_source(principal, workspace, source_id) == manual
    proposal = ProposalService(engine).suggest_from_note(
        principal, workspace, note.id, note.version
    )
    with pytest.raises(IntegrityError) as failure, engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0011_task_priorities")
    assert failure.value.orig.sqlstate == "23514"
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
        )
    assert (
        ProposalService(engine).suggest_from_note(principal, workspace, note.id, note.version)
        == proposal
    )
