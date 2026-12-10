"""Unfinished filter and sorted Work items pages on real PostgreSQL (0070)."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from flowpilot_api.access import AccessDenied, Visibility
from flowpilot_api.work import Commitment, Event, Task
from flowpilot_api.work_cursor import InvalidPageCursor
from flowpilot_api.work_service import Principal
from sqlalchemy import bindparam, text

pytestmark = pytest.mark.postgres

CURSOR_DETAIL = {
    "detail": "Page cursor is invalid for this sort and filters; start from the first page."
}
UNFINISHED = ("open", "active", "blocked")
RANK = {"high": 0, "normal": 1, "low": 2}
MEMBER, OWNER, OBSERVER = (Principal("test", name) for name in ("member", "owner", "observer"))


def audit_count(service):
    with service.engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM audit_events")).scalar_one()


def traverse(service, principal, ws, sort, limit, **filters):
    """Follow next_cursor to the end; every page but the last is full."""
    seen, cursor = [], None
    for _ in range(200):
        page = service.list_sorted_work_page(
            principal, ws, sort=sort, limit=limit, cursor=cursor, **filters
        )
        seen.extend(item.id for item in page.items)
        if page.next_cursor is None:
            return seen
        assert len(page.items) == limit
        cursor = page.next_cursor
    raise AssertionError("traversal did not end")


def rows(service, ws):
    with service.engine.connect() as c:
        return (
            c.execute(
                text("SELECT * FROM work_items WHERE workspace_id=:ws"),
                {"ws": ws},
            )
            .mappings()
            .all()
        )


def expected(
    service,
    ws,
    user_id,
    sort,
    *,
    visibility=None,
    task_status=None,
    project_id=None,
    priority=None,
    q="",
):
    """D4/D5 order computed in Python from the stored rows."""
    term = q.strip().lower()
    eligible = [
        row
        for row in rows(service, ws)
        if row["kind"] == "task"
        and (row["visibility"] == "workspace" or row["creator_id"] == user_id)
        and (visibility is None or row["visibility"] == visibility)
        and (
            task_status is None
            or (
                row["status"] in UNFINISHED
                if task_status == "unfinished"
                else row["status"] == task_status
            )
        )
        and (project_id is None or row["project_id"] == project_id)
        and (priority is None or (row["task_priority"] or "normal") == priority)
        and term in row["title"].lower()
    ]
    newest = sorted(eligible, key=lambda row: (row["created_at"], row["id"]), reverse=True)

    def key(row):
        due = (row["due_date"] is None, row["due_date"] or date.max)
        return (RANK[row["task_priority"] or "normal"], *due) if sort == "priority" else due

    return [row["id"] for row in sorted(newest, key=key)]


def move(service, principal, ws, work, *targets):
    for target in targets:
        work = service.transition(
            principal, ws, work.id, target=target, expected_version=work.version
        )
    return work


@pytest.fixture
def seeded(setup):
    """Tasks across dates, priorities, statuses, projects and visibility, with forced ties."""
    service, ws, other, users = setup
    project = service.create_project(MEMBER, ws, "Conference")

    def task(
        title,
        due=None,
        priority="normal",
        visibility=Visibility.WORKSPACE,
        who=MEMBER,
        project_id=None,
    ):
        return service.create_work(
            who,
            ws,
            Task(title=title, due_date=due),
            visibility=visibility,
            priority=priority,
            project_id=project_id,
        )

    made = {
        "rent": task("Pay rent", date(2027, 1, 31), "high", project_id=project.id),
        "rent2": task("Pay RENT twice", date(2027, 1, 31), "high"),
        "stamps": task("Buy stamps"),
        "stamps2": task("Buy more stamps", priority="low"),
        "ancient": task("Ancient 50%_draft", date(1, 1, 1), "low", project_id=project.id),
        "far": task("Far future", date(9999, 12, 31)),
        "soon": task("Soon 50AXdraft", date(2026, 12, 5)),
        "soon2": task("Soon too", date(2026, 12, 5), "high", project_id=project.id),
        "undated_high": task("Undated high", None, "high"),
        "private": task("Member private", date(2026, 12, 6), visibility=Visibility.PRIVATE),
        "owner_private": task(
            "Owner private", date(2026, 12, 4), who=OWNER, visibility=Visibility.PRIVATE
        ),
        "active": task("Active one", date(2026, 12, 7), "low"),
        "blocked": task("Blocked one", date(2026, 12, 7)),
        "done": task("Done one", date(2026, 12, 3), "high", project_id=project.id),
        "dropped": task("Dropped one", None),
    }
    move(service, MEMBER, ws, made["active"], "active")
    move(service, MEMBER, ws, made["blocked"], "active", "blocked")
    move(service, MEMBER, ws, made["done"], "active", "completed")
    move(service, MEMBER, ws, made["dropped"], "canceled")
    service.create_work(
        MEMBER,
        ws,
        Commitment(title="Commitment due", due_date=date(2026, 12, 2)),
        visibility=Visibility.WORKSPACE,
    )
    start = datetime(2026, 12, 2, 9, tzinfo=UTC)
    service.create_work(
        MEMBER,
        ws,
        Event(
            title="Event soon", starts_at=start, ends_at=start + timedelta(hours=1), time_zone="UTC"
        ),
        visibility=Visibility.WORKSPACE,
    )
    service.create_work(
        Principal("test", "outsider"), other, Task(title="Foreign", due_date=date(2026, 12, 1))
    )
    with service.engine.begin() as c:
        # Equal creation times leave the order to the ID; a few rows stay newer.
        c.execute(
            text("UPDATE work_items SET created_at='2026-01-01Z' WHERE workspace_id=:ws"),
            {"ws": ws},
        )
        newer = "UPDATE work_items SET created_at='2026-03-01T00:00:00.000001Z' WHERE id IN :ids"
        c.execute(
            text(newer).bindparams(bindparam("ids", expanding=True)),
            {"ids": [made["rent"].id, made["stamps2"].id]},
        )
    return service, ws, users, project, made


@pytest.mark.parametrize("sort", ["due", "priority"])
def test_sorted_traversal_matches_the_order_rules_for_every_limit(seeded, sort):
    service, ws, users, _, made = seeded
    before = audit_count(service)
    for principal, name in ((OBSERVER, "observer"), (MEMBER, "member"), (OWNER, "owner")):
        want = expected(service, ws, users[name], sort)
        assert len(want) == len(set(want))
        for limit in (1, 2, 3, 100):
            assert traverse(service, principal, ws, sort, limit) == want, (name, limit)
    member_order = expected(service, ws, users["member"], sort)
    assert made["private"].id in member_order and made["owner_private"].id not in member_order
    assert audit_count(service) == before


def test_due_order_puts_dated_tasks_first_and_breaks_ties_newest_then_id(seeded):
    service, ws, _, _, made = seeded
    order = traverse(service, OBSERVER, ws, "due", 100)
    names = {value.id: key for key, value in made.items()}
    titles = [names[i] for i in order]
    assert titles[0] == "ancient"
    # Equal dates: the newer row first, then the higher ID.
    assert titles.index("rent") < titles.index("rent2")
    soon = sorted([made["soon"].id, made["soon2"].id], reverse=True)
    assert order.index(soon[0]) < order.index(soon[1])
    # A real 9999-12-31 date sorts before tasks without a date.
    assert titles.index("far") < min(
        titles.index(n) for n in ("stamps", "stamps2", "undated_high", "dropped")
    )
    assert titles[-4:].count("stamps2") == 1 and titles.index("stamps2") < titles.index("stamps")


def test_priority_order_ranks_high_normal_low_then_due(seeded):
    service, ws, _, _, made = seeded
    order = traverse(service, OBSERVER, ws, "priority", 100)
    names = {value.id: key for key, value in made.items()}
    titles = [names[i] for i in order]
    high = ["done", "soon2", "rent", "rent2", "undated_high"]
    assert titles[:5] == high
    assert titles[-3:] == ["ancient", "active", "stamps2"]


FILTERS = [
    {"visibility": Visibility.WORKSPACE},
    {"visibility": Visibility.PRIVATE},
    *({"task_status": status} for status in ("unfinished", *UNFINISHED, "completed", "canceled")),
    {"priority": "high"},
    {"priority": "normal"},
    {"priority": "low"},
    {"q": "  50%_DRAFT "},
    {"q": "pay rent"},
    {"q": "stamps", "task_status": "unfinished", "priority": "low"},
]


@pytest.mark.parametrize("sort", ["due", "priority"])
@pytest.mark.parametrize(
    "filters", FILTERS, ids=lambda f: "-".join(f"{k}={v}" for k, v in f.items())
)
def test_sorts_combine_with_every_filter(seeded, sort, filters):
    service, ws, users, _, _ = seeded
    plain = {key: value.value if key == "visibility" else value for key, value in filters.items()}
    want = expected(service, ws, users["member"], sort, **plain)
    assert want, filters
    for limit in (1, 2, 100):
        assert traverse(service, MEMBER, ws, sort, limit, **filters) == want


@pytest.mark.parametrize("sort", ["due", "priority"])
def test_sorts_combine_with_project_and_literal_search(seeded, sort):
    service, ws, users, project, made = seeded
    want = expected(service, ws, users["member"], sort, project_id=project.id)
    assert set(want) == {made[n].id for n in ("rent", "ancient", "soon2", "done")}
    assert traverse(service, MEMBER, ws, sort, 1, project_id=project.id) == want
    both = traverse(service, MEMBER, ws, sort, 1, project_id=project.id, task_status="unfinished")
    assert both == [i for i in want if i != made["done"].id]
    # Percent and underscore match themselves only.
    assert traverse(service, MEMBER, ws, sort, 1, q="50%_draft") == [made["ancient"].id]
    assert traverse(service, MEMBER, ws, sort, 1, project_id=UUID(int=1)) == []


def test_unfinished_filter_on_the_newest_first_service(seeded):
    service, ws, users, _, made = seeded
    seen, after = [], None
    while True:
        page = service.list_work_page(OBSERVER, ws, limit=2, after=after, task_status="unfinished")
        seen.extend(item.id for item in page.items)
        if page.next_after is None:
            break
        after = page.next_after
    statuses = {row["id"]: (row["status"], row["kind"]) for row in rows(service, ws)}
    assert {statuses[i] for i in seen} <= {(s, "task") for s in UNFINISHED}
    assert made["done"].id not in seen and made["dropped"].id not in seen
    assert made["active"].id in seen and made["blocked"].id in seen
    assert (
        len(seen)
        == len(set(seen))
        == len(expected(service, ws, users["observer"], "due", task_status="unfinished"))
    )


def test_private_rows_never_fill_the_look_ahead(setup):
    service, ws, _, _ = setup
    shared = service.create_work(
        MEMBER, ws, Task(title="Shared", due_date=date(2026, 1, 1)), visibility=Visibility.WORKSPACE
    )
    for i in range(3):
        service.create_work(MEMBER, ws, Task(title=f"Hidden {i}", due_date=date(2026, 2, 1)))
    for sort in ("due", "priority"):
        page = service.list_sorted_work_page(OWNER, ws, sort=sort, limit=1)
        assert [i.id for i in page.items] == [shared.id]
        assert page.next_cursor is None
        assert len(service.list_sorted_work_page(MEMBER, ws, sort=sort, limit=1).items) == 1


def test_sorted_service_checks_membership_before_the_cursor(setup):
    service, ws, _, users = setup
    for limit in (0, 101):
        with pytest.raises(ValueError):
            service.list_sorted_work_page(MEMBER, ws, sort="due", limit=limit)
    with pytest.raises(AccessDenied):
        service.list_sorted_work_page(Principal("test", "outsider"), ws, sort="due", cursor="junk")
    with pytest.raises(InvalidPageCursor):
        service.list_sorted_work_page(MEMBER, ws, sort="due", cursor="junk")
    with service.engine.begin() as c:
        c.execute(
            text("UPDATE memberships SET active=false WHERE user_id=:id"), {"id": users["member"]}
        )
    with pytest.raises(AccessDenied):
        service.list_sorted_work_page(MEMBER, ws, sort="priority")


def test_key_changes_between_pages(setup):
    service, ws, _, _ = setup
    tasks = [
        service.create_work(
            MEMBER,
            ws,
            Task(title=f"T{i}", due_date=date(2027, 1, i)),
            visibility=Visibility.WORKSPACE,
        )
        for i in range(1, 7)
    ]
    ids = [t.id for t in tasks]

    def page(cursor=None, limit=2):
        return service.list_sorted_work_page(
            OBSERVER, ws, sort="due", limit=limit, cursor=cursor, task_status="unfinished"
        )

    def reschedule(work_id, due):
        with service.engine.begin() as c:
            c.execute(
                text("UPDATE work_items SET due_date=:due WHERE id=:id"),
                {"due": due, "id": work_id},
            )

    # Completing, then hiding, the cursor row does not stop the traversal: the cursor holds
    # its values, not a reference to it. (History is append-only, so the test cannot delete
    # a row; member erasure removes private rows, which the reader could not see anyway.)
    first = page()
    assert [i.id for i in first.items] == ids[:2]
    move(service, MEMBER, ws, tasks[1], "active", "completed")
    second = page(first.next_cursor)
    assert [i.id for i in second.items] == ids[2:4]
    with service.engine.begin() as c:
        c.execute(text("UPDATE work_items SET visibility='private' WHERE id=:id"), {"id": ids[3]})
    third = page(second.next_cursor)
    assert [i.id for i in third.items] == ids[4:6]
    assert third.next_cursor is None

    # An unseen task moved before the cursor is missed until the list restarts.
    first = page()
    assert [i.id for i in first.items] == [ids[0], ids[2]]
    reschedule(ids[5], date(2026, 12, 1))
    rest = page(first.next_cursor, limit=100)
    assert ids[5] not in [i.id for i in rest.items]
    assert [i.id for i in page(limit=100).items][0] == ids[5]

    # A seen task moved past the cursor appears again; the browser restarts then.
    first = page()
    assert [i.id for i in first.items] == [ids[5], ids[0]]
    reschedule(ids[0], date(2027, 2, 1))
    rest = page(first.next_cursor, limit=100)
    assert [i.id for i in rest.items] == [ids[2], ids[4], ids[0]]


# HTTP ------------------------------------------------------------------------


def auth(sign, who="member", scope=None):
    overrides = {"scope": scope} if scope else None
    return {"Authorization": "Bearer " + sign(who, overrides=overrides)}


def create(client, ws, sign, item, visibility="workspace", who="member", **extra):
    response = client.post(
        f"/api/v2/workspaces/{ws}/work",
        headers=auth(sign, who),
        json={"item": item, "visibility": visibility, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def transition(client, ws, sign, work, *targets):
    for target in targets:
        response = client.post(
            f"/api/v2/workspaces/{ws}/work/{work['id']}/transitions",
            headers=auth(sign),
            json={"target": target, "expected_version": work["version"]},
        )
        assert response.status_code == 200, response.text
        work = response.json()
    return work


def test_unfinished_filter_on_existing_routes(workspace_client):
    client, ws, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{ws}"
    read = auth(sign, "observer", "flowpilot:read")
    open_task = create(client, ws, sign, {"kind": "task", "title": "Open"})
    active = transition(
        client, ws, sign, create(client, ws, sign, {"kind": "task", "title": "Active"}), "active"
    )
    blocked = transition(
        client,
        ws,
        sign,
        create(client, ws, sign, {"kind": "task", "title": "Blocked"}),
        "active",
        "blocked",
    )
    done = transition(
        client,
        ws,
        sign,
        create(client, ws, sign, {"kind": "task", "title": "Done"}),
        "active",
        "completed",
    )
    transition(
        client, ws, sign, create(client, ws, sign, {"kind": "task", "title": "Dropped"}), "canceled"
    )
    create(client, ws, sign, {"kind": "commitment", "title": "Commitment"})
    create(
        client,
        ws,
        sign,
        {
            "kind": "event",
            "title": "Event",
            "starts_at": "2026-12-02T09:00:00Z",
            "ends_at": "2026-12-02T10:00:00Z",
            "time_zone": "UTC",
        },
    )
    want = [blocked["id"], active["id"], open_task["id"]]
    listed = client.get(base + "/work-page?task_status=unfinished", headers=read)
    assert listed.status_code == 200
    assert [i["id"] for i in listed.json()["items"]] == want
    searched = client.post(
        base + "/work-page/search", headers=read, json={"q": "", "task_status": "unfinished"}
    )
    assert [i["id"] for i in searched.json()["items"]] == want
    term = client.post(
        base + "/work-page/search", headers=read, json={"q": "o", "task_status": "unfinished"}
    )
    assert [i["id"] for i in term.json()["items"]] == [blocked["id"], open_task["id"]]
    seen, after = [], None
    while True:
        query = "?task_status=unfinished&limit=1" + (f"&after={after}" if after else "")
        page = client.get(base + "/work-page" + query, headers=read).json()
        seen.extend(i["id"] for i in page["items"])
        if page["next_after"] is None:
            break
        after = page["next_after"]
    assert seen == want
    transition(client, ws, sign, done, "open")
    listed = client.get(base + "/work-page?task_status=unfinished", headers=read).json()
    assert done["id"] in [i["id"] for i in listed["items"]]
    for path in (
        "/work-page?task_status=scheduled",
        "/work-page/sorted?sort=due&task_status=scheduled",
    ):
        assert client.get(base + path, headers=read).status_code == 422
    for path, body in (
        ("/work-page/search", {"q": "", "task_status": "scheduled"}),
        ("/work-page/sorted/search", {"sort": "due", "task_status": "detected"}),
    ):
        assert client.post(base + path, headers=read, json=body).status_code == 422


def test_unfinished_work_filter_keeps_events_and_drops_finished(workspace_client):
    """The browser's default list (0105a): nothing completed or canceled, events kept."""
    client, ws, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{ws}"
    read = auth(sign, "observer", "flowpilot:read")
    event = {
        "kind": "event",
        "starts_at": "2026-12-02T09:00:00Z",
        "ends_at": "2026-12-02T10:00:00Z",
        "time_zone": "UTC",
    }
    open_task = create(client, ws, sign, {"kind": "task", "title": "Open walk"})
    active = transition(
        client, ws, sign, create(client, ws, sign, {"kind": "task", "title": "Active"}), "active"
    )
    blocked = transition(
        client,
        ws,
        sign,
        create(client, ws, sign, {"kind": "task", "title": "Blocked walk"}),
        "active",
        "blocked",
    )
    transition(
        client,
        ws,
        sign,
        create(client, ws, sign, {"kind": "task", "title": "Done walk"}),
        "active",
        "completed",
    )
    transition(
        client, ws, sign, create(client, ws, sign, {"kind": "task", "title": "Dropped"}), "canceled"
    )
    scheduled = create(client, ws, sign, {**event, "title": "Scheduled walk"})
    transition(client, ws, sign, create(client, ws, sign, {**event, "title": "Off"}), "canceled")
    create(client, ws, sign, {"kind": "task", "title": "Private walk"}, visibility="private")
    want = [scheduled["id"], blocked["id"], active["id"], open_task["id"]]
    query = "?task_status=unfinished_work"
    listed = client.get(base + "/work-page" + query, headers=read)
    assert listed.status_code == 200
    assert [i["id"] for i in listed.json()["items"]] == want
    seen, after = [], None
    while True:
        page = client.get(
            base + "/work-page" + query + "&limit=1" + (f"&after={after}" if after else ""),
            headers=read,
        ).json()
        seen.extend(i["id"] for i in page["items"])
        if page["next_after"] is None:
            break
        after = page["next_after"]
    assert seen == want
    searched = client.post(
        base + "/work-page/search",
        headers=read,
        json={"q": "walk", "task_status": "unfinished_work"},
    )
    assert [i["id"] for i in searched.json()["items"]] == [
        scheduled["id"],
        blocked["id"],
        open_task["id"],
    ]
    shared = client.get(base + "/work-page" + query + "&visibility=workspace", headers=read)
    assert [i["id"] for i in shared.json()["items"]] == want
    high = client.get(base + "/work-page" + query + "&priority=normal", headers=read)
    assert [i["id"] for i in high.json()["items"]] == want[1:]
    # The sorted routes list tasks only, so both values give the same rows, but a
    # cursor still belongs to the filter it was made under.
    for sort in ("due", "priority"):
        rows = {}
        for value in ("unfinished", "unfinished_work"):
            page = client.get(
                base + f"/work-page/sorted?sort={sort}&task_status={value}", headers=read
            )
            assert page.status_code == 200
            rows[value] = [i["id"] for i in page.json()["items"]]
        assert rows["unfinished"] == rows["unfinished_work"]
        assert set(rows["unfinished_work"]) == set(want[1:])
    first = client.get(
        base + "/work-page/sorted?sort=due&limit=1&task_status=unfinished", headers=read
    ).json()
    reused = client.get(
        base
        + "/work-page/sorted?sort=due&task_status=unfinished_work&cursor="
        + first["next_cursor"],
        headers=read,
    )
    assert reused.status_code == 422
    sorted_search = client.post(
        base + "/work-page/sorted/search",
        headers=read,
        json={"sort": "due", "task_status": "unfinished_work"},
    )
    assert sorted_search.status_code == 200
    assert client.get(base + "/work-page?task_status=finished", headers=read).status_code == 422
    assert (
        client.get(base + "/work-page" + query, headers=auth(sign, "outsider")).status_code == 403
    )


