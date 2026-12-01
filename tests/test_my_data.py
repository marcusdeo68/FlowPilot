"""Your data: export parity, permanent leave with private erasure, and the erasure guard."""

import json
import threading
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import my_data
from flowpilot_api.access import Role
from flowpilot_api.membership_service import LastOwnerConflict, MembershipService
from flowpilot_api.work_service import Principal
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres


def auth(sign, subject, scope="flowpilot:read flowpilot:write"):
    return {"Authorization": f"Bearer {sign(subject, overrides={'scope': scope})}"}


def post(client, sign, subject, path, body):
    response = client.post(path, json=body, headers=auth(sign, subject))
    assert response.status_code in (200, 201), response.text
    return response.json()


def scenario(client, workspace, sign):
    """A member with private and shared work, sources, notes, and a note suggestion."""
    base = f"/api/v2/workspaces/{workspace}"
    task = {"kind": "task", "title": "x"}
    private = post(client, sign, "member", f"{base}/work", {"item": task | {"title": "Private"}})
    shared = post(
        client,
        sign,
        "member",
        f"{base}/work",
        {"item": task | {"title": "Shared"}, "visibility": "workspace"},
    )
    owner_private = post(
        client, sign, "owner", f"{base}/work", {"item": task | {"title": "Owner private"}}
    )

    def source(ref):
        return post(
            client,
            sign,
            "member",
            f"{base}/sources",
            {"reference": ref, "summary": f"{ref} summary", "excerpt": f"{ref} excerpt"},
        )["id"]

    def link(work, source_id, visibility, version):
        return post(
            client,
            sign,
            "member",
            f"{base}/work/{work['id']}/evidence",
            {"source_id": source_id, "visibility": visibility, "expected_version": version},
        )

    private_source = source("private-source")
    shared_source = source("shared-source")
    hidden_link_source = source("hidden-link-source")
    private = link(private, private_source, "private", 1)
    shared = link(shared, shared_source, "summary_shared", 1)
    shared = link(shared, hidden_link_source, "private", shared["version"])
    note = post(client, sign, "member", f"{base}/notes", {"body": "Shared idea"})
    proposal = client.put(
        f"{base}/notes/{note['id']}/task-proposal",
        json={"expected_version": note["version"]},
        headers=auth(sign, "member"),
    ).json()
    shared = link(shared, proposal["source_id"], "excerpt_shared", shared["version"])
    post(client, sign, "member", f"{base}/notes", {"body": "Plain note"})

    def step(subject, work, text_value):
        return post(
            client,
            sign,
            subject,
            f"{base}/work/{work['id']}/checklist",
            {"expected_version": work["version"], "text": text_value},
        )["task"]

    # The member adds checklist steps to both tasks; the owner checks one shared step.
    private = step("member", step("member", private, "Private step 1"), "Private step 2")
    shared = step("member", step("member", shared, "Shared step 1"), "Shared step 2")
    first_shared = client.get(
        f"{base}/work/{shared['id']}/checklist", headers=auth(sign, "owner")
    ).json()["steps"][0]["id"]
    shared = post(
        client,
        sign,
        "owner",
        f"{base}/work/{shared['id']}/checklist/{first_shared}/check",
        {"expected_version": shared["version"], "done": True},
    )["task"]
    return {
        "private": private,
        "shared": shared,
        "owner_private": owner_private,
        "note_source": proposal["source_id"],
        "shared_source": shared_source,
    }


