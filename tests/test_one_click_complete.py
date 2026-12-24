"""Completing a task straight from open (0142): the same rules as completing an active one."""

import threading
from datetime import date

import pytest
from flowpilot_api.access import Visibility
from flowpilot_api.repository import InvalidTransition
from flowpilot_api.work import (
    TASK_TRANSITIONS,
    Commitment,
    Task,
    TaskRepeat,
    can_change_work_status,
)
from flowpilot_api.work_service import Principal
from test_task_recurrence import MONTHLY, auth, create, move, successors
from test_task_reopen import history

postgres = pytest.mark.postgres


def changes(client, workspace, headers, task_id):
    """The history as (operation, from, to, version)."""
    return [
        (event["operation"], event["from_status"], event["to_status"], event["version"])
        for event in history(client, workspace, headers, task_id)
    ]


def read(client, workspace, headers, task_id):
    response = client.get(f"/api/v2/workspaces/{workspace}/work/{task_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# Pure rules -------------------------------------------------------------------


def test_the_whole_task_move_table():
    # Blocked work must be resumed first, so a blocked task keeps its meaning.
    assert TASK_TRANSITIONS == {
        "open": ("active", "completed", "canceled"),
        "active": ("completed", "blocked", "canceled"),
        "blocked": ("active", "canceled"),
        "completed": ("open",),
        "canceled": ("open",),
    }
    for status, targets in TASK_TRANSITIONS.items():
        task = Task(title="Synthetic", status=status)
        for target in ("open", "active", "blocked", "completed", "canceled", "scheduled", ""):
            assert can_change_work_status(task, target) is (target in targets)


@pytest.mark.parametrize("status", ["detected", "confirmed", "blocked", "disputed"])
def test_commitments_still_complete_only_from_active(status):
    assert not can_change_work_status(Commitment(title="Synthetic", status=status), "completed")
    assert can_change_work_status(Commitment(title="Synthetic", status="active"), "completed")


# Completing over HTTP ---------------------------------------------------------


@postgres
def test_open_task_completes_once_with_one_history_event(workspace_client):
    client, workspace, _, users, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member)
    done = move(client, workspace, member, task, "completed")
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["data"]["status"], body["version"]) == ("completed", task["version"] + 1)
    assert body["next_occurrence"] is None
    # The history says what happened. It never invents an active step.
    expected = [("created", None, "open", 1), ("status_changed", "open", "completed", 2)]
    assert changes(client, workspace, member, task["id"]) == expected
    actors = {event["actor_id"] for event in history(client, workspace, member, task["id"])}
    assert actors == {str(users["member"])}
    # A repeated request changes nothing, with the old version or the new one.
    assert move(client, workspace, member, task, "completed").status_code == 409
    assert move(client, workspace, member, body, "completed").status_code == 409
    assert changes(client, workspace, member, task["id"]) == expected
    # Undo is the existing reopen, and the task can be completed again.
    reopened = move(client, workspace, member, body, "open").json()
    assert (reopened["data"]["status"], reopened["version"]) == ("open", 3)
    again = move(client, workspace, member, reopened, "completed")
    assert again.status_code == 200 and again.json()["version"] == 4


@postgres
def test_completing_an_open_task_checks_the_version(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member)
    for version in (task["version"] + 1, 99):
        assert move(client, workspace, member, task, "completed", version).status_code == 409
    assert read(client, workspace, member, task["id"]) == task


@postgres
def test_who_may_complete_an_open_task(workspace_client):
    client, workspace, other, _, sign = workspace_client
    member, owner = auth(sign, "member"), auth(sign, "owner")
    shared = create(client, workspace, owner, visibility="workspace")
    private = create(client, workspace, owner)
    read_only = auth(sign, "member", "flowpilot:read")
    assert move(client, workspace, auth(sign, "observer"), shared, "completed").status_code == 403
    assert move(client, workspace, read_only, shared, "completed").status_code == 403
    assert move(client, workspace, auth(sign, "outsider"), shared, "completed").status_code in (
        403,
        404,
    )
    assert move(client, workspace, member, private, "completed").status_code == 404
    # The right task under another workspace is not found either.
    assert move(client, other, owner, shared, "completed").status_code in (403, 404)
    assert read(client, workspace, owner, shared["id"]) == shared
    assert read(client, workspace, owner, private["id"]) == private
    # A member may complete the creator's shared task, as from active.
    done = move(client, workspace, member, shared, "completed")
    assert done.status_code == 200 and done.json()["data"]["status"] == "completed"


@postgres
def test_blocked_task_must_be_resumed_before_completing(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member)
    started = move(client, workspace, member, task, "active").json()
    blocked = move(client, workspace, member, started, "blocked").json()
    assert move(client, workspace, member, blocked, "completed").status_code == 409
    assert read(client, workspace, member, task["id"])["data"]["status"] == "blocked"
    resumed = move(client, workspace, member, blocked, "active").json()
    assert move(client, workspace, member, resumed, "completed").status_code == 200


