"""Task checklists: contract, permissions, validation, bounds, races, sharing, migration."""

import threading

import pytest
from alembic import command
from flowpilot_api.checklists import AddStep, ChecklistService, DeleteStep
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work import Task
from flowpilot_api.work_service import Principal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.postgres


def auth(sign, subject, scope="flowpilot:read flowpilot:write"):
    return {"Authorization": "Bearer " + sign(subject, overrides={"scope": scope})}


def create_task(client, workspace, headers, visibility="private", kind="task"):
    response = client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=headers,
        json={"item": {"kind": kind, "title": "Plan trip"}, "visibility": visibility},
    )
    assert response.status_code == 201, response.text
    return response.json()


def checklist_path(workspace, work_id):
    return f"/api/v2/workspaces/{workspace}/work/{work_id}/checklist"


def add(client, path, headers, version, text_value):
    return client.post(
        path, headers=headers, json={"expected_version": version, "text": text_value}
    )


def test_checklist_contract_versions_counts_and_history(workspace_client):
    client, workspace, _, users, sign = workspace_client
    member = auth(sign, "member")
    task = create_task(client, workspace, member)
    path = checklist_path(workspace, task["id"])
    version = task["version"]
    for index, name in enumerate(("Book train", "Pack bag", "Water plants"), start=1):
        response = add(client, path, member, version, f"  {name}  ")
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["task"]["version"] == version + 1
        assert body["task"]["checklist_total"] == index
        assert body["task"]["checklist_done"] == 0
        assert body["steps"][-1]["text"] == name
        version = body["task"]["version"]
    steps = body["steps"]
    first, second, third = (step["id"] for step in steps)

    renamed = client.patch(
        f"{path}/{second}", headers=member, json={"expected_version": version, "text": "Pack"}
    )
    assert renamed.status_code == 200
    version = renamed.json()["task"]["version"]
    # Renaming to the same text is a no-op: same version, no audit row.
    same = client.patch(
        f"{path}/{second}", headers=member, json={"expected_version": version, "text": " Pack "}
    )
    assert same.status_code == 200 and same.json()["task"]["version"] == version

    checked = client.post(
        f"{path}/{first}/check", headers=member, json={"expected_version": version, "done": True}
    )
    assert checked.status_code == 200
    assert (
        checked.json()["task"]["checklist_done"],
        checked.json()["task"]["checklist_total"],
    ) == (
        1,
        3,
    )
    version = checked.json()["task"]["version"]
    again = client.post(
        f"{path}/{first}/check", headers=member, json={"expected_version": version, "done": True}
    )
    assert again.json()["task"]["version"] == version
    unchecked = client.post(
        f"{path}/{first}/check", headers=member, json={"expected_version": version, "done": False}
    )
    assert unchecked.json()["task"]["checklist_done"] == 0
    version = unchecked.json()["task"]["version"]
    deleted = client.post(
        f"{path}/{third}/delete", headers=member, json={"expected_version": version}
    )
    assert deleted.status_code == 200
    version = deleted.json()["task"]["version"]
    assert deleted.json()["task"]["checklist_total"] == 2

    listed = client.get(path, headers=member).json()
    assert [(step["id"], step["text"], step["done"]) for step in listed["steps"]] == [
        (first, "Book train", False),
        (second, "Pack", False),
    ]
    assert listed["task"]["version"] == version
    work = client.get(f"/api/v2/workspaces/{workspace}/work/{task['id']}", headers=member).json()
    assert (work["checklist_total"], work["checklist_done"], work["version"]) == (2, 0, version)
    history = client.get(
        f"/api/v2/workspaces/{workspace}/work/{task['id']}/history", headers=member
    ).json()
    assert [(event["operation"], event["version"]) for event in history] == [("created", 1)] + [
        ("checklist_changed", v) for v in range(2, version + 1)
    ]
    assert {event["actor_id"] for event in history} == {str(users["member"])}
    assert all("text" not in event for event in history)
    # Stale versions conflict, even when the change would be a no-op.
    stale = client.patch(
        f"{path}/{second}", headers=member, json={"expected_version": 1, "text": "Pack"}
    )
    assert stale.status_code == 409


