"""The week agenda read (0067): local dates for tasks, a half-open instant window for events."""

from datetime import datetime

import pytest
from sqlalchemy import event, text

pytestmark = pytest.mark.postgres

# Monday 2030-01-07 as a UTC week. Browsers send local midnights as UTC instants.
WEEK = {
    "start_date": "2030-01-07",
    "window_start": "2030-01-07T00:00:00.000Z",
    "window_end": "2030-01-14T00:00:00.000Z",
}


def tools(workspace_client):
    client, workspace, other, users, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    owner = {"Authorization": "Bearer " + sign("owner")}

    def create(item, *, visibility="workspace", headers=owner, path=base):
        response = client.post(
            path + "/work", headers=headers, json={"visibility": visibility, "item": item}
        )
        assert response.status_code == 201, response.text
        return response.json()

    def task(title, due, **options):
        return create({"kind": "task", "title": title, "due_date": due}, **options)

    def scheduled(title, starts, ends, **options):
        return create(
            {
                "kind": "event",
                "title": title,
                "starts_at": starts,
                "ends_at": ends,
                "time_zone": "UTC",
            },
            **options,
        )

    def move(item, target, headers=owner):
        response = client.post(
            base + f"/work/{item['id']}/transitions",
            headers=headers,
            json={"expected_version": item["version"], "target": target},
        )
        assert response.status_code == 200, response.text
        return response.json()

    def week(headers=owner, **params):
        response = client.get(base + "/work-week", headers=headers, params={**WEEK, **params})
        assert response.status_code == 200, response.text
        return response.json()

    return client, base, owner, sign, users, other, task, scheduled, create, move, week


def titles(items):
    return [item["data"]["title"] for item in items]


def test_week_requires_read_access_and_applies_visibility(workspace_client):
    client, base, owner, sign, users, other, task, scheduled, _, _, week = tools(workspace_client)
    path = base + "/work-week"
    reader = {"Authorization": "Bearer " + sign("observer", overrides={"scope": "flowpilot:read"})}
    member = {"Authorization": "Bearer " + sign("member")}
    outsider = {"Authorization": "Bearer " + sign("outsider")}
    write_only = {
        "Authorization": "Bearer " + sign("observer", overrides={"scope": "flowpilot:write"})
    }

    assert client.get(path, params=WEEK).status_code == 401
    assert client.get(path, params=WEEK, headers=outsider).status_code == 403
    assert client.get(path, params=WEEK, headers=write_only).status_code == 403
    assert week(reader) == {"tasks": [], "events": [], "more_tasks": False, "more_events": False}

    shared = task("Shared task", "2030-01-08")
    owners_private = task("Owner private", "2030-01-08", visibility="private")
    mine = task("Member private", "2030-01-08", visibility="private", headers=member)
    shared_event = scheduled("Shared event", "2030-01-08T09:00:00Z", "2030-01-08T10:00:00Z")
    scheduled(
        "Owner private event",
        "2030-01-08T11:00:00Z",
        "2030-01-08T12:00:00Z",
        visibility="private",
    )
    task("Other workspace", "2030-01-08", headers=outsider, path=f"/api/v2/workspaces/{other}")

    seen = week(member)
    assert {item["id"] for item in seen["tasks"]} == {shared["id"], mine["id"]}
    assert [item["id"] for item in seen["events"]] == [shared_event["id"]]
    assert owners_private["id"] in {item["id"] for item in week()["tasks"]}
    assert titles(week(reader)["tasks"]) == ["Shared task"]

    deactivated = client.patch(
        base + f"/members/{users['observer']}",
        headers=owner,
        json={"expected_version": 1, "role": "observer", "active": False},
    )
    assert deactivated.status_code == 200
    assert client.get(path, params=WEEK, headers=reader).status_code == 403


def test_week_tasks_are_unfinished_and_due_in_the_week(workspace_client):
    client, _, _, _, _, _, task, _, create, move, week = tools(workspace_client)
    first = task("First day open", "2030-01-07")
    active = move(task("Last day active", "2030-01-13"), "active")
    blocked = move(move(task("Middle blocked", "2030-01-10"), "active"), "blocked")
    older_same_day = task("Same day older", "2030-01-09")
    newer_same_day = task("Same day newer", "2030-01-09")
    task("Day before", "2030-01-06")
    task("Day after", "2030-01-14")
    task("Undated", None)
    canceled = move(task("Canceled", "2030-01-08"), "canceled")
    completed = move(move(task("Completed", "2030-01-08"), "active"), "completed")
    create({"kind": "commitment", "title": "A commitment"})

    agenda = week()
    assert titles(agenda["tasks"]) == [
        "First day open",
        "Same day newer",
        "Same day older",
        "Middle blocked",
        "Last day active",
    ]
    assert [item["data"]["status"] for item in agenda["tasks"]] == [
        "open",
        "open",
        "open",
        "blocked",
        "active",
    ]
    assert agenda["tasks"][0]["id"] == first["id"]
    assert agenda["tasks"][3]["id"] == blocked["id"]
    assert agenda["tasks"][4]["id"] == active["id"]
    assert {older_same_day["id"], newer_same_day["id"]} == {
        item["id"] for item in agenda["tasks"][1:3]
    }
    assert agenda["events"] == []

    reopened = move(completed, "open")
    move(canceled, "open")
    again = week()
    assert reopened["id"] in {item["id"] for item in again["tasks"]}
    assert len(again["tasks"]) == 7


