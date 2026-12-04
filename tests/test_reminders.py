from datetime import UTC, date, datetime, timedelta

import pytest
from flowpilot_api.access import Visibility
from flowpilot_api.work import Event, Task
from flowpilot_api.work_service import Principal
from sqlalchemy import text

pytestmark = pytest.mark.postgres


def test_reminder_candidates_filter_before_independent_limits(setup):
    service, workspace, other, _ = setup
    owner = Principal("test", "owner")
    member = Principal("test", "member")
    outsider = Principal("test", "outsider")
    today = date(2030, 9, 30)
    now = datetime.now(UTC)

    def create_task(
        actor, title, due, target_workspace=workspace, *, shared=False, priority="normal"
    ):
        return service.create_work(
            actor,
            target_workspace,
            Task(title=title, due_date=due),
            priority=priority,
            visibility=Visibility.WORKSPACE if shared else Visibility.PRIVATE,
        )

    def create_event(actor, title, starts, target_workspace=workspace, *, shared=False):
        return service.create_work(
            actor,
            target_workspace,
            Event(
                title=title, starts_at=starts, ends_at=starts + timedelta(hours=1), time_zone="UTC"
            ),
            visibility=Visibility.WORKSPACE if shared else Visibility.PRIVATE,
        )

    for index in range(8):
        create_task(member, f"Overdue {index}", today - timedelta(days=1), priority="high")
        create_event(member, f"Ongoing {index}", now - timedelta(minutes=10))
    create_task(owner, "Owner private task", today, priority="high")
    create_task(outsider, "Other workspace task", today, other, shared=True, priority="high")
    create_task(member, "Future task", today + timedelta(days=1), priority="high")
    completed = create_task(member, "Completed task", today, priority="high")
    service.transition(member, workspace, completed.id, target="active", expected_version=1)
    service.transition(member, workspace, completed.id, target="completed", expected_version=2)
    create_event(owner, "Owner private event", now + timedelta(minutes=6))
    create_event(outsider, "Other workspace event", now + timedelta(minutes=6), other, shared=True)
    create_event(member, "Starts later", now + timedelta(minutes=16))
    canceled = create_event(member, "Canceled", now + timedelta(minutes=1))
    service.transition(member, workspace, canceled.id, target="canceled", expected_version=1)

    shared_task = create_task(owner, "Shared due task", today, shared=True)
    personal_tasks = [create_task(member, f"Due {index}", today) for index in range(5)]
    shared_event = create_event(
        owner, "Shared starting soon", now + timedelta(minutes=3), shared=True
    )
    personal_events = [
        create_event(member, f"Starts soon {index}", now + timedelta(minutes=5 + index))
        for index in range(5)
    ]
    page = service.reminder_candidates(member, workspace, local_date=today)
    assert [row.id for row in page.tasks] == [
        shared_task.id,
        *(task.id for task in personal_tasks[:4]),
    ]
    assert [row.id for row in page.events] == [
        shared_event.id,
        *(event.id for event in personal_events[:4]),
    ]
    assert page.has_more
    observer_page = service.reminder_candidates(
        Principal("test", "observer"), workspace, local_date=today
    )
    assert [row.id for row in observer_page.tasks] == [shared_task.id]
    assert [row.id for row in observer_page.events] == [shared_event.id]
    assert not observer_page.has_more
    only_tasks = service.reminder_candidates(member, workspace, local_date=today, category="tasks")
    assert only_tasks.tasks == page.tasks
    assert only_tasks.events == [] and only_tasks.has_more
    only_early_events = service.reminder_candidates(
        member, workspace, local_date=today, category="events", event_lead_minutes=5
    )
    assert only_early_events.tasks == []
    assert [row.id for row in only_early_events.events] == [shared_event.id, personal_events[0].id]
    assert not only_early_events.has_more

    create_task(member, "Low priority", today, priority="low")
    shared_high = create_task(owner, "Shared urgent", today, shared=True, priority="high")
    private_high = [
        create_task(member, f"Urgent {index}", today, priority="high") for index in range(4)
    ]
    high_ids = [shared_high.id, *(task.id for task in private_high)]
    high_tasks = service.reminder_candidates(
        member, workspace, local_date=today, category="tasks", task_priority="high"
    )
    assert [row.id for row in high_tasks.tasks] == high_ids
    assert high_tasks.events == [] and not high_tasks.has_more
    both = service.reminder_candidates(member, workspace, local_date=today, task_priority="high")
    assert both.tasks == high_tasks.tasks and both.events == page.events and both.has_more
    create_task(member, "Sixth urgent task", today, priority="high")
    overflow = service.reminder_candidates(
        member, workspace, local_date=today, category="tasks", task_priority="high"
    )
    assert overflow.tasks == high_tasks.tasks and overflow.has_more