def test_sorted_routes_authorization_and_shape(workspace_client, setup):
    client, ws, _, users, sign = workspace_client
    service = setup[0]
    path = f"/api/v2/workspaces/{ws}/work-page/sorted"
    search = path + "/search"
    read = auth(sign, "observer", "flowpilot:read")
    before = audit_count(service)
    assert client.get(path + "?sort=due").status_code == 401
    assert client.post(search, json={"sort": "due"}).status_code == 401
    for headers in (auth(sign, "member", "flowpilot:write"), auth(sign, "outsider")):
        assert client.get(path + "?sort=due", headers=headers).status_code == 403
        assert client.post(search, headers=headers, json={"sort": "due"}).status_code == 403
    assert client.get(path + "?sort=due", headers=read).json() == {"items": [], "next_cursor": None}
    assert client.post(search, headers=read, json={"sort": "priority"}).json() == {
        "items": [],
        "next_cursor": None,
    }
    shared = create(client, ws, sign, {"kind": "task", "title": "Shared", "due_date": "2026-12-01"})
    for i in range(2):
        create(client, ws, sign, {"kind": "task", "title": f"Hidden {i}"}, visibility="private")
    before = audit_count(service)
    page = client.get(path + "?sort=due&limit=1", headers=read).json()
    assert set(page) == {"items", "next_cursor"}
    assert [i["id"] for i in page["items"]] == [shared["id"]] and page["next_cursor"] is None
    plain = client.get(f"/api/v2/workspaces/{ws}/work-page", headers=read).json()
    assert page["items"][0] == plain["items"][0]
    # The member's cursor positions anyone after that row, but never reveals hidden rows.
    own = client.get(path + "?sort=priority&limit=1", headers=auth(sign)).json()
    assert [i["id"] for i in own["items"]] == [shared["id"]] and own["next_cursor"]
    leaked = client.get(path + "?sort=priority&cursor=" + own["next_cursor"], headers=read)
    assert leaked.status_code == 200 and leaked.json() == {"items": [], "next_cursor": None}
    assert audit_count(service) == before
    with service.engine.begin() as c:
        c.execute(
            text("UPDATE memberships SET active=false WHERE user_id=:id"), {"id": users["observer"]}
        )
    assert client.get(path + "?sort=due", headers=read).status_code == 403
    assert client.post(search, headers=read, json={"sort": "due"}).status_code == 403