@postgres
def test_open_task_leaves_the_unfinished_lists_and_enters_the_completed_one(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    base = f"/api/v2/workspaces/{workspace}"
    today = "2030-09-30"
    task = create(client, workspace, member, due=today)
    checklist = f"{base}/work/{task['id']}/checklist"
    added = client.post(checklist, headers=member, json={"expected_version": 1, "text": "Step"})
    task = added.json()["task"]

    def listed():
        def ids(path, key="items"):
            response = client.get(base + path, headers=member)
            assert response.status_code == 200, response.text
            return {item["id"] for item in response.json()[key]}

        return [
            task["id"] in found
            for found in (
                ids("/work-due"),
                ids("/work-due-page"),
                ids("/work-page?task_status=unfinished_work"),
                ids("/work-page/sorted?sort=due&task_status=unfinished"),
                ids("/reminders?local_date=" + today, "tasks"),
                ids("/work-page?task_status=completed"),
            )
        ]

    assert listed() == [True] * 5 + [False]
    done = move(client, workspace, member, task, "completed").json()
    assert listed() == [False] * 5 + [True]
    # Unfinished steps stay as they were, and a finished checklist is read-only.
    assert (done["checklist_done"], done["checklist_total"]) == (0, 1)
    refused = client.post(
        checklist, headers=member, json={"expected_version": done["version"], "text": "Late"}
    )
    assert refused.status_code == 409


# Repeating tasks ----------------------------------------------------------------


@postgres
def test_open_repeating_task_creates_one_next_occurrence(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    task = create(client, workspace, member, repeat=MONTHLY)
    added = client.post(
        f"/api/v2/workspaces/{workspace}/work/{task['id']}/checklist",
        headers=member,
        json={"expected_version": 1, "text": "Read the meter"},
    )
    done = move(client, workspace, member, added.json()["task"], "completed").json()
    nxt = done["next_occurrence"]
    assert (nxt["data"]["status"], nxt["data"]["due_date"], nxt["version"]) == (
        "open",
        "2027-02-28",
        1,
    )
    assert nxt["repeat"] == MONTHLY and (nxt["checklist_done"], nxt["checklist_total"]) == (0, 1)
    assert changes(client, workspace, member, nxt["id"]) == [("created", None, "open", 1)]
    assert successors(engine, task["id"]) == 1
    # Reopening detaches the rule (0066), so completing again creates nothing.
    reopened = move(client, workspace, member, done, "open").json()
    assert reopened["repeat"] is None
    again = move(client, workspace, member, reopened, "completed").json()
    assert again["next_occurrence"] is None
    assert successors(engine, task["id"]) == 1
    # The series goes on from the next occurrence, also straight from open.
    following = move(client, workspace, member, nxt, "completed").json()["next_occurrence"]
    assert following["data"]["due_date"] == "2027-03-31"


# Concurrency --------------------------------------------------------------------


def race(service, workspace, task_id, *moves):
    """Run (principal, target) moves together on version 1 and return each outcome."""
    barrier = threading.Barrier(len(moves))
    results = []

    def run(principal, target):
        barrier.wait()
        try:
            result = service.change_status(
                principal, workspace, task_id, target=target, expected_version=1
            )
            results.append(result.data.status)
        except Exception as exc:  # noqa: BLE001
            results.append(type(exc).__name__)

    threads = [threading.Thread(target=run, args=args) for args in moves]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


@postgres
@pytest.mark.parametrize("rival", ["completed", "active", "canceled"])
def test_a_concurrent_change_wins_or_loses_as_a_whole(setup, rival):
    service, workspace, _, _ = setup
    member, owner = Principal("test", "member"), Principal("test", "owner")
    task = service.create_work(
        member,
        workspace,
        Task(title="Race", due_date=date(2027, 1, 31)),
        repeat=TaskRepeat(unit="monthly"),
        visibility=Visibility.WORKSPACE,
    )
    results = race(service, workspace, task.id, (member, "completed"), (owner, rival))
    assert len(results) == 2 and results.count("VersionConflict") == 1
    (won,) = [result for result in results if result != "VersionConflict"]
    current = service.get_work(member, workspace, task.id)
    assert (current.data.status, current.version) == (won, 2)
    assert successors(service.engine, task.id) == (1 if won == "completed" else 0)
    events = service.history(member, workspace, task.id)
    assert [event["to_status"] for event in events] == ["open", won]


@postgres
def test_a_task_still_cannot_be_created_completed(setup):
    service, workspace, _, _ = setup
    with pytest.raises(InvalidTransition):
        service.create_work(
            Principal("test", "member"), workspace, Task(title="Skip", status="completed")
        )