def test_reminder_endpoint_enforces_read_scope_active_membership_and_minimal_payload(
    workspace_client, setup
):
    client, workspace, _, users, sign = workspace_client
    service, _, _, _ = setup
    base = f"/api/v2/workspaces/{workspace}"
    url = base + "/reminders?local_date=2030-09-30"
    write = {"Authorization": "Bearer " + sign("member")}
    read = {"Authorization": "Bearer " + sign("member", overrides={"scope": "flowpilot:read"})}
    only_write = {
        "Authorization": "Bearer " + sign("member", overrides={"scope": "flowpilot:write"})
    }
    outsider = {"Authorization": "Bearer " + sign("outsider")}
    assert client.get(url).status_code == 401
    assert client.get(url, headers=only_write).status_code == 403
    assert client.get(url, headers=outsider).status_code == 403
    for value in ("0", "2030-02-30", "2030-10-2", "2030-09-30T00:00:00Z"):
        assert client.get(base + "/reminders?local_date=" + value, headers=read).status_code == 422
    created = client.post(
        base + "/work",
        headers=write,
        json={
            "item": {
                "kind": "task",
                "title": "Due agenda",
                "description": "Private agenda text",
                "due_date": "2030-09-30",
            }
        },
    )
    assert created.status_code == 201
    assert client.get(url, headers=read).json() == {
        "tasks": [{"title": "Due agenda", "id": created.json()["id"], "due_date": "2030-09-30"}],
        "events": [],
        "has_more": False,
    }
    for invalid in (
        "category=notes",
        "task_priority=normal",
        "task_priority=low",
        "task_priority=",
        "event_lead_minutes=4",
        "event_lead_minutes=61",
        "event_lead_minutes=7.5",
    ):
        assert client.get(url + "&" + invalid, headers=read).status_code == 422
    assert (
        client.get(url + "&task_priority=all", headers=read).json()
        == client.get(url, headers=read).json()
    )
    assert client.get(url + "&task_priority=high", headers=read).json() == {
        "tasks": [],
        "events": [],
        "has_more": False,
    }
    starts = (datetime.now(UTC) + timedelta(minutes=20)).replace(microsecond=0)
    event = client.post(
        base + "/work",
        headers=write,
        json={
            "item": {
                "kind": "event",
                "title": "Later rehearsal",
                "time_zone": "UTC",
                "starts_at": starts.isoformat(),
                "ends_at": (starts + timedelta(hours=1)).isoformat(),
            }
        },
    )
    assert event.status_code == 201
    assert client.get(url, headers=read).json()["events"] == []
    longer = client.get(url + "&category=events&event_lead_minutes=30", headers=read).json()
    assert longer == {
        "tasks": [],
        "has_more": False,
        "events": [
            {
                "id": event.json()["id"],
                "title": "Later rehearsal",
                "starts_at": starts.isoformat().replace("+00:00", "Z"),
            }
        ],
    }
    assert (
        client.get(
            url + "&category=events&event_lead_minutes=30&task_priority=high", headers=read
        ).json()
        == longer
    )
    owner = {"Authorization": "Bearer " + sign("owner")}
    assert (
        client.get(url + "&category=events&event_lead_minutes=30", headers=owner).json()["events"]
        == []
    )
    with service.engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET active=false WHERE user_id=:user"),
            {"user": users["member"]},
        )
    assert client.get(url, headers=read).status_code == 403


