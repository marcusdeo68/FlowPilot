"""Private evidence links leave no trace for other readers (0085, FP-068)."""

import json
from uuid import uuid4

import pytest
from alembic import command
from flowpilot_api import my_data
from flowpilot_api.access import EvidenceVisibility, Membership, Role, may_see_evidence
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work_service import VISIBLE_EVIDENCE_SQL, VISIBLE_HISTORY_SQL
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.postgres


def auth(sign, role):
    return {"Authorization": "Bearer " + sign(role)}


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("visibility", [None, *EvidenceVisibility])
@pytest.mark.parametrize("operation", ["evidence_linked", "created"])
def test_sql_rules_match_the_evidence_policy(pg, own, visibility, operation):
    engine, _ = pg
    workspace, viewer = uuid4(), uuid4()
    member = Membership(workspace_id=workspace, user_id=viewer, role=Role.OWNER)
    actor = viewer if own else uuid4()
    with engine.connect() as connection:
        shown = connection.execute(
            text(
                "SELECT "
                + VISIBLE_HISTORY_SQL
                + " FROM (VALUES (CAST(:op AS text), CAST(:actor AS uuid), CAST(:vis AS text)))"
                " AS audit_events(operation, actor_id, evidence_visibility)"
            ),
            {"op": operation, "actor": actor, "vis": visibility, "user": viewer},
        ).scalar_one()
        expected = operation != "evidence_linked" or may_see_evidence(
            member, workspace, actor, visibility or EvidenceVisibility.PRIVATE
        )
        assert shown is expected
        if visibility is not None:
            linked = connection.execute(
                text(
                    "SELECT "
                    + VISIBLE_EVIDENCE_SQL
                    + " FROM (VALUES (CAST(:actor AS uuid), CAST(:vis AS text)))"
                    " AS e(source_owner_id, visibility)"
                ),
                {"actor": actor, "vis": visibility, "user": viewer},
            ).scalar_one()
            assert linked is may_see_evidence(member, workspace, actor, visibility)


class Scene:
    def __init__(self, client, workspace, sign):
        self.client = client
        self.base = f"/api/v2/workspaces/{workspace}"
        self.owner, self.member, self.observer = (
            auth(sign, role) for role in ("owner", "member", "observer")
        )

    def task(self, headers, *, visibility="workspace"):
        created = self.client.post(
            self.base + "/work",
            headers=headers,
            json={
                "item": {"kind": "task", "title": "Shared plan", "due_date": "2030-01-08"},
                "visibility": visibility,
            },
        )
        assert created.status_code == 201, created.text
        return created.json()

    def source(self, headers):
        created = self.client.post(
            self.base + "/sources",
            headers=headers,
            json={"reference": f"Synthetic {uuid4()}", "summary": "Summary", "excerpt": "Ex"},
        )
        assert created.status_code == 201
        return created.json()["id"]

    def link(self, headers, item, visibility, *, source=None, version=None):
        return self.client.post(
            self.base + f"/work/{item['id']}/evidence",
            headers=headers,
            json={
                "source_id": source or self.source(headers),
                "visibility": visibility,
                "expected_version": item["version"] if version is None else version,
            },
        )

    def get(self, headers, item):
        return self.client.get(self.base + f"/work/{item['id']}", headers=headers).json()

    def history(self, headers, item):
        response = self.client.get(self.base + f"/work/{item['id']}/history", headers=headers)
        assert response.status_code == 200
        return [(row["operation"], row["version"]) for row in response.json()]

    def export(self, headers):
        return self.client.get(self.base + "/export", headers=headers)


@pytest.fixture
def scene(workspace_client):
    client, workspace, _, _, sign = workspace_client
    return Scene(client, workspace, sign)


