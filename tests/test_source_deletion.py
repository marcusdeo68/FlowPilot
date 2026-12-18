"""Permanently delete an unused Private inbox source (0095) and the FP-070 note guard."""

import importlib.util
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
import test_ai_suggestions
from alembic import command
from flowpilot_api.access import EvidenceVisibility
from flowpilot_api.proposals import (
    Correction,
    ProposalNotFound,
    ProposalService,
    Review,
    ReviewConflict,
)
from flowpilot_api.repository import InvalidTransition, VersionConflict
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work import Task
from flowpilot_api.work_service import (
    ManualSource,
    Principal,
    SourceInUse,
    SourceNotFound,
    WorkNotFound,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres

ai_client = test_ai_suggestions.ai_client

MARKER = "MARKER-0095 private paste"
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"


def scalar(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def auth(sign, subject, scope=None):
    overrides = {"scope": scope} if scope else None
    return {"Authorization": "Bearer " + sign(subject, overrides=overrides)}


def add_source(client, base, headers, label="mistake"):
    created = client.post(
        base + "/sources",
        headers=headers,
        json={"reference": f"synthetic:{label}", "summary": label, "excerpt": f"{MARKER} {label}"},
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def suggest(client, base, headers, source):
    response = client.put(f"{base}/sources/{source}/task-proposal", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def review(client, base, headers, proposal, decision):
    response = client.post(
        f"{base}/proposals/{proposal['id']}/review",
        headers=headers,
        json={"decision": decision, "expected_version": proposal["version"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def delete(client, base, headers, source):
    return client.post(f"{base}/sources/{source}/delete", headers=headers)


def counts(engine, source, proposal=None):
    return {
        "sources": scalar(engine, "SELECT count(*) FROM source_items WHERE id=:id", id=source),
        "audit": scalar(engine, "SELECT count(*) FROM audit_events WHERE source_id=:id", id=source),
        "proposals": scalar(
            engine, "SELECT count(*) FROM task_proposals WHERE source_id=:id", id=source
        ),
        "events": 0
        if proposal is None
        else scalar(
            engine, "SELECT count(*) FROM proposal_events WHERE proposal_id=:id", id=proposal
        ),
    }


GONE = {"sources": 0, "audit": 0, "proposals": 0, "events": 0}


def test_delete_source_http_lifecycle(workspace_client, setup):
    client, workspace, other, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member, owner = auth(sign, "member"), auth(sign, "owner")
    source = add_source(client, base, member)
    sibling = add_source(client, base, member, "sibling")
    sibling_proposal = suggest(client, base, member, sibling)
    path = f"{base}/sources/{source}/delete"

    assert client.post(path).status_code == 401
    assert client.post(path, headers=auth(sign, "outsider")).status_code == 403
    assert client.post(path, headers=auth(sign, "member", "flowpilot:read")).status_code == 403
    assert client.post(path, headers=auth(sign, "observer")).status_code == 403
    assert client.post(path, headers=owner).status_code == 404  # another member's source
    other_path = f"/api/v2/workspaces/{other}/sources/{source}/delete"
    assert client.post(other_path, headers=auth(sign, "outsider")).status_code == 404
    assert delete(client, base, member, uuid4()).status_code == 404
    assert counts(engine, source)["sources"] == 1

    deleted = delete(client, base, member, source)
    assert deleted.status_code == 204 and deleted.content == b""
    assert counts(engine, source) == GONE
    assert delete(client, base, member, source).status_code == 404
    assert client.get(f"{base}/sources/{source}", headers=member).status_code == 404
    assert client.put(f"{base}/sources/{source}/task-proposal", headers=member).status_code == 404
    listed = client.get(base + "/sources", headers=member).json()
    assert source not in json.dumps(listed) and sibling in json.dumps(listed)
    export = client.get(base + "/export", headers=member)
    assert export.status_code == 200
    assert source not in export.text and f"{MARKER} mistake" not in export.text
    assert counts(engine, sibling, sibling_proposal["id"]) == {
        "sources": 1,
        "audit": 1,
        "proposals": 1,
        "events": 1,
    }
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


@pytest.mark.parametrize("state", ["pending", "corrected", "dismissed", "accepted-task-deleted"])
def test_delete_source_with_its_suggestion(workspace_client, setup, state):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    source = add_source(client, base, member)
    proposal = suggest(client, base, member, source)
    if state == "corrected":
        proposal = client.patch(
            f"{base}/proposals/{proposal['id']}",
            headers=member,
            json={"expected_version": 1, "title": "Corrected", "due_date": None},
        ).json()
    elif state == "dismissed":
        review(client, base, member, proposal, "dismiss")
    elif state == "accepted-task-deleted":
        accepted = review(client, base, member, proposal, "accept")
        work = f"{base}/work/{accepted['work_id']}"
        # Accepted with a live task: the source is evidence.
        refused = delete(client, base, member, source)
        assert refused.status_code == 409
        assert refused.json() == {
            "detail": "Source is task evidence or its suggestion changed; reload it"
        }
        task = client.get(work, headers=member).json()
        canceled = client.post(
            work + "/transitions",
            headers=member,
            json={"target": "canceled", "expected_version": task["version"]},
        ).json()
        assert (
            client.post(
                work + "/delete", headers=member, json={"expected_version": canceled["version"]}
            ).status_code
            == 204
        )
    assert counts(engine, source, proposal["id"])["events"] >= 1
    assert delete(client, base, member, source).status_code == 204
    assert counts(engine, source, proposal["id"]) == GONE
    assert client.get(f"{base}/proposals/{proposal['id']}", headers=member).status_code == 404
    queue = client.get(base + "/proposals", headers=member).json()
    assert proposal["id"] not in json.dumps(queue)
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_source_linked_through_the_api_cannot_be_deleted(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    source = add_source(client, base, member)
    suggest(client, base, member, source)
    task = client.post(
        base + "/work", headers=member, json={"item": {"kind": "task", "title": "Linked"}}
    ).json()
    linked = client.post(
        f"{base}/work/{task['id']}/evidence",
        headers=member,
        json={"source_id": source, "visibility": "private", "expected_version": 1},
    )
    assert linked.status_code == 200
    assert delete(client, base, member, source).status_code == 409
    assert counts(setup[0].engine, source)["sources"] == 1


def test_note_copies_can_be_deleted_and_the_note_stays(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    note = client.post(base + "/notes", headers=member, json={"body": "Plan the trip"}).json()
    review_url = f"{base}/notes/{note['id']}/task-proposal"
    first = client.put(review_url, headers=member, json={"expected_version": 1}).json()
    events = scalar(engine, "SELECT count(*) FROM note_events WHERE note_id=:id", id=note["id"])
    assert delete(client, base, member, first["source_id"]).status_code == 204
    assert scalar(engine, "SELECT count(*) FROM notes WHERE id=:id", id=note["id"]) == 1
    assert (
        scalar(engine, "SELECT count(*) FROM note_events WHERE note_id=:id", id=note["id"])
        == events
    )
    # Reviewing the same version again makes a new copy.
    again = client.put(review_url, headers=member, json={"expected_version": 1}).json()
    assert again["source_id"] != first["source_id"]
    # A copy detached by deleting its note (0091) can be deleted too.
    archived = client.post(
        f"{base}/notes/{note['id']}/state",
        headers=member,
        json={"expected_version": 1, "archived": True},
    ).json()
    assert (
        client.post(
            f"{base}/notes/{note['id']}/delete",
            headers=member,
            json={"expected_version": archived["version"]},
        ).status_code
        == 204
    )
    reference = scalar(
        engine, "SELECT reference FROM source_items WHERE id=:id", id=again["source_id"]
    )
    assert reference.startswith("deleted-note:")
    assert delete(client, base, member, again["source_id"]).status_code == 204
    assert scalar(engine, "SELECT count(*) FROM source_items") == 0


def test_ai_sibling_sources_are_independent(ai_client):
    from test_ai_suggestions import consent
    from test_ai_suggestions import suggest as ai_suggest

    client, workspace, _, _, sign, _, engine = ai_client
    consent(client, sign)
    request_id = uuid4()
    assert ai_suggest(client, workspace, sign, request_id=request_id).json()["proposed"] == 2
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT id, reference FROM source_items ORDER BY reference")
        ).all()
    assert [row.reference for row in rows] == [
        f"ai-suggestion:{request_id}:1",
        f"ai-suggestion:{request_id}:2",
    ]
    usage = scalar(engine, "SELECT count(*) FROM ai_usage")
    base = f"/api/v2/workspaces/{workspace}"
    assert delete(client, base, auth(sign, "member"), rows[0].id).status_code == 204
    kept = scalar(engine, "SELECT excerpt FROM source_items WHERE id=:id", id=rows[1].id)
    assert "MARKER-9c1e" in kept
    assert scalar(engine, "SELECT count(*) FROM ai_usage") == usage


def test_source_foreign_keys_are_all_handled(pg):
    engine, _ = pg

    def referencing(table):
        with engine.connect() as connection:
            return set(
                connection.execute(
                    text("""SELECT conrelid::regclass::text FROM pg_constraint
                    WHERE contype='f' AND confrelid=CAST(:t AS regclass)"""),
                    {"t": table},
                ).scalars()
            )

    # A new reference to these tables must be handled by delete_source. The Gmail
    # and Slack ledgers handle themselves: ON DELETE SET NULL leaves a tombstone (0113).
    # A reply draft goes with its email (ON DELETE CASCADE); a draft in Gmail stays (0121a).
    assert referencing("source_items") == {
        "audit_events",
        "evidence_links",
        "gmail_imported_messages",
        "reply_drafts",
        "slack_imported_messages",
        "task_proposals",
    }
    assert referencing("task_proposals") == {"proposal_events"}


def _member(setup):
    service, workspace, _, users = setup
    return service, workspace, users, Principal("test", "member")


def _source(service, workspace, principal, label="Synthetic"):
    return service.create_source(
        principal,
        workspace,
        ManualSource(reference=f"synthetic:{uuid4()}", summary=label, excerpt=f"{MARKER} {label}"),
    )


GRANT = """INSERT INTO erasure_grants (scope, workspace_id, user_id, source_id)
    VALUES ('source', :w, :u, :id)"""


def test_source_grant_requires_unused_source_of_active_writer(setup):
    service, workspace, users, member = _member(setup)
    engine = service.engine
    other = setup[2]
    source = _source(service, workspace, member)
    owners = _source(service, workspace, Principal("test", "owner"))
    linked = _source(service, workspace, member)
    task = service.create_work(member, workspace, Task(title="Uses evidence"))
    service.link_evidence(
        member,
        workspace,
        task.id,
        linked,
        visibility=EvidenceVisibility.PRIVATE,
        expected_version=1,
    )
    uid = users["member"]
    for params in (
        {"w": workspace, "u": uid, "id": linked},
        {"w": workspace, "u": uid, "id": owners},
        {"w": other, "u": uid, "id": source},
        {"w": workspace, "u": uid, "id": uuid4()},
        {"w": workspace, "u": users["owner"], "id": source},
    ):
        with pytest.raises(DBAPIError, match="unused source"), engine.begin() as connection:
            connection.execute(text(GRANT), params)
    with pytest.raises(DBAPIError, match="unused source"), engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=:w AND user_id=:u"),
            {"w": workspace, "u": uid},
        )
        connection.execute(text(GRANT), {"w": workspace, "u": uid, "id": source})
    without_target = (
        "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('source', :w, :u)"
    )
    with pytest.raises(DBAPIError, match="unused source"), engine.begin() as connection:
        connection.execute(text(without_target), {"w": workspace, "u": uid})
    with engine.begin() as connection:
        connection.execute(
            text("""UPDATE memberships SET active=false, left_at=now()
                WHERE workspace_id=:w AND user_id=:u"""),
            {"w": workspace, "u": uid},
        )
    with pytest.raises(DBAPIError, match="unused source"), engine.begin() as connection:
        connection.execute(text(GRANT), {"w": workspace, "u": uid, "id": source})
    # A departed member's grant passes its trigger check, so the target check decides.
    with pytest.raises(DBAPIError, match="erasure_grants_source_target"), engine.begin() as c:
        c.execute(
            text("""INSERT INTO erasure_grants (scope, workspace_id, user_id, source_id)
                VALUES ('member', :w, :u, :id)"""),
            {"w": workspace, "u": uid, "id": source},
        )
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0


def test_source_grant_allows_only_that_sources_history(setup):
    service, workspace, users, member = _member(setup)
    engine = service.engine
    proposals = ProposalService(engine)
    target = _source(service, workspace, member, "Target")
    sibling = _source(service, workspace, member, "Sibling")
    target_proposal = proposals.suggest(member, workspace, target)
    sibling_proposal = proposals.suggest(member, workspace, sibling)
    task = service.create_work(member, workspace, Task(title="Work history"))
    from flowpilot_api.notes import NoteBody, NotesService

    NotesService(engine).create(member, workspace, NoteBody(body="Note"))
    params = {
        "w": workspace,
        "u": users["member"],
        "id": target,
        "sibling": sibling,
        "sibling_proposal": sibling_proposal.id,
        "work": task.id,
    }
    for sql in (
        "DELETE FROM audit_events WHERE source_id=:sibling",
        "DELETE FROM proposal_events WHERE proposal_id=:sibling_proposal",
        "DELETE FROM audit_events WHERE work_id=:work",
        "DELETE FROM note_events",
        "UPDATE audit_events SET operation='x' WHERE source_id=:id",
        "TRUNCATE audit_events CASCADE",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            connection.execute(text(GRANT), params)
            connection.execute(text(sql), params)
    # The branch re-checks the source, so a grant made before it became evidence or
    # changed owner cannot delete its history afterwards.
    for change in (
        """INSERT INTO evidence_links (workspace_id, work_id, source_id, source_owner_id,
            visibility) VALUES (:w, :work, :id, :u, 'private')""",
        "UPDATE source_items SET owner_id=(SELECT id FROM users WHERE id<>:u LIMIT 1) WHERE id=:id",
    ):
        with pytest.raises(DBAPIError, match="append-only|violates"), engine.begin() as c:
            c.execute(text(GRANT), params)
            c.execute(text(change), params)
            c.execute(text("DELETE FROM audit_events WHERE source_id=:id"), params)
    with pytest.raises(DBAPIError, match="released before commit"), engine.begin() as connection:
        connection.execute(text(GRANT), params)
    before = scalar(engine, "SELECT count(*) FROM audit_events")
    service.delete_source(member, workspace, target)
    assert scalar(engine, "SELECT count(*) FROM audit_events") == before - 1
    assert counts(engine, target, target_proposal.id) == GONE
    assert counts(engine, sibling, sibling_proposal.id)["events"] == 1
    assert scalar(engine, "SELECT count(*) FROM note_events") == 1


def test_source_branch_recheck_blocks_new_evidence(setup):
    """Same-transaction evidence after the grant: the guard refuses the history delete."""
    service, workspace, users, member = _member(setup)
    engine = service.engine
    source = _source(service, workspace, member)
    task = service.create_work(member, workspace, Task(title="Late link"))
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(GRANT), {"w": workspace, "u": users["member"], "id": source})
        connection.execute(
            text("""INSERT INTO evidence_links (workspace_id, work_id, source_id,
                source_owner_id, visibility) VALUES (:w, :work, :id, :u, 'private')"""),
            {"w": workspace, "work": task.id, "id": source, "u": users["member"]},
        )
        connection.execute(text("DELETE FROM audit_events WHERE source_id=:id"), {"id": source})


def test_note_grant_requires_writer_and_rechecks_archive(setup):
    """FP-070: the note branch now matches the work and source branches."""
    service, workspace, users, member = _member(setup)
    engine = service.engine
    from flowpilot_api.notes import NoteBody, NoteDelete, NotesService, NoteState

    notes = NotesService(engine)
    note = notes.create(member, workspace, NoteBody(body="Archived note"))
    archived = notes.update(
        member, workspace, note.id, NoteState(expected_version=1, archived=True)
    )
    grant = """INSERT INTO erasure_grants (scope, workspace_id, user_id, note_id)
        VALUES ('note', :w, :u, :id)"""
    params = {"w": workspace, "u": users["member"], "id": note.id}
    with pytest.raises(DBAPIError, match="active author"), engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=:w AND user_id=:u"),
            params,
        )
        connection.execute(text(grant), params)
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(grant), params)
        connection.execute(text("UPDATE notes SET archived=false WHERE id=:id"), params)
        connection.execute(text("DELETE FROM note_events WHERE note_id=:id"), params)
    notes.delete(member, workspace, note.id, NoteDelete(expected_version=archived.version))
    assert scalar(engine, "SELECT count(*) FROM note_events WHERE note_id=:id", id=note.id) == 0


def test_delete_races_with_suggestion_and_evidence_writes(setup):
    service, workspace, _, member = _member(setup)
    proposals = ProposalService(service.engine)
    expected = (
        SourceNotFound,
        SourceInUse,
        ProposalNotFound,
        ReviewConflict,
        VersionConflict,
        InvalidTransition,
        WorkNotFound,
    )

    def outcome(call):
        try:
            call()
            return "ok"
        except expected:
            return "lost"

    def accept(source, proposal):
        proposals.review(
            member, workspace, proposal.id, Review(decision="accept", expected_version=1)
        )

    def dismiss(source, proposal):
        proposals.review(
            member, workspace, proposal.id, Review(decision="dismiss", expected_version=1)
        )

    def correct(source, proposal):
        proposals.correct(
            member,
            workspace,
            proposal.id,
            Correction(expected_version=1, title="Changed", due_date=None),
        )

    def link(source, proposal):
        task = service.create_work(member, workspace, Task(title="Race"))
        service.link_evidence(
            member,
            workspace,
            task.id,
            source,
            visibility=EvidenceVisibility.PRIVATE,
            expected_version=1,
        )

    def again(source, proposal):
        service.delete_source(member, workspace, source)

    for rival, with_proposal, both in (
        (accept, True, False),
        (dismiss, True, True),
        (correct, True, True),
        (link, False, False),
        (again, False, False),
    ):
        for _ in range(3):
            source = _source(service, workspace, member)
            proposal = proposals.suggest(member, workspace, source) if with_proposal else None
            calls = (
                lambda source=source: service.delete_source(member, workspace, source),
                lambda source=source, proposal=proposal, rival=rival: rival(source, proposal),
            )
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = sorted(pool.map(outcome, calls))
            # Dismissing or correcting can both succeed when they win the race.
            assert results in ([["lost", "ok"], ["ok", "ok"]] if both else [["lost", "ok"]])
    # Delete against a first suggestion: never a database error.
    for _ in range(3):
        source = _source(service, workspace, member)
        calls = (
            lambda source=source: service.delete_source(member, workspace, source),
            lambda source=source: proposals.suggest(member, workspace, source),
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert "ok" in list(pool.map(outcome, calls))
    assert scalar(service.engine, "SELECT count(*) FROM erasure_grants") == 0


def test_link_evidence_waits_for_a_source_deletion(setup):
    """FOR KEY SHARE turns a concurrent deletion into a clean SourceNotFound."""
    service, workspace, users, member = _member(setup)
    engine = service.engine
    source = _source(service, workspace, member)
    task = service.create_work(member, workspace, Task(title="Waits"))
    params = {"w": workspace, "u": users["member"], "id": source}
    blocker = engine.connect()
    transaction = blocker.begin()
    pid = blocker.execute(text("SELECT pg_backend_pid()")).scalar_one()
    blocker.execute(text("SELECT id FROM source_items WHERE id=:id FOR UPDATE"), params)
    blocker.execute(text(GRANT), params)
    blocker.execute(text("DELETE FROM audit_events WHERE source_id=:id"), params)
    blocker.execute(text("DELETE FROM source_items WHERE id=:id"), params)
    blocker.execute(text("DELETE FROM erasure_grants WHERE transaction_id = pg_current_xact_id()"))
    result = {}

    def run():
        try:
            service.link_evidence(
                member,
                workspace,
                task.id,
                source,
                visibility=EvidenceVisibility.PRIVATE,
                expected_version=1,
            )
            result["outcome"] = "linked"
        except Exception as error:  # noqa: BLE001 - the test reports which error it was
            result["outcome"] = type(error).__name__

    thread = threading.Thread(target=run)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            # A new transaction each poll, so the snapshot is fresh (FP-059).
            with engine.connect() as connection:
                waiting = connection.execute(
                    text("""SELECT count(*) FROM pg_stat_activity
                    WHERE :pid = ANY(pg_blocking_pids(pid))"""),
                    {"pid": pid},
                ).scalar_one()
            if waiting:
                break
            time.sleep(0.05)
        assert waiting, "link_evidence never waited for the deletion"
    finally:
        transaction.commit()
        blocker.close()
        thread.join(10)
    assert result == {"outcome": "SourceNotFound"}


def _load(name):
    spec = importlib.util.spec_from_file_location(name, MIGRATIONS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_deletion_migration_roundtrip(pg):
    engine, config = pg
    previous, current = _load("0024_work_deletion"), _load("0025_source_deletion")
    # The downgrade restores 0024's functions exactly (decision 0013).
    assert current.check_function(source=False) == previous.check_function(work=True)
    assert current.guard_function(source=False) == previous.guard_function(work=True)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0024_work_deletion")
        assert (
            connection.execute(
                text("""SELECT count(*) FROM information_schema.columns
                WHERE table_schema=current_schema() AND table_name='erasure_grants'
                AND column_name='source_id'""")
            ).scalar_one()
            == 0
        )
        for function in ("check_erasure_grant", "guard_history_delete"):
            source = connection.execute(
                text("""SELECT prosrc FROM pg_proc WHERE proname=:name
                    AND pronamespace = CAST(current_schema() AS regnamespace)"""),
                {"name": function},
            ).scalar_one()
            assert "'source'" not in source and "'work'" in source
            assert "FROM notes n" not in source or function == "check_erasure_grant"
        with pytest.raises(DBAPIError, match="erasure_grants_scope_check"):
            with connection.begin_nested():
                connection.execute(
                    text("""INSERT INTO erasure_grants (scope, workspace_id, user_id)
                    VALUES ('source', gen_random_uuid(), gen_random_uuid())""")
                )
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
            SCHEMA_REVISION
        )
    assert SCHEMA_REVISION == "0033_reply_checked_absent"