def test_checklist_permissions(workspace_client):
    client, workspace, other, _, sign = workspace_client
    member, owner = auth(sign, "member"), auth(sign, "owner")
    observer, outsider = auth(sign, "observer"), auth(sign, "outsider")
    read_only = auth(sign, "member", "flowpilot:read")
    shared = create_task(client, workspace, member, "workspace")
    path = checklist_path(workspace, shared["id"])
    body = add(client, path, member, 1, "Shared step").json()
    step = body["steps"][0]["id"]
    version = body["task"]["version"]

    def writes(headers, version):
        return [
            add(client, path, headers, version, "New"),
            client.patch(
                f"{path}/{step}", headers=headers, json={"expected_version": version, "text": "X"}
            ),
            client.post(
                f"{path}/{step}/check",
                headers=headers,
                json={"expected_version": version, "done": True},
            ),
            client.post(
                f"{path}/{step}/delete", headers=headers, json={"expected_version": version}
            ),
        ]

    assert client.get(path, headers=observer).status_code == 200
    assert [r.status_code for r in writes(observer, version)] == [403, 403, 403, 403]
    assert [r.status_code for r in writes(read_only, version)] == [403, 403, 403, 403]
    assert client.get(path, headers=outsider).status_code == 403
    assert [r.status_code for r in writes(outsider, version)] == [403, 403, 403, 403]
    # A non-creator member or owner may check, but not add, rename or delete.
    add_r, rename_r, check_r, delete_r = writes(owner, version)
    assert (add_r.status_code, rename_r.status_code, delete_r.status_code) == (403, 403, 403)
    assert check_r.status_code == 200
    assert check_r.json()["task"]["checklist_done"] == 1

    private = create_task(client, workspace, member)
    private_path = checklist_path(workspace, private["id"])
    assert client.get(private_path, headers=owner).status_code == 404
    assert add(client, private_path, owner, 1, "Nope").status_code == 404
    # Another workspace's path cannot reach this task.
    foreign = checklist_path(other, shared["id"])
    assert client.get(foreign, headers=outsider).status_code == 404
    # A step from task A used under task B's path is not found.
    private_body = add(client, private_path, member, 1, "Private step").json()
    assert (
        client.post(
            f"{private_path}/{step}/check",
            headers=member,
            json={"expected_version": private_body["task"]["version"], "done": True},
        ).status_code
        == 404
    )
    # Checklists are task-only.
    commitment = create_task(client, workspace, member, kind="commitment")
    assert (
        client.get(checklist_path(workspace, commitment["id"]), headers=member).status_code == 404
    )
    assert (
        add(client, checklist_path(workspace, commitment["id"]), member, 1, "X").status_code == 404
    )
    assert client.get(path).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"expected_version": 1, "text": ""},
        {"expected_version": 1, "text": "   "},
        {"expected_version": 1, "text": "x" * 201},
        {"expected_version": 1, "text": "\x00"},
        {"expected_version": 1, "text": "a\nb"},
        {"expected_version": 1, "text": "a\N{LINE SEPARATOR}b"},
        {"expected_version": 1, "text": "a\x85b"},
        {"expected_version": 1, "text": "ok", "extra": 1},
        {"expected_version": True, "text": "ok"},
        {"expected_version": 0, "text": "ok"},
        {"text": "ok"},
    ],
)
def test_add_rejects_invalid_bodies(workspace_client, payload):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create_task(client, workspace, member)
    response = client.post(checklist_path(workspace, task["id"]), headers=member, json=payload)
    assert response.status_code == 422


