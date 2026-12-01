"""Recurring tasks: date arithmetic, rules, completion copies, duplicates, data rights, migration."""

import threading
from datetime import date

import pytest
from alembic import command
from flowpilot_api.access import Visibility
from flowpilot_api.checklists import AddStep, ChecklistService
from flowpilot_api.recurrence import next_due
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work import Task, TaskRepeat
from flowpilot_api.work_service import Principal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_my_data import _workspace_rows

postgres = pytest.mark.postgres


# Pure date arithmetic -------------------------------------------------------


@pytest.mark.parametrize(
    ("due", "unit", "interval", "anchor", "expected"),
    [
        (date(2026, 3, 10), "daily", 1, None, date(2026, 3, 11)),
        (date(2026, 12, 31), "daily", 1, None, date(2027, 1, 1)),
        (date(2026, 3, 10), "weekly", 1, None, date(2026, 3, 17)),
        (date(2026, 3, 10), "weekly", 2, None, date(2026, 3, 24)),
        (date(2026, 1, 1), "daily", 99, None, date(2026, 4, 10)),
        (date(2026, 12, 15), "monthly", 1, 15, date(2027, 1, 15)),
        (date(2027, 1, 31), "monthly", 1, 31, date(2027, 2, 28)),
        (date(2027, 2, 28), "monthly", 1, 31, date(2027, 3, 31)),
        (date(2028, 1, 31), "monthly", 1, 31, date(2028, 2, 29)),
        (date(2028, 2, 29), "monthly", 1, 31, date(2028, 3, 31)),
        (date(2026, 1, 31), "monthly", 99, 31, date(2034, 4, 30)),
        (date(9999, 12, 31), "daily", 1, None, None),
        (date(9999, 12, 30), "weekly", 1, None, None),
        (date(9999, 12, 1), "monthly", 1, 1, None),
    ],
)
def test_next_due(due, unit, interval, anchor, expected):
    assert next_due(due, unit, interval, anchor) == expected


def test_monthly_leap_day_anchor_over_years():
    due = date(2028, 2, 29)
    for _ in range(12):
        due = next_due(due, "monthly", 1, 29)
    assert due == date(2029, 2, 28)
    for _ in range(36):
        due = next_due(due, "monthly", 1, 29)
    assert due == date(2032, 2, 29)


def test_unknown_unit_is_rejected():
    with pytest.raises(ValueError, match="Unknown repeat unit"):
        next_due(date(2026, 1, 1), "yearly", 1, None)


# API helpers ----------------------------------------------------------------


def auth(sign, subject, scope="flowpilot:read flowpilot:write"):
    return {"Authorization": "Bearer " + sign(subject, overrides={"scope": scope})}


def create(client, workspace, headers, *, due="2027-01-31", repeat=None, visibility="private"):
    body = {"item": {"kind": "task", "title": "Water plants", "due_date": due}}
    body["visibility"] = visibility
    if repeat is not None:
        body["repeat"] = repeat
    response = client.post(f"/api/v2/workspaces/{workspace}/work", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def edit(client, workspace, headers, task, **details):
    body = {
        "title": task["data"]["title"],
        "description": task["data"]["description"],
        "due_date": task["data"]["due_date"],
        **details,
    }
    return client.patch(
        f"/api/v2/workspaces/{workspace}/work/{task['id']}/task-details",
        headers=headers,
        json={"expected_version": task["version"], "details": body},
    )


def move(client, workspace, headers, task, target, version=None):
    return client.post(
        f"/api/v2/workspaces/{workspace}/work/{task['id']}/transitions",
        headers=headers,
        json={
            "target": target,
            "expected_version": task["version"] if version is None else version,
        },
    )


def complete(client, workspace, headers, task):
    started = move(client, workspace, headers, task, "active")
    assert started.status_code == 200, started.text
    done = move(client, workspace, headers, started.json(), "completed")
    assert done.status_code == 200, done.text
    return done.json()


def successors(engine, task_id):
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT count(*) FROM work_items WHERE recurrence_previous_id=:id"),
            {"id": task_id},
        ).scalar_one()