def scalar(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def member_version(engine, workspace, user):
    return scalar(
        engine,
        "SELECT version FROM memberships WHERE workspace_id=:w AND user_id=:u",
        w=workspace,
        u=user,
    )


def test_summary_counts_what_leaving_changes(workspace_client):
    client, workspace, _, users, sign = workspace_client
    scenario(client, workspace, sign)
    summary = client.get(
        f"/api/v2/workspaces/{workspace}/my-data", headers=auth(sign, "member")
    ).json()
    assert summary["role"] == "member" and summary["can_leave"] is True
    assert summary["will_delete"] == {"notes": 2, "private_work": 1, "sources": 2}
    assert summary["will_keep"] == {"shared_work": 1, "shared_sources": 2}
    owner = client.get(f"/api/v2/workspaces/{workspace}/my-data", headers=auth(sign, "owner"))
    assert owner.json()["can_leave"] is False
    outsider = client.get(f"/api/v2/workspaces/{workspace}/my-data", headers=auth(sign, "outsider"))
    assert outsider.status_code == 403


def test_export_matches_visibility_rules(workspace_client):
    client, workspace, other, users, sign = workspace_client
    made = scenario(client, workspace, sign)
    response = client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign, "member"))
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith(f'attachment; filename="flowpilot-export-{workspace}-')
    document = json.loads(response.content)
    assert document["format_version"] == 1
    assert document["workspace"]["role"] == "member"
    titles = {item["data"]["title"] for item in document["work"]}
    assert titles == {"Private", "Shared"}
    assert {note["body"] for note in document["notes"]} == {"Shared idea", "Plain note"}
    assert len(document["sources"]) == 4
    shared = next(item for item in document["work"] if item["data"]["title"] == "Shared")
    assert len(shared["evidence"]) == 3 and shared["history"]
    assert shared["checklist"] == [
        {"text": "Shared step 1", "done": True},
        {"text": "Shared step 2", "done": False},
    ]
    assert (shared["checklist_total"], shared["checklist_done"]) == (2, 1)
    private = next(item for item in document["work"] if item["data"]["title"] == "Private")
    assert [step["text"] for step in private["checklist"]] == ["Private step 1", "Private step 2"]
    assert (private["checklist_total"], private["checklist_done"]) == (2, 0)
    # The owner sees only explicitly shared evidence fields, never the private link.
    owner = json.loads(
        client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign, "owner")).content
    )
    assert {item["data"]["title"] for item in owner["work"]} == {"Shared", "Owner private"}
    owner_shared = next(item for item in owner["work"] if item["data"]["title"] == "Shared")
    assert sorted(owner_shared["evidence"], key=lambda e: e["summary"]) == [
        {"summary": "Shared idea", "excerpt": "Shared idea"},
        {"summary": "shared-source summary"},
    ]
    assert owner["sources"] == [] and owner["notes"] == []
    assert made["owner_private"]["id"] not in response.text
    reader = client.get(
        f"/api/v2/workspaces/{workspace}/export",
        headers=auth(sign, "observer", "flowpilot:read"),
    )
    assert reader.status_code == 200
    assert (
        client.get(f"/api/v2/workspaces/{other}/export", headers=auth(sign, "member")).status_code
        == 403
    )


def test_export_includes_repeat_rules_but_not_series_links(workspace_client):
    client, workspace, _, _, sign = workspace_client
    made = scenario(client, workspace, sign)
    base = f"/api/v2/workspaces/{workspace}/work"
    repeating = post(
        client,
        sign,
        "member",
        base,
        {
            "item": {"kind": "task", "title": "Repeating", "due_date": "2027-01-31"},
            "repeat": {"unit": "monthly", "interval": 1},
        },
    )
    for target, version in (("active", 1), ("completed", 2)):
        post(
            client,
            sign,
            "member",
            f"{base}/{repeating['id']}/transitions",
            {"target": target, "expected_version": version},
        )
    response = client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign, "member"))
    document = json.loads(response.content)
    exported = [item for item in document["work"] if item["data"]["title"] == "Repeating"]
    assert sorted(item["data"]["due_date"] for item in exported) == ["2027-01-31", "2027-02-28"]
    assert {json.dumps(item["repeat"]) for item in exported} == {
        json.dumps({"unit": "monthly", "interval": 1})
    }
    assert next(i for i in document["work"] if i["id"] == made["shared"]["id"])["repeat"] is None
    assert document["format_version"] == 1
    assert "recurrence_previous_id" not in response.text and "repeat_day" not in response.text