def test_cursors_are_bound_to_their_sort_filters_term_and_workspace(workspace_client, setup):
    client, ws, other, _, sign = workspace_client
    project = client.post(
        f"/api/v2/workspaces/{ws}/projects", headers=auth(sign), json={"name": "Trip"}
    ).json()
    for i in range(3):
        create(
            client,
            ws,
            sign,
            {"kind": "task", "title": f"Trip task {i}", "due_date": f"2026-12-0{i + 1}"},
            project_id=project["id"],
            priority="high",
        )
    for i in range(2):
        create(client, other, sign, {"kind": "task", "title": f"Foreign {i}"}, who="outsider")
    path = f"/api/v2/workspaces/{ws}/work-page/sorted"
    search = path + "/search"
    read = auth(sign, "observer", "flowpilot:read")
    filters = (
        f"&project_id={project['id']}&priority=high&task_status=unfinished&visibility=workspace"
    )

    def get(query):
        return client.get(path + "?limit=1" + query, headers=read)

    cursor = get("&sort=due" + filters).json()["next_cursor"]
    assert cursor.startswith("d1.")
    assert get("&sort=due" + filters + "&cursor=" + cursor).status_code == 200
    for query in (
        "&sort=priority" + filters,
        "&sort=due",
        "&sort=due" + filters.replace("unfinished", "open"),
        "&sort=due" + filters.replace("&priority=high", ""),
        "&sort=due" + filters.replace("&priority=high", "&priority=normal"),
        "&sort=due" + filters.replace("&visibility=workspace", ""),
        "&sort=due" + filters.replace(f"&project_id={project['id']}", ""),
    ):
        refused = get(query + "&cursor=" + cursor)
        assert refused.status_code == 422, query
        assert refused.json() == CURSOR_DETAIL
    body = {
        "sort": "due",
        "limit": 1,
        "project_id": project["id"],
        "priority": "high",
        "task_status": "unfinished",
        "visibility": "workspace",
    }
    # A GET cursor is not valid for a search term, and a search cursor is not valid without it.
    refused = client.post(search, headers=read, json={**body, "q": "trip", "cursor": cursor})
    assert refused.status_code == 422 and refused.json() == CURSOR_DETAIL
    searched = client.post(search, headers=read, json={**body, "q": "  TRIP "}).json()
    assert len(searched["items"]) == 1 and searched["next_cursor"]
    # The term is trimmed before it is bound, as the search itself trims it.
    found = client.post(
        search, headers=read, json={**body, "q": "TRIP", "cursor": searched["next_cursor"]}
    )
    assert found.status_code == 200 and len(found.json()["items"]) == 1
    for changed in ({"q": "task"}, {"q": "TRIP", "sort": "priority"}):
        refused = client.post(
            search, headers=read, json={**body, **changed, "cursor": searched["next_cursor"]}
        )
        assert refused.status_code == 422 and refused.json() == CURSOR_DETAIL
    assert get("&sort=due" + filters + "&cursor=" + searched["next_cursor"]).json() == CURSOR_DETAIL
    # A cursor from another workspace.
    foreign = client.get(
        f"/api/v2/workspaces/{other}/work-page/sorted?sort=due&limit=1",
        headers=auth(sign, "outsider"),
    ).json()["next_cursor"]
    assert foreign
    refused = client.get(path + "?sort=due&cursor=" + foreign, headers=read)
    assert refused.status_code == 422 and refused.json() == CURSOR_DETAIL