MONTHLY = {"unit": "monthly", "interval": 1}


# Setting rules --------------------------------------------------------------


@postgres
def test_set_and_stop_rules_on_create_and_edit(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, repeat={"unit": "weekly", "interval": 2})
    assert task["repeat"] == {"unit": "weekly", "interval": 2}
    assert "recurrence_previous_id" not in task and "repeat_day" not in task
    plain = create(client, workspace, member)
    assert plain["repeat"] is None
    # The interval defaults to 1.
    assert create(client, workspace, member, repeat={"unit": "daily"})["repeat"] == {
        "unit": "daily",
        "interval": 1,
    }

    set_rule = edit(client, workspace, member, plain, repeat=MONTHLY)
    assert set_rule.status_code == 200 and set_rule.json()["repeat"] == MONTHLY
    assert set_rule.json()["version"] == 2
    # Omitting repeat keeps it; a no-op edit keeps the version.
    same = edit(client, workspace, member, set_rule.json())
    assert same.status_code == 200 and same.json()["version"] == 2
    same = edit(client, workspace, member, set_rule.json(), repeat=MONTHLY)
    assert same.json()["version"] == 2
    stopped = edit(client, workspace, member, set_rule.json(), repeat=None)
    assert stopped.status_code == 200 and stopped.json()["repeat"] is None
    history = client.get(
        f"/api/v2/workspaces/{workspace}/work/{plain['id']}/history", headers=member
    ).json()
    assert [event["operation"] for event in history] == [
        "created",
        "details_changed",
        "details_changed",
    ]


@postgres
def test_repeat_requires_a_due_date(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    path = f"/api/v2/workspaces/{workspace}/work"
    no_due = client.post(
        path, headers=member, json={"item": {"kind": "task", "title": "X"}, "repeat": MONTHLY}
    )
    assert no_due.status_code == 422
    assert no_due.json() == {"detail": "A repeating task needs a due date"}
    commitment = client.post(
        path,
        headers=member,
        json={
            "item": {"kind": "commitment", "title": "X", "due_date": "2027-01-01"},
            "repeat": MONTHLY,
        },
    )
    assert commitment.status_code == 422
    task = create(client, workspace, member, repeat=MONTHLY)
    # Clearing the due date while repeating is refused; clearing both works.
    cleared = edit(client, workspace, member, task, due_date=None)
    assert cleared.status_code == 422
    assert edit(client, workspace, member, task, due_date=None, repeat=MONTHLY).status_code == 422
    both = edit(client, workspace, member, task, due_date=None, repeat=None)
    assert both.status_code == 200
    assert both.json()["repeat"] is None and both.json()["data"]["due_date"] is None
    assert edit(client, workspace, member, both.json(), repeat=MONTHLY).status_code == 422


@postgres
@pytest.mark.parametrize(
    "repeat",
    [
        {"unit": "yearly", "interval": 1},
        {"unit": "daily", "interval": 0},
        {"unit": "daily", "interval": 100},
        {"unit": "daily", "interval": "2"},
        {"unit": "daily", "interval": 1.0},
        {"unit": "daily", "interval": True},
        {"unit": "daily", "interval": 1, "day": 3},
        {"interval": 1},
        "weekly",
    ],
)
def test_invalid_rules_are_rejected(workspace_client, repeat):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    response = client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=member,
        json={"item": {"kind": "task", "title": "X", "due_date": "2027-01-01"}, "repeat": repeat},
    )
    assert response.status_code == 422
    task = create(client, workspace, member)
    assert edit(client, workspace, member, task, repeat=repeat).status_code == 422