def test_task_lead_days_widen_due_range_in_due_order(setup):
    service, workspace, other, _ = setup
    owner = Principal("test", "owner")
    member = Principal("test", "member")
    outsider = Principal("test", "outsider")
    observer = Principal("test", "observer")
    today = date(2030, 9, 30)

    def task(actor, title, days, target=workspace, *, shared=False, priority="normal"):
        return service.create_work(
            actor,
            target,
            Task(title=title, due_date=today + timedelta(days=days)),
            priority=priority,
            visibility=Visibility.WORKSPACE if shared else Visibility.PRIVATE,
        )

    # Tomorrow's task is created first: the due date orders before creation time.
    tomorrow = task(member, "Tomorrow", 1)
    yesterday = task(member, "Yesterday", -1)
    due_today = task(member, "Today", 0)
    week = task(member, "In a week", 7)
    task(member, "Too far", 8)
    done = task(member, "Done tomorrow", 1)
    service.transition(member, workspace, done.id, target="active", expected_version=1)
    service.transition(member, workspace, done.id, target="completed", expected_version=2)
    owner_private = task(owner, "Owner private tomorrow", 1)
    shared = task(owner, "Shared in two days", 2, shared=True)
    task(outsider, "Other workspace tomorrow", 1, other, shared=True)

    def ids(actor, lead, **options):
        page = service.reminder_candidates(
            actor, workspace, local_date=today, task_lead_days=lead, **options
        )
        return [row.id for row in page.tasks], page

    assert ids(member, 0)[0] == [due_today.id]
    assert ids(member, 1)[0] == [due_today.id, tomorrow.id]
    assert ids(member, 2)[0] == [due_today.id, tomorrow.id, shared.id]
    in_week, page = ids(member, 7)
    assert in_week == [due_today.id, tomorrow.id, shared.id, week.id]
    assert yesterday.id not in in_week and not page.has_more
    assert [row.due_date for row in page.tasks] == [today + timedelta(days=n) for n in (0, 1, 2, 7)]
    assert ids(observer, 7)[0] == [shared.id]
    assert ids(owner, 7)[0] == [owner_private.id, shared.id]
    events_only = service.reminder_candidates(
        member, workspace, local_date=today, category="events", task_lead_days=7
    )
    assert events_only.tasks == [] and not events_only.has_more

    # Priority applies before the limit, still in due order.
    urgent_tomorrow = task(member, "Urgent tomorrow", 1, priority="high")
    urgent_today = task(member, "Urgent today", 0, priority="high")
    assert ids(member, 7, task_priority="high")[0] == [urgent_today.id, urgent_tomorrow.id]
    assert ids(member, 0, task_priority="high")[0] == [urgent_today.id]

    # Tasks keep their own limit of five.
    in_range, page = ids(member, 7)
    assert len(in_range) == 5 and page.has_more
    assert in_range == [due_today.id, urgent_today.id, tomorrow.id, urgent_tomorrow.id, shared.id]

    for lead in (-1, 8):
        with pytest.raises(ValueError, match="between 0 and 7"):
            service.reminder_candidates(member, workspace, local_date=today, task_lead_days=lead)
    with pytest.raises(ValueError, match="9999-12-31"):
        service.reminder_candidates(member, workspace, local_date=date.max, task_lead_days=1)
    assert service.reminder_candidates(member, workspace, local_date=date.max).tasks == []


def test_reminder_endpoint_validates_task_lead_days(workspace_client, setup):
    client, workspace, _, users, sign = workspace_client
    service, _, _, _ = setup
    base = f"/api/v2/workspaces/{workspace}/reminders"
    url = base + "?local_date=2030-09-30"
    write = {"Authorization": "Bearer " + sign("member")}
    read = {"Authorization": "Bearer " + sign("member", overrides={"scope": "flowpilot:read"})}
    outsider = {"Authorization": "Bearer " + sign("outsider")}
    for invalid in ("-1", "8", "1.5", "x", ""):
        response = client.get(url + "&task_lead_days=" + invalid, headers=read)
        assert response.status_code == 422, invalid
    for query in ("task_lead_days=1", "task_lead_days=1&category=events"):
        response = client.get(base + "?local_date=9999-12-31&" + query, headers=read)
        assert response.status_code == 422
    assert client.get(base + "?local_date=9999-12-31&task_lead_days=0", headers=read).json() == {
        "tasks": [],
        "events": [],
        "has_more": False,
    }
    edge = client.get(base + "?local_date=9999-12-24&task_lead_days=7", headers=read)
    assert edge.status_code == 200
    created = client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=write,
        json={"item": {"kind": "task", "title": "Pay rent", "due_date": "2030-10-01"}},
    )
    assert created.status_code == 201
    assert client.get(url + "&task_lead_days=0", headers=read).json() == {
        "tasks": [],
        "events": [],
        "has_more": False,
    }
    assert client.get(url + "&task_lead_days=0", headers=read).json() == (
        client.get(url, headers=read).json()
    )
    assert client.get(url + "&task_lead_days=1", headers=read).json() == {
        "tasks": [{"id": created.json()["id"], "title": "Pay rent", "due_date": "2030-10-01"}],
        "events": [],
        "has_more": False,
    }
    assert client.get(url + "&task_lead_days=1").status_code == 401
    assert client.get(url + "&task_lead_days=1", headers=outsider).status_code == 403
    with service.engine.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET active=false WHERE user_id=:user"),
            {"user": users["member"]},
        )
    assert client.get(url + "&task_lead_days=1", headers=read).status_code == 403