def test_private_link_on_shared_task_is_invisible_to_other_readers(scene):
    item = scene.task(scene.owner)
    linked = scene.link(scene.member, item, "private")
    assert linked.status_code == 200, linked.text
    body = linked.json()
    assert body["version"] == 1 and body["updated_at"] == item["updated_at"]
    assert body["has_evidence"] is True
    for reader in (scene.owner, scene.observer):
        seen = scene.get(reader, item)
        assert (seen["version"], seen["updated_at"]) == (1, item["updated_at"])
        assert scene.history(reader, item) == [("created", 1)]
    assert scene.history(scene.member, item) == [("created", 1), ("evidence_linked", 1)]
    # The owner's keyset cursor on that task stays valid.
    page = scene.client.get(
        scene.base + "/work-due-page",
        headers=scene.owner,
        params={"after": item["id"], "after_version": 1},
    )
    assert page.status_code == 200, page.text


@pytest.mark.parametrize("visibility", ["summary_shared", "excerpt_shared"])
def test_shared_link_is_visible_activity(scene, visibility):
    item = scene.task(scene.owner)
    linked = scene.link(scene.member, item, visibility)
    assert linked.status_code == 200
    assert linked.json()["version"] == 2
    assert linked.json()["updated_at"] > item["updated_at"]
    for reader in (scene.owner, scene.observer, scene.member):
        assert scene.history(reader, item) == [("created", 1), ("evidence_linked", 2)]


def test_private_links_do_not_disturb_share_review(scene):
    item = scene.task(scene.member, visibility="private")
    assert scene.link(scene.member, item, "private").json()["version"] == 1
    preview = scene.client.get(
        scene.base + f"/work/{item['id']}/share-preview", headers=scene.member
    )
    assert preview.status_code == 200 and preview.json()["evidence"] == []
    assert scene.link(scene.member, item, "private").json()["version"] == 1
    shared = scene.client.post(
        scene.base + f"/work/{item['id']}/share",
        headers=scene.member,
        json={"expected_version": preview.json()["item"]["version"]},
    )
    assert shared.status_code == 200
    assert scene.history(scene.observer, item) == [("created", 1), ("shared", 2)]
    evidence = scene.client.get(scene.base + f"/work/{item['id']}/evidence", headers=scene.observer)
    assert evidence.json() == []
    assert [op for op, _ in scene.history(scene.member, item)] == [
        "created",
        "evidence_linked",
        "evidence_linked",
        "shared",
    ]


def test_a_shared_link_after_review_still_blocks_sharing(scene):
    item = scene.task(scene.member, visibility="private")
    scene.link(scene.member, item, "private")
    preview = scene.client.get(
        scene.base + f"/work/{item['id']}/share-preview", headers=scene.member
    )
    reviewed = preview.json()["item"]["version"]
    assert scene.link(scene.member, item, "summary_shared", version=reviewed).status_code == 200
    stale = scene.client.post(
        scene.base + f"/work/{item['id']}/share",
        headers=scene.member,
        json={"expected_version": reviewed},
    )
    assert stale.status_code == 409


def test_linking_keeps_its_concurrency_checks(scene, setup):
    engine = setup[0].engine
    item = scene.task(scene.owner)
    edited = scene.client.patch(
        scene.base + f"/work/{item['id']}/task-details",
        headers=scene.owner,
        json={
            "details": {"title": "Edited", "description": None, "due_date": None},
            "expected_version": 1,
        },
    )
    assert edited.status_code == 200
    assert scene.link(scene.member, item, "private", version=1).status_code == 409
    source = scene.source(scene.member)
    assert scene.link(scene.member, item, "private", source=source, version=2).status_code == 200
    again = scene.link(scene.member, item, "private", source=source, version=2)
    assert again.status_code == 409
    with engine.connect() as connection:
        events = connection.execute(
            text(
                "SELECT count(*) FROM audit_events WHERE work_id=:w AND operation='evidence_linked'"
            ),
            {"w": item["id"]},
        ).scalar_one()
    assert events == 1