@postgres
def test_only_the_creator_changes_rules(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, visibility="workspace")
    for subject in ("owner", "observer"):
        assert edit(client, workspace, auth(sign, subject), task, repeat=MONTHLY).status_code == 403
    read_only = auth(sign, "member", "flowpilot:read")
    assert edit(client, workspace, read_only, task, repeat=MONTHLY).status_code == 403
    assert edit(client, workspace, auth(sign, "outsider"), task, repeat=MONTHLY).status_code == 403


@postgres
@pytest.mark.parametrize("final", ["completed", "canceled"])
def test_finished_tasks_cannot_start_repeating_but_can_stop(workspace_client, final):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    plain = create(client, workspace, member)
    if final == "completed":
        finished = complete(client, workspace, member, plain)
    else:
        finished = move(client, workspace, member, plain, "canceled").json()
    assert edit(client, workspace, member, finished, repeat=MONTHLY).status_code == 409
    repeating = create(client, workspace, member, repeat={"unit": "daily", "interval": 1})
    if final == "completed":
        finished = complete(client, workspace, member, repeating)
    else:
        finished = move(client, workspace, member, repeating, "canceled").json()
    changed = edit(client, workspace, member, finished, repeat={"unit": "daily", "interval": 2})
    assert changed.status_code == 409
    # Editing other fields keeps the unchanged rule; stopping it is always allowed.
    renamed = edit(client, workspace, member, finished, title="Renamed")
    assert renamed.status_code == 200 and renamed.json()["repeat"]["interval"] == 1
    stopped = edit(client, workspace, member, renamed.json(), repeat=None)
    assert stopped.status_code == 200 and stopped.json()["repeat"] is None


# Completion -----------------------------------------------------------------


@postgres
def test_completion_creates_one_reset_copy(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    engine = setup[0].engine
    member, owner = auth(sign, "member"), auth(sign, "owner")
    project = client.post(
        f"/api/v2/workspaces/{workspace}/projects", headers=member, json={"name": "Home"}
    ).json()
    created = client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=member,
        json={
            "item": {
                "kind": "task",
                "title": "Pay rent",
                "description": "Synthetic landlord",
                "due_date": "2027-01-31",
            },
            "visibility": "workspace",
            "project_id": project["id"],
            "priority": "high",
            "repeat": MONTHLY,
        },
    ).json()
    checklist = f"/api/v2/workspaces/{workspace}/work/{created['id']}/checklist"
    version = created["version"]
    for name in ("Check balance", "Transfer"):
        version = client.post(
            checklist, headers=member, json={"expected_version": version, "text": name}
        ).json()["task"]["version"]
    first = client.get(checklist, headers=member).json()["steps"][0]["id"]
    version = client.post(
        f"{checklist}/{first}/check",
        headers=member,
        json={"expected_version": version, "done": True},
    ).json()["task"]["version"]
    source = client.post(
        f"/api/v2/workspaces/{workspace}/sources",
        headers=member,
        json={"reference": "ref", "summary": "Synthetic summary", "excerpt": "Synthetic excerpt"},
    ).json()["id"]
    linked = client.post(
        f"/api/v2/workspaces/{workspace}/work/{created['id']}/evidence",
        headers=member,
        json={"source_id": source, "visibility": "summary_shared", "expected_version": version},
    ).json()
    started = move(client, workspace, member, linked, "active").json()
    assert started["next_occurrence"] is None
    # Another member completes it: the copy keeps the original creator and owner.
    response = move(client, workspace, owner, started, "completed")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data"]["status"] == "completed"
    nxt = body["next_occurrence"]
    assert nxt["data"] == {
        "kind": "task",
        "title": "Pay rent",
        "description": "Synthetic landlord",
        "due_date": "2027-02-28",
        "status": "open",
    }
    assert (nxt["creator_id"], nxt["owner_id"]) == (str(users["member"]),) * 2
    assert nxt["visibility"] == "workspace"
    assert (nxt["project_id"], nxt["priority"], nxt["repeat"]) == (project["id"], "high", MONTHLY)
    assert (nxt["checklist_total"], nxt["checklist_done"], nxt["version"]) == (2, 0, 1)
    assert "next_occurrence" not in nxt
    base = f"/api/v2/workspaces/{workspace}/work/{nxt['id']}"
    assert client.get(base, headers=member).json() == nxt
    steps = client.get(base + "/checklist", headers=member).json()["steps"]
    assert [(step["text"], step["done"]) for step in steps] == [
        ("Check balance", False),
        ("Transfer", False),
    ]
    # The old steps keep their state and identity.
    old_steps = client.get(checklist, headers=member).json()["steps"]
    assert old_steps[0]["done"] is True
    assert {step["id"] for step in steps}.isdisjoint(step["id"] for step in old_steps)
    assert client.get(base + "/evidence", headers=member).json() == []
    history = client.get(base + "/history", headers=member).json()
    assert [(event["operation"], event["actor_id"], event["version"]) for event in history] == [
        ("created", str(users["owner"]), 1)
    ]
    assert successors(engine, created["id"]) == 1
    # The response does not expose the series link or anchor.
    assert "recurrence_previous_id" not in response.text and "repeat_day" not in response.text


