"""Work item evidence indicator: only evidence the viewer may see (0084, FP-066)."""

from uuid import uuid4

import pytest
from flowpilot_api.access import (
    AccessDenied,
    EvidenceVisibility,
    Membership,
    Role,
    may_see_evidence,
    visible_evidence,
)
from sqlalchemy import event

pytestmark = pytest.mark.postgres

WEEK = {
    "start_date": "2030-01-07",
    "window_start": "2030-01-07T00:00:00.000Z",
    "window_end": "2030-01-14T00:00:00.000Z",
}


@pytest.mark.parametrize("visibility", list(EvidenceVisibility))
@pytest.mark.parametrize("own", [True, False])
def test_indicator_policy_matches_evidence_projection(visibility, own):
    workspace, viewer = uuid4(), uuid4()
    member = Membership(workspace_id=workspace, user_id=viewer, role=Role.OBSERVER)
    owner = viewer if own else uuid4()
    projected = visible_evidence(member, workspace, owner, visibility, summary="s", excerpt="e")
    assert may_see_evidence(member, workspace, owner, visibility) == bool(projected)


def test_indicator_policy_rejects_unknown_visibility_and_other_workspaces():
    workspace, viewer = uuid4(), uuid4()
    member = Membership(workspace_id=workspace, user_id=viewer, role=Role.OWNER)
    with pytest.raises(AccessDenied):
        may_see_evidence(member, workspace, viewer, "public")  # type: ignore[arg-type]
    with pytest.raises(AccessDenied):
        may_see_evidence(member, uuid4(), viewer, EvidenceVisibility.EXCERPT_SHARED)


def auth(sign, role):
    return {"Authorization": "Bearer " + sign(role)}