def test_events_recorded_before_0085_fail_closed(scene, setup, workspace_client):
    users = workspace_client[3]
    item = scene.task(scene.owner)
    with setup[0].engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO audit_events
            (id, workspace_id, work_id, actor_id, operation, to_status, version)
            VALUES (:id, :ws, :work, :actor, 'evidence_linked', 'open', 1)"""),
            {
                "id": uuid4(),
                "ws": item["workspace_id"],
                "work": item["id"],
                "actor": users["member"],
            },
        )
    for reader in (scene.owner, scene.observer):
        assert scene.history(reader, item) == [("created", 1)]
    assert scene.history(scene.member, item) == [("created", 1), ("evidence_linked", 1)]
    work = json.loads(scene.export(scene.owner).content)["work"]
    assert [row["operation"] for row in work[0]["history"]] == ["created"]


def test_leaving_keeps_the_private_link_event_hidden(scene, setup):
    item = scene.task(scene.owner)
    scene.link(scene.member, item, "private")
    left = scene.client.post(
        scene.base + "/leave", json={"expected_version": 1}, headers=scene.member
    )
    assert left.status_code == 200, left.text
    assert scene.history(scene.owner, item) == [("created", 1)]
    with setup[0].engine.connect() as connection:
        kept = connection.execute(
            text(
                "SELECT count(*) FROM audit_events WHERE work_id=:w AND operation='evidence_linked'"
            ),
            {"w": item["id"]},
        ).scalar_one()
    assert kept == 1


def test_export_filters_before_its_caps(scene, monkeypatch):
    item = scene.task(scene.owner)
    for _ in range(2):
        current = scene.get(scene.member, item)
        assert scene.link(scene.member, current, "private").status_code == 200

    def task_rows(headers):
        response = scene.export(headers)
        assert response.status_code == 200
        return next(w for w in json.loads(response.content)["work"] if w["id"] == item["id"])

    owner_view = task_rows(scene.owner)
    assert owner_view["evidence"] == [] and owner_view["has_evidence"] is False
    assert [row["operation"] for row in owner_view["history"]] == ["created"]
    member_view = task_rows(scene.member)
    assert len(member_view["evidence"]) == 2
    assert [row["operation"] for row in member_view["history"]].count("evidence_linked") == 2

    monkeypatch.setattr(my_data, "EVIDENCE_LIMIT", 1)
    assert scene.export(scene.owner).status_code == 200
    assert scene.export(scene.member).status_code == 413
    monkeypatch.setattr(my_data, "EVIDENCE_LIMIT", 2000)
    monkeypatch.setattr(my_data, "HISTORY_LIMIT", 1)
    assert scene.export(scene.owner).status_code == 200
    assert scene.export(scene.member).status_code == 413


def test_migration_round_trip_and_refused_downgrade(setup, pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0021_write_limits")
        column = text("""SELECT count(*) FROM information_schema.columns
            WHERE table_name='audit_events' AND column_name='evidence_visibility'
            AND table_schema=current_schema()""")
        assert connection.execute(column).scalar_one() == 0
        command.upgrade(config, "head")
        assert connection.execute(column).scalar_one() == 1
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
            == "0022_evidence_event_audience"
        )
    service, workspace, _, users = setup
    insert = text("""INSERT INTO audit_events
        (id, workspace_id, work_id, actor_id, operation, to_status, version, evidence_visibility)
        VALUES (:id, :ws, :work, :actor, :op, 'open', 1, :vis)""")
    with engine.begin() as connection:
        work = connection.execute(
            text("""INSERT INTO work_items (id, workspace_id, creator_id, owner_id, kind, title,
                status, visibility) VALUES (:id, :ws, :u, :u, 'task', 'T', 'open', 'workspace')
                RETURNING id"""),
            {"id": uuid4(), "ws": workspace, "u": users["owner"]},
        ).scalar_one()
    for op, vis in (("created", "private"), ("evidence_linked", "bogus")):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                insert,
                {
                    "id": uuid4(),
                    "ws": workspace,
                    "work": work,
                    "actor": users["owner"],
                    "op": op,
                    "vis": vis,
                },
            )
    with engine.begin() as connection:
        connection.execute(
            insert,
            {
                "id": uuid4(),
                "ws": workspace,
                "work": work,
                "actor": users["owner"],
                "op": "evidence_linked",
                "vis": "summary_shared",
            },
        )
    with pytest.raises(IntegrityError) as refused, engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0021_write_limits")
    assert refused.value.orig.sqlstate == "23514"  # type: ignore[union-attr]
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
        )
        assert (
            connection.execute(
                text("SELECT count(*) FROM audit_events WHERE evidence_visibility IS NOT NULL")
            ).scalar_one()
            == 1
        )