def test_export_includes_own_pilot_feedback(workspace_client):
    client, workspace, _, _, sign = workspace_client
    scenario(client, workspace, sign)
    path = f"/api/v2/workspaces/{workspace}/export"
    assert json.loads(client.get(path, headers=auth(sign, "member")).content)["feedback"] == []
    post(client, sign, "member", "/api/v2/feedback", {"message": "Member note to the operator"})
    post(client, sign, "owner", "/api/v2/feedback", {"message": "Owner note to the operator"})
    document = json.loads(client.get(path, headers=auth(sign, "member")).content)
    assert [item["message"] for item in document["feedback"]] == ["Member note to the operator"]
    assert document["format_version"] == 1


def test_export_size_limit_is_explicit(workspace_client, monkeypatch):
    client, workspace, _, _, sign = workspace_client
    scenario(client, workspace, sign)
    monkeypatch.setattr(my_data, "ROW_LIMIT", 1)
    response = client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign, "member"))
    assert response.status_code == 413


def test_cookie_export_requires_the_tab_csrf_token(setup, token_tools):
    service, workspace, _, _ = setup
    config, verifier, sign = token_tools
    origin = "http://127.0.0.1"
    with service.engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    app = create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=origin)
    with TestClient(app, base_url=origin) as client:
        issued = client.post(
            "/api/v2/session",
            headers={"Authorization": f"Bearer {sign('member')}", "Origin": origin},
        )
        assert issued.status_code == 201
        csrf = issued.json()["csrf_token"]
        path = f"/api/v2/workspaces/{workspace}/export"
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-CSRF-Token": "0" * 64}).status_code == 401
        assert client.get(path, headers={"X-CSRF-Token": csrf}).status_code == 200
        cross = client.get(path, headers={"X-CSRF-Token": csrf, "Sec-Fetch-Site": "cross-site"})
        assert cross.status_code == 403


def test_leave_erases_private_data_and_keeps_shared_work(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    engine = setup[0].engine
    made = scenario(client, workspace, sign)
    before_owner = scalar(
        engine,
        "SELECT count(*) FROM work_items WHERE creator_id=:u",
        u=users["owner"],
    )
    base = f"/api/v2/workspaces/{workspace}"
    stale = client.post(f"{base}/leave", json={"expected_version": 9}, headers=auth(sign, "member"))
    assert stale.status_code == 409
    reader = client.post(
        f"{base}/leave",
        json={"expected_version": 1},
        headers=auth(sign, "member", "flowpilot:read"),
    )
    assert reader.status_code == 403
    left = client.post(f"{base}/leave", json={"expected_version": 1}, headers=auth(sign, "member"))
    assert left.status_code == 200, left.text
    assert left.json()["deleted"] == {
        "notes": 2,
        "private_work": 1,
        "sources": 2,
        "evidence_links": 2,
        "invitations_revoked": 0,
    }
    user = users["member"]
    assert scalar(engine, "SELECT count(*) FROM notes WHERE owner_id=:u", u=user) == 0
    assert scalar(engine, "SELECT count(*) FROM note_events WHERE actor_id=:u", u=user) == 0
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM work_items WHERE creator_id=:u AND visibility='private'",
            u=user,
        )
        == 0
    )
    with engine.connect() as connection:
        kept = {
            row.id: (row.reference, row.excerpt, row.note_id)
            for row in connection.execute(
                text("SELECT id, reference, excerpt, note_id FROM source_items WHERE owner_id=:u"),
                {"u": user},
            )
        }
    assert set(map(str, kept)) == {made["note_source"], made["shared_source"]}
    assert all(ref.startswith("removed-source:") and note is None for ref, _, note in kept.values())
    by_id = {str(key): value for key, value in kept.items()}
    # The note source shares its excerpt; the summary-only source keeps no excerpt.
    assert by_id[made["note_source"]][1] == "Shared idea"
    assert by_id[made["shared_source"]][1] == "(removed)"
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0
    # The private task's steps are gone; the shared task keeps its steps and the
    # owner's checklist history.
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM task_checklist_steps WHERE work_id=:w",
            w=made["private"]["id"],
        )
        == 0
    )
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM task_checklist_steps WHERE work_id=:w",
            w=made["shared"]["id"],
        )
        == 2
    )
    assert (
        scalar(
            engine,
            """SELECT count(*) FROM audit_events WHERE work_id=:w AND actor_id=:u
            AND operation='checklist_changed'""",
            w=made["shared"]["id"],
            u=users["owner"],
        )
        == 1
    )
    assert (
        scalar(
            engine,
            "SELECT left_at IS NOT NULL AND NOT active FROM memberships WHERE user_id=:u",
            u=user,
        )
        is True
    )
    assert (
        scalar(engine, "SELECT count(*) FROM work_items WHERE creator_id=:u", u=users["owner"])
        == before_owner
    )
    # Everyone else still sees the shared task, its history, and shared evidence.
    shared_id = made["shared"]["id"]
    assert client.get(f"{base}/work/{shared_id}", headers=auth(sign, "owner")).status_code == 200
    history = client.get(f"{base}/work/{shared_id}/history", headers=auth(sign, "owner")).json()
    assert [event["operation"] for event in history][0] == "created"
    evidence = client.get(f"{base}/work/{shared_id}/evidence", headers=auth(sign, "owner")).json()
    assert len(evidence) == 2
    # The member is gone and cannot come back.
    assert client.get(base, headers=auth(sign, "member")).status_code == 403
    again = client.post(f"{base}/leave", json={"expected_version": 2}, headers=auth(sign, "member"))
    assert again.status_code == 403
    reactivate = client.patch(
        f"{base}/members/{user}",
        json={"role": "member", "active": True, "expected_version": 2},
        headers=auth(sign, "owner"),
    )
    assert reactivate.status_code == 409
    assert "left the workspace" in reactivate.json()["detail"]
    owner_history = client.get(f"{base}/membership-history", headers=auth(sign, "owner")).json()
    assert any(
        event["actor_id"] == str(user)
        and event["target_id"] == str(user)
        and event["to_active"] is False
        for event in owner_history
    )