def create_task(client, base, headers, title, *, visibility="workspace", due="2030-01-08"):
    created = client.post(
        base + "/work",
        headers=headers,
        json={
            "item": {"kind": "task", "title": title, "due_date": due},
            "visibility": visibility,
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


def link(client, base, headers, item, visibility):
    source = client.post(
        base + "/sources",
        headers=headers,
        json={"reference": f"Synthetic {uuid4()}", "summary": "Synthetic", "excerpt": "Excerpt"},
    )
    assert source.status_code == 201
    linked = client.post(
        base + f"/work/{item['id']}/evidence",
        headers=headers,
        json={
            "source_id": source.json()["id"],
            "visibility": visibility,
            "expected_version": item["version"],
        },
    )
    assert linked.status_code == 200, linked.text
    return linked.json()


def flag(client, base, headers, work_id):
    response = client.get(base + f"/work/{work_id}", headers=headers)
    assert response.status_code == 200
    return response.json()["has_evidence"]


def test_manual_tasks_have_no_indicator(workspace_client):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    item = create_task(client, base, auth(sign, "member"), "Typed by hand")
    assert item["has_evidence"] is False
    for role in ("owner", "member", "observer"):
        assert flag(client, base, auth(sign, role), item["id"]) is False


def test_private_evidence_counts_only_for_its_owner(workspace_client):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    member, owner, observer = (auth(sign, role) for role in ("member", "owner", "observer"))
    item = create_task(client, base, member, "Private evidence")
    linked = link(client, base, member, item, "private")
    assert linked["has_evidence"] is True
    assert flag(client, base, member, item["id"]) is True
    # The workspace owner role does not inherit access to private sources.
    for viewer in (owner, observer):
        assert flag(client, base, viewer, item["id"]) is False
        evidence = client.get(base + f"/work/{item['id']}/evidence", headers=viewer)
        assert evidence.json() == []
        rows = client.get(base + "/work-page", headers=viewer).json()["items"]
        assert [row["has_evidence"] for row in rows if row["id"] == item["id"]] == [False]


@pytest.mark.parametrize("visibility", ["summary_shared", "excerpt_shared"])
def test_shared_evidence_counts_for_every_reader(workspace_client, visibility):
    client, workspace, other, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    item = create_task(client, base, member, "Shared evidence")
    link(client, base, member, item, visibility)
    for role in ("owner", "member", "observer"):
        assert flag(client, base, auth(sign, role), item["id"]) is True
    outsider = client.get(f"/api/v2/workspaces/{other}/work/{item['id']}", headers=member)
    assert outsider.status_code == 403


def test_erased_source_clears_the_indicator(workspace_client, setup):
    from sqlalchemy import text

    client, workspace, _, _, sign = workspace_client
    service = setup[0]
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")
    item = create_task(client, base, member, "Erased evidence")
    link(client, base, member, item, "excerpt_shared")
    with service.engine.begin() as connection:
        connection.execute(
            text("DELETE FROM evidence_links WHERE work_id = :work"), {"work": item["id"]}
        )
    assert flag(client, base, member, item["id"]) is False


def test_every_work_response_carries_the_viewer_indicator(workspace_client):
    client, workspace, _, _, sign = workspace_client
    base = f"/api/v2/workspaces/{workspace}"
    member, owner = auth(sign, "member"), auth(sign, "owner")
    item = create_task(client, base, member, "Everywhere")
    item = link(client, base, member, item, "private")
    plain = create_task(client, base, member, "Plain")
    work = base + f"/work/{item['id']}"

    def flags(rows):
        return {row["id"]: row["has_evidence"] for row in rows if row["id"] in ids}

    ids = {item["id"], plain["id"]}
    expected = {item["id"]: True, plain["id"]: False}
    as_owner = {item["id"]: False, plain["id"]: False}
    lists = {
        "work": lambda h: client.get(base + "/work", headers=h).json(),
        "page": lambda h: client.get(base + "/work-page", headers=h).json()["items"],
        "search": lambda h: client.post(
            base + "/work-page/search", headers=h, json={"q": ""}
        ).json()["items"],
        "sorted": lambda h: client.get(base + "/work-page/sorted?sort=due", headers=h).json()[
            "items"
        ],
        "sorted-search": lambda h: client.post(
            base + "/work-page/sorted/search", headers=h, json={"sort": "priority", "q": ""}
        ).json()["items"],
        "due": lambda h: client.get(base + "/work-due", headers=h).json()["items"],
        "due-page": lambda h: client.get(base + "/work-due-page", headers=h).json()["items"],
        "week": lambda h: client.get(base + "/work-week", headers=h, params=WEEK).json()["tasks"],
    }
    for name, read in lists.items():
        assert flags(read(member)) == expected, name
        assert flags(read(owner)) == as_owner, name

    details = {"title": "Everywhere", "description": None, "due_date": "2030-01-09"}
    edited = client.patch(
        work + "/task-details",
        headers=member,
        json={"details": details, "expected_version": item["version"]},
    )
    assert edited.status_code == 200 and edited.json()["has_evidence"] is True
    moved = client.post(
        work + "/transitions",
        headers=member,
        json={"target": "active", "expected_version": edited.json()["version"]},
    )
    assert moved.status_code == 200 and moved.json()["has_evidence"] is True
    step = client.post(
        work + "/checklist",
        headers=member,
        json={"text": "First step", "expected_version": moved.json()["version"]},
    )
    assert step.status_code in (200, 201), step.text
    assert step.json()["task"]["has_evidence"] is True
    checklist = client.get(work + "/checklist", headers=owner)
    assert checklist.json()["task"]["has_evidence"] is False
    owner_view = client.post(
        work + "/transitions",
        headers=owner,
        json={"target": "completed", "expected_version": step.json()["task"]["version"]},
    )
    assert owner_view.status_code == 200, owner_view.text
    assert owner_view.json()["has_evidence"] is False

    private = create_task(client, base, member, "Private first", visibility="private")
    private = link(client, base, member, private, "summary_shared")
    shown = client.get(base + f"/work/{private['id']}/share-preview", headers=member)
    assert shown.json()["item"]["has_evidence"] is True
    shared = client.post(
        base + f"/work/{private['id']}/share",
        headers=member,
        json={"expected_version": private["version"]},
    )
    assert shared.status_code == 200 and shared.json()["has_evidence"] is True


def test_indicator_uses_one_query_per_response(workspace_client, setup):
    client, workspace, _, _, sign = workspace_client
    engine = setup[0].engine
    base = f"/api/v2/workspaces/{workspace}"
    member = auth(sign, "member")

    def count(path):
        statements = []

        def record(conn, cursor, statement, *args):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            assert client.get(base + path, headers=member).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", record)
        return sum("evidence_links" in statement for statement in statements), len(statements)

    first = create_task(client, base, member, "Task 0")
    link(client, base, member, first, "private")
    small = count("/work-page?limit=20")
    for index in range(1, 12):
        item = create_task(client, base, member, f"Task {index}")
        link(client, base, member, item, "private")
    large = count("/work-page?limit=20")
    assert small[0] == large[0] == 1
    assert small[1] == large[1]
