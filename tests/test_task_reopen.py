"""Reopening finished tasks: moves, history, permissions, unfinished lists, series detach."""

import threading
from datetime import date

import pytest
from flowpilot_api.access import Visibility
from flowpilot_api.repository import InvalidTransition
from flowpilot_api.work import (
    TASK_TRANSITIONS,
    UNFINISHED_TASK_STATUSES,
    Commitment,
    Event,
    Task,
    TaskRepeat,
    can_change_work_status,
)
from flowpilot_api.work_service import Principal
from test_task_recurrence import MONTHLY, auth, complete, create, edit, move, successors

postgres = pytest.mark.postgres

SERIES_CONTINUED = (
    "This task already created its next occurrence. Change the repeat rule on that task."
)


# Pure rules -------------------------------------------------------------------


def test_unfinished_statuses_are_explicit():
    assert UNFINISHED_TASK_STATUSES == ("open", "active", "blocked")
    assert set(TASK_TRANSITIONS) == {"open", "active", "blocked", "completed", "canceled"}


@pytest.mark.parametrize("final", ["completed", "canceled"])
def test_finished_tasks_only_reopen_to_open(final):
    task = Task(title="Synthetic", status=final)
    assert TASK_TRANSITIONS[final] == ("open",)
    for target in ("open", "active", "blocked", "completed", "canceled"):
        assert can_change_work_status(task, target) is (target == "open")


def test_other_moves_are_unchanged():
    # Open to completed is allowed since 0142; blocked to completed is not.
    assert can_change_work_status(Task(title="Synthetic"), "completed")
    assert not can_change_work_status(Task(title="Synthetic", status="blocked"), "completed")
    assert not can_change_work_status(Task(title="Synthetic"), "open")
    assert not can_change_work_status(Task(title="Synthetic", status="active"), "open")
    assert not can_change_work_status(Task(title="Synthetic", status="blocked"), "open")
    canceled_event = Event(
        title="Synthetic",
        status="canceled",
        time_zone="UTC",
        starts_at="2027-01-01T10:00:00+00:00",
        ends_at="2027-01-01T11:00:00+00:00",
    )
    assert not can_change_work_status(canceled_event, "scheduled")
    assert not can_change_work_status(canceled_event, "open")
    assert not can_change_work_status(Commitment(title="Synthetic", status="completed"), "open")


# Reopening over HTTP ----------------------------------------------------------