def test_last_owner_cannot_leave_and_owner_leave_revokes_invitations(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    alone = client.post(f"{base}/leave", json={"expected_version": 1}, headers=auth(sign, "owner"))
    assert alone.status_code == 409
    assert "at least one active owner" in alone.json()["detail"]
    promoted = client.patch(
        f"{base}/members/{users['member']}",
        json={"role": "owner", "active": True, "expected_version": 1},
        headers=auth(sign, "owner"),
    )
    assert promoted.status_code == 200
    engine = setup[0].engine
    newcomer = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, :iss, 'newcomer')"),
            {"id": newcomer, "iss": scalar(engine, "SELECT issuer FROM users LIMIT 1")},
        )
    invited = client.post(
        f"{base}/invitations",
        json={"user_id": str(newcomer), "role": "member"},
        headers=auth(sign, "owner"),
    )
    assert invited.status_code == 201, invited.text
    left = client.post(f"{base}/leave", json={"expected_version": 1}, headers=auth(sign, "owner"))
    assert left.status_code == 200, left.text
    assert left.json()["deleted"]["invitations_revoked"] == 1
    assert scalar(engine, "SELECT status FROM workspace_invitations") == "revoked"
    assert scalar(engine, "SELECT count(*) FROM invitation_events WHERE operation='revoked'") == 1