@postgres
def test_private_next_occurrence_stays_private(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, repeat={"unit": "weekly", "interval": 1})
    nxt = complete(client, workspace, member, task)["next_occurrence"]
    assert nxt["visibility"] == "private" and nxt["data"]["due_date"] == "2027-02-07"
    assert nxt["checklist_total"] == 0
    hidden = client.get(
        f"/api/v2/workspaces/{workspace}/work/{nxt['id']}", headers=auth(sign, "owner")
    )
    assert hidden.status_code == 404


@postgres
def test_monthly_anchor_survives_title_edits(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, due="2027-01-31", repeat=MONTHLY)
    february = complete(client, workspace, member, task)["next_occurrence"]
    assert february["data"]["due_date"] == "2027-02-28"
    renamed = edit(client, workspace, member, february, title="Water all plants").json()
    march = complete(client, workspace, member, renamed)["next_occurrence"]
    assert march["data"]["due_date"] == "2027-03-31"
    assert march["data"]["title"] == "Water all plants"
    # Changing the due date moves the anchor to the new day.
    moved = edit(client, workspace, member, march, due_date="2027-04-15").json()
    assert complete(client, workspace, member, moved)["next_occurrence"]["data"]["due_date"] == (
        "2027-05-15"
    )


@postgres
def test_monthly_anchor_survives_an_interval_change(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, due="2027-01-31", repeat=MONTHLY)
    february = complete(client, workspace, member, task)["next_occurrence"]
    assert february["data"]["due_date"] == "2027-02-28"
    every_two = edit(
        client, workspace, member, february, repeat={"unit": "monthly", "interval": 2}
    ).json()
    april = complete(client, workspace, member, every_two)["next_occurrence"]
    assert april["data"]["due_date"] == "2027-04-30"