def history(client, workspace, headers, task_id):
    response = client.get(f"/api/v2/workspaces/{workspace}/work/{task_id}/history", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@postgres
@pytest.mark.parametrize("final", ["completed", "canceled"])
def test_reopen_bumps_version_and_records_history(workspace_client, final):
    client, workspace, _, users, sign = workspace_client
    member = auth(sign, "member")
    task = create(client, workspace, member)
    if final == "completed":
        finished = complete(client, workspace, member, task)
    else:
        finished = move(client, workspace, member, task, "canceled").json()
    assert finished["data"]["status"] == final
    reopened = move(client, workspace, member, finished, "open")
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["data"]["status"] == "open"
    assert body["version"] == finished["version"] + 1
    assert body["next_occurrence"] is None
    events = [
        (event["operation"], event["actor_id"], event["from_status"], event["to_status"])
        for event in history(client, workspace, member, task["id"])
        if event["version"] == body["version"]
    ]
    assert set(events) == {("status_changed", str(users["member"]), final, "open")}
    # Open to open is not a move, and the finished version is stale.
    assert move(client, workspace, member, body, "open").status_code == 409
    assert move(client, workspace, member, finished, "open").status_code == 409
    assert move(client, workspace, member, body, "blocked").status_code == 409
    # The reopened task works like any open task.
    started = move(client, workspace, member, body, "active")
    assert started.status_code == 200 and started.json()["data"]["status"] == "active"


@postgres
def test_reopen_permissions(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member, owner = auth(sign, "member"), auth(sign, "owner")
    shared = complete(
        client, workspace, owner, create(client, workspace, owner, visibility="workspace")
    )
    assert move(client, workspace, auth(sign, "observer"), shared, "open").status_code == 403
    read_only = auth(sign, "member", "flowpilot:read")
    assert move(client, workspace, read_only, shared, "open").status_code == 403
    assert move(client, workspace, auth(sign, "outsider"), shared, "open").status_code in (403, 404)
    private = complete(client, workspace, owner, create(client, workspace, owner))
    assert move(client, workspace, member, private, "open").status_code == 404
    # A member may reopen the creator's shared task, like any other status change.
    reopened = move(client, workspace, member, shared, "open")
    assert reopened.status_code == 200 and reopened.json()["data"]["status"] == "open"
    assert reopened.json()["version"] == shared["version"] + 1


@postgres
def test_events_cannot_be_reopened(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    event = client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=member,
        json={
            "item": {
                "kind": "event",
                "title": "Synthetic call",
                "time_zone": "UTC",
                "starts_at": "2027-01-01T10:00:00+00:00",
                "ends_at": "2027-01-01T11:00:00+00:00",
            }
        },
    )
    assert event.status_code == 201, event.text
    canceled = move(client, workspace, member, event.json(), "canceled")
    assert canceled.status_code == 200, canceled.text
    for target in ("open", "scheduled"):
        assert move(client, workspace, member, canceled.json(), target).status_code == 409


# Finished tasks stay out of the unfinished lists -----------------------------


@postgres
def test_finished_tasks_leave_unfinished_lists_until_reopened(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    base = f"/api/v2/workspaces/{workspace}"
    today = "2030-09-30"
    task = create(client, workspace, member, due=today)
    checklist = f"{base}/work/{task['id']}/checklist"
    added = client.post(checklist, headers=member, json={"expected_version": 1, "text": "Step"})
    assert added.status_code == 201, added.text
    step = added.json()["steps"][0]["id"]
    task = added.json()["task"]

    def listed():
        due = client.get(base + "/work-due", headers=member).json()["items"]
        page = client.get(base + "/work-due-page", headers=member).json()["items"]
        reminders = client.get(base + "/reminders?local_date=" + today, headers=member).json()
        return (
            task["id"] in {item["id"] for item in due},
            task["id"] in {item["id"] for item in page},
            task["id"] in {item["id"] for item in reminders["tasks"]},
        )

    def cursor(version):
        return client.get(
            base + "/work-due-page",
            headers=member,
            params={"after": task["id"], "after_version": version},
        ).status_code

    def checklist_writes(version):
        add = client.post(
            checklist, headers=member, json={"expected_version": version, "text": "S"}
        )
        check = client.post(
            f"{checklist}/{step}/check",
            headers=member,
            json={"expected_version": version, "done": True},
        )
        return add, check

    assert listed() == (True, True, True)
    for final in ("completed", "canceled"):
        if final == "completed":
            finished = complete(client, workspace, member, task)
        else:
            finished = move(client, workspace, member, task, "canceled").json()
        assert listed() == (False, False, False)
        assert cursor(finished["version"]) == 404
        add, check = checklist_writes(finished["version"])
        assert (add.status_code, check.status_code) == (409, 409)
        reopened = move(client, workspace, member, finished, "open").json()
        assert listed() == (True, True, True)
        assert cursor(reopened["version"]) == 200
        add, check = checklist_writes(reopened["version"])
        assert add.status_code == 201, add.text
        assert check.status_code == 409  # The add bumped the version.
        checked = client.post(
            f"{checklist}/{step}/check",
            headers=member,
            json={"expected_version": add.json()["task"]["version"], "done": True},
        )
        assert checked.status_code == 200, checked.text
        task = checked.json()["task"]
        unchecked = client.post(
            f"{checklist}/{step}/check",
            headers=member,
            json={"expected_version": task["version"], "done": False},
        )
        task = unchecked.json()["task"]


# Repeating tasks ----------------------------------------------------------------


@postgres
def test_reopening_a_continued_task_detaches_its_rule(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    first = create(client, workspace, member, repeat=MONTHLY)
    done = complete(client, workspace, member, first)
    nxt = done["next_occurrence"]
    assert nxt["data"]["due_date"] == "2027-02-28"
    reopened = move(client, workspace, member, done, "open")
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["data"]["status"] == "open" and body["repeat"] is None
    assert body["version"] == done["version"] + 1 and body["next_occurrence"] is None
    events = {
        (event["operation"], event["actor_id"], event["from_status"], event["to_status"])
        for event in history(client, workspace, member, first["id"])
        if event["version"] == body["version"]
    }
    actor = str(users["member"])
    assert events == {
        ("status_changed", actor, "completed", "open"),
        ("details_changed", actor, None, "open"),
    }
    # The next occurrence is untouched and keeps the series.
    current = client.get(f"/api/v2/workspaces/{workspace}/work/{nxt['id']}", headers=member).json()
    assert current == nxt
    assert (current["version"], current["data"]["status"], current["repeat"]) == (
        1,
        "open",
        MONTHLY,
    )
    # Completing the reopened task again creates nothing.
    again = complete(client, workspace, member, body)
    assert again["next_occurrence"] is None
    assert successors(engine, first["id"]) == 1
    # The series continues from the next occurrence.
    following = complete(client, workspace, member, current)["next_occurrence"]
    assert following["data"]["due_date"] == "2027-03-31" and following["repeat"] == MONTHLY
    assert successors(engine, nxt["id"]) == 1


@postgres
def test_reopening_without_a_successor_keeps_the_rule(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    member = auth(sign, "member")
    # Canceling creates no successor, so the reopened task keeps repeating.
    repeating = create(client, workspace, member, repeat=MONTHLY)
    canceled = move(client, workspace, member, repeating, "canceled").json()
    reopened = move(client, workspace, member, canceled, "open").json()
    assert reopened["repeat"] == MONTHLY
    events = [
        event["operation"]
        for event in history(client, workspace, member, repeating["id"])
        if event["version"] == reopened["version"]
    ]
    assert events == ["status_changed"]
    done = complete(client, workspace, member, reopened)
    assert done["next_occurrence"]["data"]["due_date"] == "2027-02-28"
    assert successors(engine, repeating["id"]) == 1
    # A completion past 9999-12-31 creates nothing, so reopening keeps the rule too.
    last = create(client, workspace, member, due="9999-12-31", repeat={"unit": "daily"})
    finished = complete(client, workspace, member, last)
    assert finished["next_occurrence"] is None
    kept = move(client, workspace, member, finished, "open").json()
    assert kept["repeat"] == {"unit": "daily", "interval": 1}


@postgres
def test_a_continued_task_cannot_start_a_second_series(workspace_client):
    client, workspace, _, _, sign = workspace_client
    member = auth(sign, "member")
    first = create(client, workspace, member, repeat=MONTHLY)
    done = complete(client, workspace, member, first)
    reopened = move(client, workspace, member, done, "open").json()
    for rule in (MONTHLY, {"unit": "weekly", "interval": 2}):
        refused = edit(client, workspace, member, reopened, repeat=rule)
        assert refused.status_code == 409
        assert refused.json() == {"detail": SERIES_CONTINUED}
    renamed = edit(client, workspace, member, reopened, title="Water the ferns")
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["repeat"] is None
    stopped = edit(client, workspace, member, renamed.json(), repeat=None)
    assert stopped.status_code == 200 and stopped.json() == renamed.json()
    # A task without a successor may still start repeating.
    plain = create(client, workspace, member)
    assert edit(client, workspace, member, plain, repeat=MONTHLY).status_code == 200


# Concurrency --------------------------------------------------------------------


@postgres
def test_concurrent_reopens_change_the_task_once(setup):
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
    done = service.change_status(member, workspace, task.id, target="completed", expected_version=2)
    assert done.next_occurrence is not None
    barrier = threading.Barrier(2)
    results = []

    def run(principal):
        barrier.wait()
        try:
            result = service.change_status(
                principal, workspace, task.id, target="open", expected_version=3
            )
            results.append((result.data.status, result.repeat))
        except Exception as exc:  # noqa: BLE001
            results.append(type(exc).__name__)

    threads = [threading.Thread(target=run, args=(who,)) for who in (member, owner)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results, key=str) == [("open", None), "VersionConflict"]
    current = service.get_work(member, workspace, task.id)
    assert (current.version, current.data.status, current.repeat) == (4, "open", None)
    operations = [
        event["operation"]
        for event in service.history(member, workspace, task.id)
        if event["version"] == 4
    ]
    assert sorted(operations) == ["details_changed", "status_changed"]
    with pytest.raises(InvalidTransition):
        service.change_status(member, workspace, task.id, target="open", expected_version=4)