def test_concurrent_owner_leaves_keep_one_owner(setup, token_tools):
    service, workspace, _, users = setup
    engine = service.engine
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='owner' WHERE user_id=:u"), {"u": users["member"]}
        )
    memberships = MembershipService(engine)
    barrier = threading.Barrier(2)
    results = []

    def leave(name):
        barrier.wait()
        try:
            memberships.leave_workspace(Principal("test", name), workspace, expected_version=1)
            results.append("left")
        except LastOwnerConflict:
            results.append("last-owner")

    threads = [threading.Thread(target=leave, args=(name,)) for name in ("owner", "member")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["last-owner", "left"]
    assert (
        scalar(
            engine,
            "SELECT count(*) FROM memberships WHERE workspace_id=:w AND active AND role='owner'",
            w=workspace,
        )
        == 1
    )


def _note(engine, workspace, user):
    note = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO notes (id, workspace_id, owner_id, body)
            VALUES (:id, :w, :u, 'Synthetic')"""),
            {"id": note, "w": workspace, "u": user},
        )
        connection.execute(
            text("""INSERT INTO note_events (workspace_id, note_id, actor_id, version, operation)
            VALUES (:w, :id, :u, 1, 'created')"""),
            {"id": note, "w": workspace, "u": user},
        )
    return note


def _leave_row(connection, workspace, user):
    connection.execute(
        text("""UPDATE memberships SET active=false, left_at=now()
        WHERE workspace_id=:w AND user_id=:u"""),
        {"w": workspace, "u": user},
    )


def test_append_only_history_without_a_grant(setup):
    service, workspace, _, users = setup
    engine = service.engine
    _note(engine, workspace, users["member"])
    for sql in (
        "DELETE FROM note_events",
        "UPDATE note_events SET operation='edited'",
        "TRUNCATE note_events CASCADE",
        "TRUNCATE proposal_events CASCADE",
        "TRUNCATE audit_events CASCADE",
    ):
        with pytest.raises(DBAPIError), engine.begin() as connection:
            connection.execute(text(sql))
    assert scalar(engine, "SELECT count(*) FROM note_events") == 1


def test_grant_only_for_departed_member_in_own_transaction(setup):
    service, workspace, _, users = setup
    engine = service.engine
    member = users["member"]
    grant = "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('member', :w, :u)"
    with pytest.raises(DBAPIError, match="has left"), engine.begin() as connection:
        connection.execute(text(grant), {"w": workspace, "u": member})
    with pytest.raises(DBAPIError, match="current transaction"), engine.begin() as connection:
        _leave_row(connection, workspace, member)
        connection.execute(
            text("""INSERT INTO erasure_grants (transaction_id, scope, workspace_id, user_id)
            VALUES ('1', 'member', :w, :u)"""),
            {"w": workspace, "u": member},
        )
    with pytest.raises(DBAPIError, match="released before commit"), engine.begin() as connection:
        _leave_row(connection, workspace, member)
        connection.execute(text(grant), {"w": workspace, "u": member})
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        _leave_row(connection, workspace, member)
        connection.execute(text(grant), {"w": workspace, "u": member})
        connection.execute(
            text(
                "UPDATE erasure_grants SET scope='member' WHERE transaction_id=pg_current_xact_id()"
            )
        )


def test_grant_is_scoped_to_member_workspace_and_delete(setup):
    service, workspace, _, users = setup
    engine = service.engine
    member, observer = users["member"], users["observer"]
    _note(engine, workspace, member)
    _note(engine, workspace, observer)
    grant = "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('member', :w, :u)"
    for sql in (
        "DELETE FROM note_events WHERE actor_id=:other",
        "UPDATE note_events SET operation='edited' WHERE actor_id=:u",
        "TRUNCATE note_events CASCADE",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            _leave_row(connection, workspace, member)
            connection.execute(text(grant), {"w": workspace, "u": member})
            connection.execute(text(sql), {"u": member, "other": observer})
    assert scalar(engine, "SELECT count(*) FROM note_events") == 2


def test_open_grant_is_invisible_to_other_transactions(setup):
    service, workspace, _, users = setup
    engine = service.engine
    member = users["member"]
    _note(engine, workspace, member)
    with engine.connect() as holder:
        transaction = holder.begin()
        _leave_row(holder, workspace, member)
        holder.execute(
            text(
                "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('member', :w, :u)"
            ),
            {"w": workspace, "u": member},
        )
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as other:
            other.execute(text("DELETE FROM note_events WHERE actor_id=:u"), {"u": member})
        transaction.rollback()
    assert scalar(engine, "SELECT count(*) FROM note_events") == 1


def test_member_erasure_migration_roundtrip(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0013_login_start_index")
        assert connection.execute(text("SELECT to_regclass('erasure_grants')")).scalar() is None
        assert (
            connection.execute(
                text("""SELECT p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
                WHERE t.tgname='note_events_no_edit' AND t.tgrelid='note_events'::regclass""")
            ).scalar_one()
            == "reject_audit_edit"
        )
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT count(*) FROM erasure_grants")).scalar_one() == 0


def _workspace_rows(engine, workspace):
    """Row counts for every table that stores this workspace's data."""
    with engine.connect() as connection:
        tables = (
            connection.execute(
                text("""SELECT table_name FROM information_schema.columns
                WHERE column_name='workspace_id' AND table_schema=current_schema()
                AND table_name NOT IN ('workspace_erasures', 'erasure_grants')""")
            )
            .scalars()
            .all()
        )
        counts = {
            table: connection.execute(
                text(f"SELECT count(*) FROM {table} WHERE workspace_id=:w"),  # noqa: S608
                {"w": workspace},
            ).scalar_one()
            for table in tables
        }
        counts["workspaces"] = connection.execute(
            text("SELECT count(*) FROM workspaces WHERE id=:w"), {"w": workspace}
        ).scalar_one()
        counts["invitation_events"] = connection.execute(
            text("""SELECT count(*) FROM invitation_events e JOIN workspace_invitations i
            ON i.id=e.invitation_id WHERE i.workspace_id=:w"""),
            {"w": workspace},
        ).scalar_one()
    return counts


def test_only_owner_deletes_workspace_and_everything_in_it(workspace_client, setup):
    client, workspace, other, users, sign = workspace_client
    engine = setup[0].engine
    scenario(client, workspace, sign)
    base = f"/api/v2/workspaces/{workspace}"
    post(client, sign, "owner", f"{base}/notes", {"body": "Owner note"})
    newcomer = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, :iss, 'newcomer')"),
            {"id": newcomer, "iss": scalar(engine, "SELECT issuer FROM users LIMIT 1")},
        )
    post(client, sign, "owner", f"{base}/invitations", {"user_id": str(newcomer), "role": "member"})
    other_before = _workspace_rows(engine, other)
    assert _workspace_rows(engine, workspace)["task_checklist_steps"] == 4

    def delete(subject, name="Synthetic A", version=1):
        return client.post(
            f"{base}/delete",
            json={"expected_version": version, "confirm_name": name},
            headers=auth(sign, subject),
        )

    assert delete("member").status_code == 403
    busy = delete("owner")
    assert busy.status_code == 409 and "other members" in busy.json()["detail"]
    summary = client.get(f"{base}/my-data", headers=auth(sign, "owner")).json()
    assert summary["can_delete"] is False
    # The owner removes the observer; the member leaves on their own.
    removed = client.patch(
        f"{base}/members/{users['observer']}",
        json={"role": "observer", "active": False, "expected_version": 1},
        headers=auth(sign, "owner"),
    )
    assert removed.status_code == 200
    left = client.post(f"{base}/leave", json={"expected_version": 1}, headers=auth(sign, "member"))
    assert left.status_code == 200
    summary = client.get(f"{base}/my-data", headers=auth(sign, "owner")).json()
    assert summary["can_delete"] is True
    assert delete("owner", name="Wrong name").status_code == 409
    assert delete("owner", version=7).status_code == 409
    assert delete("owner", name="  Synthetic A  ").status_code == 204
    assert set(_workspace_rows(engine, workspace).values()) == {0}
    assert _workspace_rows(engine, other) == other_before
    assert scalar(engine, "SELECT count(*) FROM erasure_grants") == 0
    erased_by = scalar(
        engine, "SELECT erased_by FROM workspace_erasures WHERE workspace_id=:w", w=workspace
    )
    assert erased_by == users["owner"]
    assert client.get(base, headers=auth(sign, "owner")).status_code == 403
    assert delete("owner").status_code == 403