def test_check_and_unicode_validation(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create_task(client, workspace, member)
    path = checklist_path(workspace, task["id"])
    body = add(client, path, member, 1, "x" * 200).json()
    assert body["steps"][0]["text"] == "x" * 200
    step = body["steps"][0]["id"]
    for payload in (
        {"expected_version": 2, "done": "true"},
        {"expected_version": 2, "done": 1},
        {"expected_version": 2},
        {"expected_version": 2, "done": True, "text": "x"},
    ):
        assert client.post(f"{path}/{step}/check", headers=member, json=payload).status_code == 422
    assert client.post(f"{path}/{step}/delete", headers=member, json={}).status_code == 422
    malformed = client.post(
        path,
        headers={**member, "Content-Type": "application/json"},
        content=rb'{"expected_version":2,"text":"\ud800"}',
    )
    assert malformed.status_code == 422
    assert malformed.json() == {"detail": "Request contains invalid Unicode."}
    assert client.get(path, headers=member).json()["task"]["version"] == 2


def test_fifty_step_limit_and_counts_match_rows(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    task = create_task(client, workspace, member)
    path = checklist_path(workspace, task["id"])
    version = 1
    for index in range(50):
        response = add(client, path, member, version, f"Step {index + 1}")
        assert response.status_code == 201
        version = response.json()["task"]["version"]
    full = add(client, path, member, version, "Step 51")
    assert full.status_code == 409 and "at most 50" in full.json()["detail"]
    steps = client.get(path, headers=member).json()["steps"]
    for step in steps[:5]:
        response = client.post(
            f"{path}/{step['id']}/check",
            headers=member,
            json={"expected_version": version, "done": True},
        )
        version = response.json()["task"]["version"]
    version = client.post(
        f"{path}/{steps[0]['id']}/delete", headers=member, json={"expected_version": version}
    ).json()["task"]["version"]
    # After a delete there is room again; positions keep increasing.
    assert add(client, path, member, version, "Step again").status_code == 201
    with engine.connect() as connection:
        total, done = connection.execute(
            text("""SELECT count(*), count(*) FILTER (WHERE done) FROM task_checklist_steps
            WHERE work_id=:w"""),
            {"w": task["id"]},
        ).one()
        stored = connection.execute(
            text("SELECT checklist_total, checklist_done FROM work_items WHERE id=:w"),
            {"w": task["id"]},
        ).one()
    assert (total, done) == (50, 4) == tuple(stored)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("UPDATE work_items SET checklist_total=51 WHERE id=:w"), {"w": task["id"]}
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("UPDATE work_items SET checklist_done=checklist_total+1 WHERE id=:w"),
            {"w": task["id"]},
        )


def test_concurrent_adds_at_one_version_create_one_step(setup):
    service, workspace, _, _ = setup
    principal = Principal("test", "member")
    task = service.create_work(principal, workspace, Task(title="Race"))
    checklists = ChecklistService(service)
    barrier = threading.Barrier(2)
    results = []

    def run(name):
        barrier.wait()
        try:
            checklists.add(principal, workspace, task.id, AddStep(expected_version=1, text=name))
            results.append("ok")
        except Exception as exc:  # noqa: BLE001
            results.append(type(exc).__name__)

    threads = [threading.Thread(target=run, args=(name,)) for name in ("A", "B")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["VersionConflict", "ok"]
    checklist = checklists.get(principal, workspace, task.id)
    assert len(checklist.steps) == 1 and checklist.task.version == 2


@pytest.mark.parametrize("final", ["completed", "canceled"])
def test_finished_tasks_reject_checklist_writes(workspace_client, final):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create_task(client, workspace, member)
    path = checklist_path(workspace, task["id"])
    body = add(client, path, member, 1, "Last step").json()
    step, version = body["steps"][0]["id"], body["task"]["version"]
    transitions = f"/api/v2/workspaces/{workspace}/work/{task['id']}/transitions"
    targets = ["active", "completed"] if final == "completed" else ["canceled"]
    for target in targets:
        version = client.post(
            transitions, headers=member, json={"target": target, "expected_version": version}
        ).json()["version"]
    check = client.post(
        f"{path}/{step}/check", headers=member, json={"expected_version": version, "done": True}
    )
    assert check.status_code == 409
    assert add(client, path, member, version, "Late").status_code == 409
    assert client.get(path, headers=member).json()["steps"][0]["done"] is False


def test_share_preview_lists_steps_and_checklist_change_makes_share_stale(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create_task(client, workspace, member)
    base = f"/api/v2/workspaces/{workspace}/work/{task['id']}"
    path = checklist_path(workspace, task["id"])
    add(client, path, member, 1, "First")
    add(client, path, member, 2, "Second")
    preview = client.get(base + "/share-preview", headers=member).json()
    assert preview["checklist"] == ["First", "Second"]
    reviewed = preview["item"]["version"]
    assert add(client, path, member, reviewed, "Added after review").status_code == 201
    stale = client.post(base + "/share", headers=member, json={"expected_version": reviewed})
    assert stale.status_code == 409
    fresh = client.get(base + "/share-preview", headers=member).json()
    assert fresh["checklist"] == ["First", "Second", "Added after review"]
    shared = client.post(
        base + "/share", headers=member, json={"expected_version": fresh["item"]["version"]}
    )
    assert shared.status_code == 200
    assert shared.json()["checklist_total"] == 3


def test_checklist_write_rolls_back_if_history_cannot_be_written(setup):
    service, workspace, _, _ = setup
    principal = Principal("test", "member")
    task = service.create_work(principal, workspace, Task(title="Draft"))
    with service.engine.begin() as connection:
        connection.execute(
            text("""CREATE FUNCTION fail_checklist_audit() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'injected checklist audit failure'; END; $$""")
        )
        connection.execute(
            text("""CREATE TRIGGER fail_checklist BEFORE INSERT ON audit_events
            FOR EACH ROW WHEN (NEW.operation = 'checklist_changed')
            EXECUTE FUNCTION fail_checklist_audit()""")
        )
    checklists = ChecklistService(service)
    with pytest.raises(DBAPIError, match="injected checklist audit failure"):
        checklists.add(principal, workspace, task.id, AddStep(expected_version=1, text="Step"))
    assert service.get_work(principal, workspace, task.id) == task
    with service.engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM task_checklist_steps")).scalar() == 0


def test_checklist_migration_refuses_lossy_downgrade_and_round_trips(setup, pg):
    service, workspace, _, _ = setup
    engine, config = pg
    principal = Principal("test", "member")
    task = service.create_work(principal, workspace, Task(title="Draft"))
    ChecklistService(service).add(
        principal, workspace, task.id, AddStep(expected_version=1, text="Keep me")
    )
    with pytest.raises(DBAPIError), engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0016_auth_retention")
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
        )
        assert connection.execute(text("SELECT count(*) FROM task_checklist_steps")).scalar() == 1


def test_checklist_history_alone_blocks_downgrade(setup, pg):
    """With every step deleted, the checklist_changed history still blocks a downgrade."""
    service, workspace, _, _ = setup
    engine, config = pg
    principal = Principal("test", "member")
    task = service.create_work(principal, workspace, Task(title="Draft"))
    checklists = ChecklistService(service)
    added = checklists.add(principal, workspace, task.id, AddStep(expected_version=1, text="Gone"))
    checklists.delete(
        principal, workspace, task.id, added.steps[0].id, DeleteStep(expected_version=2)
    )
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM task_checklist_steps")).scalar() == 0
    with (
        pytest.raises(DBAPIError, match="checklists or their history"),
        engine.begin() as connection,
    ):
        config.attributes["connection"] = connection
        command.downgrade(config, "0016_auth_retention")
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
        )
        operations = (
            connection.execute(
                text("SELECT operation FROM audit_events WHERE work_id=:w ORDER BY version"),
                {"w": task.id},
            )
            .scalars()
            .all()
        )
    assert operations == ["created", "checklist_changed", "checklist_changed"]


def test_checklist_migration_round_trips_when_empty(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0016_auth_retention")
        assert (
            connection.execute(text("SELECT to_regclass('task_checklist_steps')")).scalar() is None
        )
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT count(*) FROM task_checklist_steps")).scalar() == 0