def test_sorted_route_validation(workspace_client):
    client, ws, _, _, sign = workspace_client
    path = f"/api/v2/workspaces/{ws}/work-page/sorted"
    search = path + "/search"
    read = auth(sign, "observer", "flowpilot:read")
    for query in (
        "",
        "?sort=created",
        "?sort=title",
        "?sort=due&limit=0",
        "?sort=due&limit=101",
        "?sort=due&cursor=",
        "?sort=due&cursor=d1.junk",
        "?sort=due&cursor=" + "d1." + "A" * 117,
        "?sort=due&visibility=everyone",
        "?sort=due&priority=urgent",
        "?sort=due&project_id=not-a-uuid",
    ):
        assert client.get(path + query, headers=read).status_code == 422, query
    for body in (
        {},
        {"sort": "created"},
        {"sort": "due", "limit": 0},
        {"sort": "due", "limit": 101},
        {"sort": "due", "limit": "5"},
        {"sort": "due", "cursor": ""},
        {"sort": "due", "cursor": "d1.junk"},
        {"sort": "due", "cursor": "d1." + "A" * 118},
        {"sort": "due", "after": "00000000-0000-4000-8000-000000000000"},
        {"sort": "due", "kind": "event"},
        {"sort": "due", "q": "\x00"},
        {"sort": "due", "q": "X" * 201},
    ):
        assert client.post(search, headers=read, json=body).status_code == 422, body
    malformed = client.post(
        search,
        headers={**read, "Content-Type": "application/json"},
        content=rb'{"sort":"due","q":"\ud800"}',
    )
    assert malformed.status_code == 422
    assert malformed.json() == {"detail": "Request contains invalid Unicode."}
    # A well-formed cursor that names an impossible date or time is still refused.
    fingerprint = client.get(path + "?sort=due&limit=1", headers=read).json()
    assert fingerprint == {"items": [], "next_cursor": None}
    create(client, ws, sign, {"kind": "task", "title": "One"})
    create(client, ws, sign, {"kind": "task", "title": "Two"})
    cursor = client.get(path + "?sort=due&limit=1", headers=read).json()["next_cursor"]
    prefix, fp, _, created, work_id = cursor.split(".")
    for bad in (
        f"{prefix}.{fp}.2026-02-30.{created}.{work_id}",
        f"{prefix}.{fp}.-.999999999999999999.{work_id}",
        f"{prefix}.{fp}.-.{created}.{work_id.upper()}",
    ):
        refused = client.get(path + "?sort=due&cursor=" + bad, headers=read)
        assert refused.status_code == 422, bad
    impossible = client.get(
        path + f"?sort=due&cursor={prefix}.{fp}.2026-02-30.{created}.{work_id}", headers=read
    )
    assert impossible.json() == CURSOR_DETAIL
    assert client.get(path + "?sort=due&cursor=" + cursor, headers=read).status_code == 200


@pytest.mark.postgres
def test_unfinished_work_keeps_open_commitments(workspace_client):
    """Unfinished work means any kind that is not completed or canceled (#109 audit)."""
    client, ws, _, _, sign = workspace_client
    read = auth(sign, "observer", "flowpilot:read")
    commitment = create(client, ws, sign, {"kind": "commitment", "title": "Promise"})
    done = transition(
        client,
        ws,
        sign,
        create(client, ws, sign, {"kind": "task", "title": "Done"}),
        "active",
        "completed",
    )
    listed = client.get(
        f"/api/v2/workspaces/{ws}/work-page?task_status=unfinished_work", headers=read
    )
    assert listed.status_code == 200
    ids = [i["id"] for i in listed.json()["items"]]
    assert commitment["id"] in ids and done["id"] not in ids