def test_workspace_grant_and_tombstone_are_guarded(setup):
    service, workspace, other, users = setup
    engine = service.engine
    grant = "INSERT INTO erasure_grants (scope, workspace_id, user_id) VALUES ('workspace', :w, :u)"
    # Other members are still active in workspace A, so no grant is possible there.
    with pytest.raises(DBAPIError, match="only active owner"), engine.begin() as connection:
        connection.execute(text(grant), {"w": workspace, "u": users["owner"]})
    with pytest.raises(DBAPIError, match="only active owner"), engine.begin() as connection:
        connection.execute(text(grant), {"w": other, "u": users["owner"]})
    with pytest.raises(DBAPIError, match="requires a workspace grant"), engine.begin() as c:
        c.execute(
            text("""INSERT INTO workspace_erasures (id, workspace_id, erased_by)
            VALUES (gen_random_uuid(), :w, :u)"""),
            {"w": workspace, "u": users["owner"]},
        )
    _note(engine, workspace, users["member"])
    _note(engine, other, users["outsider"])
    # A valid grant for workspace B cannot touch workspace A or update history.
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(grant), {"w": other, "u": users["outsider"]})
        connection.execute(text("DELETE FROM note_events WHERE workspace_id=:w"), {"w": workspace})
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(grant), {"w": other, "u": users["outsider"]})
        connection.execute(text("UPDATE note_events SET operation='edited'"))
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(grant), {"w": other, "u": users["outsider"]})
        connection.execute(text("TRUNCATE workspace_events CASCADE"))
    assert scalar(engine, "SELECT count(*) FROM note_events") == 2