def test_week_events_overlap_the_half_open_window(workspace_client):
    client, base, owner, _, _, _, _, scheduled, _, move, week = tools(workspace_client)
    inside = scheduled("Inside", "2030-01-08T09:00:00Z", "2030-01-08T10:00:00Z")
    ongoing = scheduled("Ongoing from before", "2030-01-06T20:00:00Z", "2030-01-07T01:00:00Z")
    continues = scheduled("Continues after", "2030-01-13T23:30:00Z", "2030-01-14T00:30:00Z")
    spanning = scheduled("Spans the week", "2030-01-01T00:00:00Z", "2030-01-20T00:00:00Z")
    scheduled("Ends at window start", "2030-01-06T23:00:00Z", "2030-01-07T00:00:00Z")
    scheduled("Starts at window end", "2030-01-14T00:00:00Z", "2030-01-14T01:00:00Z")
    move(scheduled("Canceled", "2030-01-09T09:00:00Z", "2030-01-09T10:00:00Z"), "canceled")
    long_ago = scheduled("Ended long ago", "2020-01-07T09:00:00Z", "2020-01-07T10:00:00Z")

    agenda = week()
    assert set(agenda) == {"tasks", "events", "more_tasks", "more_events"}
    assert agenda["events"] == [spanning, ongoing, inside, continues]
    assert agenda["more_tasks"] is False and agenda["more_events"] is False

    past = week(
        start_date="2020-01-06",
        window_start="2020-01-06T00:00:00Z",
        window_end="2020-01-13T00:00:00Z",
    )
    assert past["events"] == [long_ago]
    # Offsets other than Z name the same instants.
    shifted = week(
        start_date="2030-01-07",
        window_start="2030-01-07T09:00:00+09:00",
        window_end="2030-01-14T09:00:00+09:00",
    )
    assert shifted["events"] == agenda["events"]
    assert client.get(base + "/work-week", headers=owner, params=WEEK).json() == agenda


def test_week_validation_details(workspace_client):
    client, base, owner, *_ = tools(workspace_client)
    path = base + "/work-week"

    def refused(**params):
        merged = {**WEEK, **params}
        response = client.get(
            path, headers=owner, params={k: v for k, v in merged.items() if v is not None}
        )
        assert response.status_code == 422, response.text
        return response.json()["detail"]

    for name in WEEK:
        detail = refused(**{name: None})
        assert [(error["type"], error["loc"]) for error in detail] == [("missing", ["query", name])]
    assert refused(start_date="2030-1-07")[0]["type"] == "string_pattern_mismatch"
    assert refused(start_date="2026-02-30") == "Use a valid local calendar date"
    offset = "Use an ISO 8601 time with a UTC offset"
    assert refused(window_start="2030-01-07T00:00:00") == offset
    assert refused(window_end="2030-01-14") == offset
    assert refused(window_start="1893456000") == offset
    assert refused(window_end="next monday") == offset
    too_long = refused(window_start="2030-01-07T00:00:00.000000000000000000+00:00")
    assert [(error["type"], error["loc"]) for error in too_long] == [
        ("string_too_long", ["query", "window_start"])
    ]
    surrogate = client.get(
        path + "?start_date=2030-01-07&window_start=%ED%A0%80&window_end=2030-01-14T00:00:00Z",
        headers=owner,
    )
    assert surrogate.status_code == 422
    assert surrogate.json() == {"detail": offset}
    span = "The week window must cover about seven days"
    assert refused(window_end="2030-01-07T00:00:00Z") == span
    assert refused(window_end="2030-01-06T00:00:00Z") == span
    assert refused(window_end="2030-01-12T00:00:00Z") == span
    assert refused(window_end="2030-01-16T00:00:00Z") == span
    mismatch = "The week window does not match its start date"
    assert (
        refused(window_start="2030-01-07T16:00:00Z", window_end="2030-01-14T16:00:00Z") == mismatch
    )
    assert (
        refused(window_start="2030-01-06T08:59:00Z", window_end="2030-01-13T08:59:00Z") == mismatch
    )
    assert (
        refused(
            start_date="9999-12-27",
            window_start="9999-12-27T00:00:00Z",
            window_end="9999-12-31T23:00:00Z",
        )
        == "Use a valid local calendar date"
    )
    for limit, kind in ((0, "greater_than_equal"), (101, "less_than_equal")):
        assert refused(limit=limit)[0]["type"] == kind
    # The last valid week, and the widest accepted offsets, still succeed.
    for params in (
        {
            "start_date": "9999-12-25",
            "window_start": "9999-12-25T00:00:00Z",
            "window_end": "9999-12-31T23:59:59Z",
        },
        {"window_start": "2030-01-06T09:00:00Z", "window_end": "2030-01-13T09:00:00Z"},
        {"window_start": "2030-01-07T15:00:00Z", "window_end": "2030-01-14T15:00:00Z"},
    ):
        assert client.get(path, headers=owner, params={**WEEK, **params}).status_code == 200