@postgres
def test_nothing_is_created_on_cancel_plain_tasks_or_overflow(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    repeating = create(client, workspace, member, repeat=MONTHLY)
    canceled = move(client, workspace, member, repeating, "canceled")
    assert canceled.status_code == 200 and canceled.json()["next_occurrence"] is None
    assert successors(engine, repeating["id"]) == 0
    plain = create(client, workspace, member)
    assert complete(client, workspace, member, plain)["next_occurrence"] is None
    last = create(client, workspace, member, due="9999-12-31", repeat={"unit": "daily"})
    done = complete(client, workspace, member, last)
    assert done["data"]["status"] == "completed" and done["next_occurrence"] is None
    assert successors(engine, last["id"]) == 0


# Duplicates -----------------------------------------------------------------


@postgres
def test_resubmitted_completion_creates_one_successor(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    task = create(client, workspace, member, repeat=MONTHLY)
    started = move(client, workspace, member, task, "active").json()
    assert move(client, workspace, member, started, "completed").status_code == 200
    again = move(client, workspace, member, started, "completed")
    assert again.status_code == 409
    current = client.get(f"/api/v2/workspaces/{workspace}/work/{task['id']}", headers=member).json()
    assert move(client, workspace, member, current, "completed").status_code == 409
    assert successors(engine, task["id"]) == 1


@postgres
def test_concurrent_completions_create_one_successor(setup):
    service, workspace, _, users = setup
    member = Principal("test", "member")
    owner = Principal("test", "owner")
    task = service.create_work(
        member,
        workspace,
        Task(title="Race", due_date=date(2027, 1, 31)),
        repeat=TaskRepeat(unit="monthly"),
        visibility=Visibility.WORKSPACE,
    )
    service.transition(member, workspace, task.id, target="active", expected_version=1)
    barrier = threading.Barrier(2)
    results = []

    def run(principal):
        barrier.wait()
        try:
            result = service.change_status(
                principal, workspace, task.id, target="completed", expected_version=2
            )
            results.append(result.next_occurrence is not None)
        except Exception as exc:  # noqa: BLE001
            results.append(type(exc).__name__)

    threads = [threading.Thread(target=run, args=(who,)) for who in (member, owner)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results, key=str) == [True, "VersionConflict"]
    with service.engine.connect() as connection:
        rows = connection.execute(
            text("""SELECT count(*) FROM work_items
            WHERE workspace_id=:w AND recurrence_previous_id=:id"""),
            {"w": workspace, "id": task.id},
        ).scalar_one()
        created = connection.execute(
            text("""SELECT count(*) FROM audit_events a JOIN work_items w ON w.id=a.work_id
            WHERE w.recurrence_previous_id=:id AND a.operation='created'"""),
            {"id": task.id},
        ).scalar_one()
    assert (rows, created) == (1, 1)


@postgres
def test_unique_predecessor_link_is_the_backstop(setup):
    service, workspace, _, _ = setup
    member = Principal("test", "member")
    task = service.create_work(
        member,
        workspace,
        Task(title="Once", due_date=date(2027, 1, 1)),
        repeat=TaskRepeat(unit="daily"),
    )
    service.transition(member, workspace, task.id, target="active", expected_version=1)
    service.change_status(member, workspace, task.id, target="completed", expected_version=2)
    insert = text("""INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
        status, due_date, recurrence_previous_id)
        SELECT gen_random_uuid(), workspace_id, creator_id, owner_id, 'task', 'Duplicate', 'open',
            due_date, id FROM work_items WHERE id=:id""")
    with pytest.raises(IntegrityError), service.engine.begin() as connection:
        connection.execute(insert, {"id": task.id})
    assert successors(service.engine, task.id) == 1


@postgres
def test_successor_conflict_rolls_back_the_completion(setup):
    """If the backstop fires, the completion itself is rolled back too."""
    service, workspace, _, _ = setup
    member = Principal("test", "member")
    task = service.create_work(
        member,
        workspace,
        Task(title="Once", due_date=date(2027, 1, 1)),
        repeat=TaskRepeat(unit="daily"),
    )
    started = service.transition(member, workspace, task.id, target="active", expected_version=1)
    with service.engine.begin() as connection:
        # Simulate a successor written by a path that skipped the lock.
        connection.execute(
            text("""INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
            status, due_date, recurrence_previous_id)
            SELECT gen_random_uuid(), workspace_id, creator_id, owner_id, 'task', 'Stray', 'open',
                due_date, id FROM work_items WHERE id=:id"""),
            {"id": task.id},
        )
    with pytest.raises(IntegrityError):
        service.change_status(member, workspace, task.id, target="completed", expected_version=2)
    assert service.get_work(member, workspace, task.id) == started
    assert [event["operation"] for event in service.history(member, workspace, task.id)] == [
        "created",
        "status_changed",
    ]


@postgres
def test_successor_conflict_maps_to_409(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, repeat={"unit": "daily"})
    started = move(client, workspace, member, task, "active").json()
    with setup[0].engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
            status, due_date, recurrence_previous_id)
            SELECT gen_random_uuid(), workspace_id, creator_id, owner_id, 'task', 'Stray', 'open',
                due_date, id FROM work_items WHERE id=:id"""),
            {"id": task["id"]},
        )
    response = move(client, workspace, member, started, "completed")
    assert response.status_code == 409
    current = client.get(f"/api/v2/workspaces/{workspace}/work/{task['id']}", headers=member)
    assert current.json()["data"]["status"] == "active"


@postgres
def test_database_rejects_inconsistent_rules(setup):
    service, workspace, _, _ = setup
    member = Principal("test", "member")
    task = service.create_work(
        member,
        workspace,
        Task(title="Rule", due_date=date(2027, 1, 31)),
        repeat=TaskRepeat(unit="monthly"),
    )
    for sql in (
        "UPDATE work_items SET due_date=NULL WHERE id=:id",
        "UPDATE work_items SET repeat_day=NULL WHERE id=:id",
        "UPDATE work_items SET repeat_interval=100 WHERE id=:id",
        "UPDATE work_items SET repeat_unit='yearly' WHERE id=:id",
        "UPDATE work_items SET repeat_unit='daily' WHERE id=:id",
        "UPDATE work_items SET repeat_unit=NULL WHERE id=:id",
        "UPDATE work_items SET repeat_interval=NULL WHERE id=:id",
        "UPDATE work_items SET kind='commitment', status='detected' WHERE id=:id",
    ):
        with pytest.raises(IntegrityError), service.engine.begin() as connection:
            connection.execute(text(sql), {"id": task.id})


# Sharing --------------------------------------------------------------------


@postgres
def test_share_preview_shows_rule_and_rule_change_makes_share_stale(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member, repeat={"unit": "weekly", "interval": 2})
    base = f"/api/v2/workspaces/{workspace}/work/{task['id']}"
    preview = client.get(base + "/share-preview", headers=member).json()
    assert preview["item"]["repeat"] == {"unit": "weekly", "interval": 2}
    reviewed = preview["item"]["version"]
    changed = edit(client, workspace, member, preview["item"], repeat={"unit": "daily"})
    assert changed.status_code == 200
    stale = client.post(base + "/share", headers=member, json={"expected_version": reviewed})
    assert stale.status_code == 409


# Data rights ----------------------------------------------------------------


@postgres
def test_leave_deletes_a_private_series_and_keeps_shared_occurrences(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    private = create(client, workspace, member, repeat={"unit": "daily"})
    client.post(
        f"/api/v2/workspaces/{workspace}/work/{private['id']}/checklist",
        headers=member,
        json={"expected_version": 1, "text": "Private step"},
    )
    private = client.get(
        f"/api/v2/workspaces/{workspace}/work/{private['id']}", headers=member
    ).json()
    private_next = complete(client, workspace, member, private)["next_occurrence"]
    shared = create(client, workspace, member, repeat={"unit": "daily"}, visibility="workspace")
    shared_next = complete(client, workspace, member, shared)["next_occurrence"]
    left = client.post(
        f"/api/v2/workspaces/{workspace}/leave", json={"expected_version": 1}, headers=member
    )
    assert left.status_code == 200, left.text
    with engine.connect() as connection:
        remaining = set(
            connection.execute(
                text("SELECT id::text FROM work_items WHERE creator_id=:u"), {"u": users["member"]}
            ).scalars()
        )
        steps = connection.execute(
            text("SELECT count(*) FROM task_checklist_steps WHERE work_id IN (:a, :b)"),
            {"a": private["id"], "b": private_next["id"]},
        ).scalar_one()
    assert remaining == {shared["id"], shared_next["id"]}
    assert steps == 0
    # The departed creator's shared series continues when someone else completes it.
    owner = auth(sign, "owner")
    later = complete(client, workspace, owner, shared_next)["next_occurrence"]
    assert later["creator_id"] == str(users["member"])


@postgres
def test_workspace_delete_removes_series(workspace_client, setup):
    client, _, other, _, sign = workspace_client
    engine = setup[0].engine
    outsider = auth(sign, "outsider")
    task = create(client, other, outsider, repeat=MONTHLY)
    client.post(
        f"/api/v2/workspaces/{other}/work/{task['id']}/checklist",
        headers=outsider,
        json={"expected_version": 1, "text": "Step"},
    )
    task = client.get(f"/api/v2/workspaces/{other}/work/{task['id']}", headers=outsider).json()
    complete(client, other, outsider, task)
    assert _workspace_rows(engine, other)["work_items"] == 2
    deleted = client.post(
        f"/api/v2/workspaces/{other}/delete",
        json={"expected_version": 1, "confirm_name": "Synthetic B"},
        headers=outsider,
    )
    assert deleted.status_code == 204, deleted.text
    assert set(_workspace_rows(engine, other).values()) == {0}


# Migration ------------------------------------------------------------------


@postgres
@pytest.mark.parametrize("series_only", [False, True])
def test_migration_refuses_lossy_downgrade(setup, pg, series_only):
    service, workspace, _, _ = setup
    engine, config = pg
    member = Principal("test", "member")
    task = service.create_work(
        member,
        workspace,
        Task(title="Keep", due_date=date(2027, 1, 1)),
        repeat=TaskRepeat(unit="daily"),
    )
    if series_only:
        service.transition(member, workspace, task.id, target="active", expected_version=1)
        service.change_status(member, workspace, task.id, target="completed", expected_version=2)
        with engine.begin() as connection:
            connection.execute(text("UPDATE work_items SET repeat_unit=NULL, repeat_interval=NULL"))
    with (
        pytest.raises(DBAPIError, match="repeating tasks or their series"),
        engine.begin() as connection,
    ):
        config.attributes["connection"] = connection
        command.downgrade(config, "0017_task_checklists")
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
            == "0018_task_recurrence"
        )


@postgres
def test_migration_round_trips_when_empty(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0017_task_checklists")
        columns = connection.execute(
            text("""SELECT count(*) FROM information_schema.columns WHERE table_name='work_items'
            AND table_schema=current_schema() AND column_name LIKE 'repeat%'""")
        ).scalar_one()
        assert columns == 0
        command.upgrade(config, "head")
        assert (
            connection.execute(text("SELECT to_regclass('uq_work_items_next_occurrence')")).scalar()
            is not None
        )


@postgres
def test_checklist_service_works_on_a_next_occurrence(setup):
    """The copied counts satisfy the 0017 CHECK, so later checklist writes still work."""
    service, workspace, _, _ = setup
    member = Principal("test", "member")
    task = service.create_work(
        member,
        workspace,
        Task(title="Steps", due_date=date(2027, 1, 1)),
        repeat=TaskRepeat(unit="daily"),
    )
    checklists = ChecklistService(service)
    checklists.add(member, workspace, task.id, AddStep(expected_version=1, text="One"))
    service.transition(member, workspace, task.id, target="active", expected_version=2)
    nxt = service.change_status(
        member, workspace, task.id, target="completed", expected_version=3
    ).next_occurrence
    assert nxt is not None and (nxt.checklist_total, nxt.checklist_done) == (1, 0)
    added = checklists.add(member, workspace, nxt.id, AddStep(expected_version=1, text="Two"))
    assert [step.text for step in added.steps] == ["One", "Two"]
    assert (added.task.checklist_total, added.task.version) == (2, 2)