def test_delete_and_invitation_acceptance_serialize(setup):
    service, _, other, users = setup
    engine = service.engine
    memberships = MembershipService(engine)
    owner = Principal("test", "outsider")
    invited = memberships.invite(owner, other, users["member"], role=Role.MEMBER)
    barrier = threading.Barrier(2)
    results = {}

    def accept():
        barrier.wait()
        try:
            memberships.decide_invitation(
                Principal("test", "member"), invited.id, decision="accept", expected_version=1
            )
            results["accept"] = "ok"
        except Exception as exc:  # noqa: BLE001
            results["accept"] = type(exc).__name__

    def delete():
        barrier.wait()
        try:
            memberships.delete_workspace(
                owner, other, expected_version=1, confirm_name="Synthetic B"
            )
            results["delete"] = "ok"
        except Exception as exc:  # noqa: BLE001
            results["delete"] = type(exc).__name__

    threads = [threading.Thread(target=accept), threading.Thread(target=delete)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert list(results.values()).count("ok") == 1, results
    if results["delete"] == "ok":
        assert set(_workspace_rows(engine, other).values()) == {0}
    else:
        assert results["delete"] == "OtherMembersActive", results
        active = scalar(
            engine,
            "SELECT active FROM memberships WHERE workspace_id=:w AND user_id=:u",
            w=other,
            u=users["member"],
        )
        assert active is True


def test_workspace_erasure_migration_roundtrip(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0014_member_erasure")
        assert connection.execute(text("SELECT to_regclass('workspace_erasures')")).scalar() is None
        function = connection.execute(
            text("""SELECT p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
            WHERE t.tgname='workspace_events_no_edit'
            AND t.tgrelid='workspace_events'::regclass""")
        ).scalar_one()
        assert function == "reject_audit_edit"
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT count(*) FROM workspace_erasures")).scalar_one() == 0


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"expected_version": 1},
        {"confirm_name": "Synthetic A"},
        {"expected_version": True, "confirm_name": "Synthetic A"},
        {"expected_version": 1, "confirm_name": ""},
        {"expected_version": 1, "confirm_name": "x" * 201},
        {"expected_version": 1, "confirm_name": "a\x00b"},
        {"expected_version": 1, "confirm_name": "Synthetic A", "extra": 1},
    ],
)
def test_delete_rejects_invalid_bodies(workspace_client, body):
    client, workspace, _, _, sign = workspace_client
    response = client.post(
        f"/api/v2/workspaces/{workspace}/delete", json=body, headers=auth(sign, "owner")
    )
    assert response.status_code == 422


def test_observer_and_removed_owner_cannot_delete(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    body = {"expected_version": 1, "confirm_name": "Synthetic A"}
    assert (
        client.post(f"{base}/delete", json=body, headers=auth(sign, "observer")).status_code == 403
    )
    with setup[0].engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET active=false WHERE user_id=:u"), {"u": users["owner"]}
        )
    assert client.post(f"{base}/delete", json=body, headers=auth(sign, "owner")).status_code == 403