def test_week_limits_each_list_and_reports_more(workspace_client):
    _, _, _, _, _, _, task, scheduled, _, _, week = tools(workspace_client)
    for day in (7, 8, 9):
        task(f"Task {day}", f"2030-01-{day:02}")
        scheduled(f"Event {day}", f"2030-01-{day:02}T09:00:00Z", f"2030-01-{day:02}T10:00:00Z")
    agenda = week(limit=2)
    assert titles(agenda["tasks"]) == ["Task 7", "Task 8"]
    assert titles(agenda["events"]) == ["Event 7", "Event 8"]
    assert agenda["more_tasks"] is True and agenda["more_events"] is True
    exact = week(limit=3)
    assert exact["more_tasks"] is False and exact["more_events"] is False

    for index in range(98):
        task(f"Bulk {index:03}", "2030-01-13")
    full = week()
    assert len(full["tasks"]) == 100 and full["more_tasks"] is True
    assert len(full["events"]) == 3 and full["more_events"] is False
    assert titles(full["tasks"])[:3] == ["Task 7", "Task 8", "Task 9"]


def test_week_handles_daylight_saving_and_any_session_zone(workspace_client, setup):
    service, *_ = setup
    _, _, _, _, _, _, task, scheduled, _, _, week = tools(workspace_client)
    # New York falls back on 2030-11-03: that local week is 7 days and 1 hour long.
    fall_back = {
        "start_date": "2030-11-03",
        "window_start": "2030-11-03T04:00:00.000Z",
        "window_end": "2030-11-10T05:00:00.000Z",
    }
    late = scheduled("Saturday late", "2030-11-10T04:30:00Z", "2030-11-10T05:30:00Z")
    repeated = scheduled("Repeated hour", "2030-11-03T06:30:00Z", "2030-11-03T07:00:00Z")
    scheduled("Next Sunday", "2030-11-10T05:00:00Z", "2030-11-10T06:00:00Z")
    sunday = task("Sunday task", "2030-11-03")
    task("Next Sunday task", "2030-11-10")
    first = week(**fall_back)
    assert [item["id"] for item in first["events"]] == [repeated["id"], late["id"]]
    assert [item["id"] for item in first["tasks"]] == [sunday["id"]]
    # Spring forward on 2030-03-10: that local week is 7 days less 1 hour.
    spring = week(
        start_date="2030-03-10",
        window_start="2030-03-10T05:00:00.000Z",
        window_end="2030-03-17T04:00:00.000Z",
    )
    assert spring == {"tasks": [], "events": [], "more_tasks": False, "more_events": False}

    def chatham(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("SET TIME ZONE 'Pacific/Chatham'")
        cursor.close()
        dbapi_connection.commit()

    service.engine.dispose()
    event.listen(service.engine, "connect", chatham)
    try:
        with service.engine.connect() as connection:
            assert connection.execute(text("SHOW TIME ZONE")).scalar_one() == "Pacific/Chatham"
        again = week(**fall_back)
    finally:
        event.remove(service.engine, "connect", chatham)
        service.engine.dispose()
    assert [item["id"] for item in again["events"]] == [item["id"] for item in first["events"]]
    assert [item["id"] for item in again["tasks"]] == [item["id"] for item in first["tasks"]]
    assert again["tasks"][0]["data"] == first["tasks"][0]["data"]
    # The session zone changes how instants are written, never which instants they are.
    for before, after in zip(first["events"], again["events"], strict=True):
        for field in ("starts_at", "ends_at"):
            assert datetime.fromisoformat(after["data"][field]) == datetime.fromisoformat(
                before["data"][field]
            )
