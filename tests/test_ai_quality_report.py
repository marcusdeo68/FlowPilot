"""The AI quality report (0123) on PostgreSQL: a person's own counts and money only."""

import json
from uuid import uuid4

import pytest
import test_ai_suggestions as ts
from fastapi.testclient import TestClient
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text

pytestmark = pytest.mark.postgres

ai_client = ts.ai_client
auth = ts.auth
REPORT = "/api/v2/ai/quality-report"
TABLES = (
    "ai_usage",
    "task_proposals",
    "proposal_events",
    "source_items",
    "reply_draft_events",
    "work_items",
)


def report(client, sign, subject="member", **params):
    response = client.get(REPORT, params=params, headers=auth(sign, subject))
    assert response.status_code == 200, response.text
    return response.json()


def usage(
    engine,
    user,
    *,
    prompt="tasks-v1",
    outcome: str | None = "proposed",
    age="1 hour",
    cost=100,
    latency=200,
    request=None,
    counts=None,
):
    settled = outcome is not None
    proposed, duplicate, ungrounded, not_task = counts or (None, None, None, None)
    with engine.begin() as c:
        c.execute(
            text("""INSERT INTO ai_usage (id, user_id, request_id, created_at, settled_at,
                model, prompt_version, reserved_microusd, cost_microusd, latency_ms, outcome,
                proposed, skipped_duplicate, skipped_ungrounded, skipped_not_task)
            VALUES (:id, :user, :request, statement_timestamp() - CAST(:age AS interval),
                CASE WHEN :settled THEN now() END, 'claude-haiku-5-5', :prompt, 5000,
                CASE WHEN :settled THEN CAST(:cost AS bigint) END,
                CASE WHEN :settled THEN CAST(:latency AS integer) END, :outcome,
                :proposed, :duplicate, :ungrounded, :not_task)"""),
            {
                "id": uuid4(),
                "user": user,
                "request": request or uuid4(),
                "age": age,
                "settled": settled,
                "prompt": prompt,
                "cost": cost,
                "latency": latency,
                "outcome": outcome,
                "proposed": proposed,
                "duplicate": duplicate,
                "ungrounded": ungrounded,
                "not_task": not_task,
            },
        )


def proposal(engine, workspace, owner, *, reference, candidate=0, age="1 minute"):
    """A suggestion planted directly: its source, the proposal and its `suggested` event."""
    source, proposal_id = uuid4(), uuid4()
    with engine.begin() as c:
        c.execute(
            text("""INSERT INTO source_items (id, workspace_id, owner_id, reference, summary,
                excerpt) VALUES (:id, :ws, :owner, :reference, 'Synthetic', 'Synthetic text')"""),
            {"id": source, "ws": workspace, "owner": owner, "reference": reference},
        )
        c.execute(
            text("""INSERT INTO task_proposals (id, workspace_id, source_id, owner_id, title,
                candidate) VALUES (:id, :ws, :source, :owner, 'TITLE-7f3a secret', :candidate)"""),
            {
                "id": proposal_id,
                "ws": workspace,
                "source": source,
                "owner": owner,
                "candidate": candidate,
            },
        )
        c.execute(
            text("""INSERT INTO proposal_events (workspace_id, proposal_id, actor_id, version,
                operation, created_at) VALUES (:ws, :id, :owner, 1, 'suggested',
                statement_timestamp() - CAST(:age AS interval))"""),
            {"ws": workspace, "id": proposal_id, "owner": owner, "age": age},
        )
    return proposal_id


def reply_events(engine, workspace, user, operations, *, age="1 hour"):
    draft = uuid4()
    with engine.begin() as c:
        for step, operation in enumerate(operations):
            c.execute(
                text("""INSERT INTO reply_draft_events (id, workspace_id, user_id, draft_id,
                    operation, occurred_at)
                VALUES (:id, :ws, :user, :draft, :operation, statement_timestamp()
                    - CAST(:age AS interval) + make_interval(secs => :step))"""),
                {
                    "id": uuid4(),
                    "ws": workspace,
                    "user": user,
                    "draft": draft,
                    "operation": operation,
                    "age": age,
                    "step": step,
                },
            )


def counts(engine):
    with engine.connect() as c:
        return {t: c.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES}


def test_an_empty_account_gets_zeros(ai_client):
    client, *_, sign, _, _ = ai_client
    body = report(client, sign)
    assert body["window"]["days"] == 30
    assert set(body) == {
        "window",
        "requests",
        "candidates",
        "suggestions",
        "reply_drafts",
        "cost",
        "latency_ms",
    }
    assert body["candidates"]["from_email"] == {
        "requests_counted": 0,
        "requests_unknown": 0,
        "candidates": 0,
        "proposed": 0,
        "duplicate": 0,
        "ungrounded": 0,
        "not_task": 0,
        "duplicate_rate": None,
        "ungrounded_rate": None,
        "not_task_rate": None,
    }
    assert set(body["requests"]) == {"notes", "email", "replies"}
    assert all(n == 0 for prompt in body["requests"].values() for n in prompt.values())
    assert body["suggestions"]["from_notes"] == {
        "created": 0,
        "accepted": 0,
        "dismissed": 0,
        "pending": 0,
        "edited_before_decision": 0,
        "median_seconds_to_decision": None,
    }
    assert body["reply_drafts"] == {
        "ai_filled": 0,
        "edited_after_fill": 0,
        "approved_after_fill": 0,
        "saved_after_fill": 0,
    }
    assert body["cost"] == {
        "currency": "USD",
        "window_microusd": 0,
        "this_month_microusd": 0,
        "monthly_budget_microusd": 5_000_000,
        "budget_is_shared": True,
    }
    assert body["latency_ms"] == {"count": 0, "p50": None, "p95": None}


def test_a_person_without_a_user_row_gets_zeros(ai_client):
    client, *_, sign, _, _ = ai_client
    body = report(client, sign, "nobody-yet")
    assert (
        body["cost"]["window_microusd"] == 0 and body["suggestions"]["from_email"]["created"] == 0
    )


def test_real_suggestions_are_counted_through_their_decisions(ai_client):
    client, workspace, _, _, sign, _, engine = ai_client
    ts.consent(client, sign)
    assert ts.suggest(client, workspace, sign).status_code == 200
    with engine.connect() as c:
        rows = (
            c.execute(text("SELECT id, version FROM task_proposals ORDER BY title"))
            .mappings()
            .all()
        )
    first, second = rows
    corrected = client.patch(
        f"/api/v2/workspaces/{workspace}/proposals/{first['id']}",
        json={"expected_version": first["version"], "title": "Book room 4", "due_date": None},
        headers=auth(sign),
    )
    assert corrected.status_code == 200, corrected.text
    for row, decision, version in (
        (first, "accept", corrected.json()["version"]),
        (second, "dismiss", second["version"]),
    ):
        reviewed = client.post(
            f"/api/v2/workspaces/{workspace}/proposals/{row['id']}/review",
            json={"expected_version": version, "decision": decision},
            headers=auth(sign),
        )
        assert reviewed.status_code == 200, reviewed.text
    before = counts(engine)

    body = report(client, sign)
    notes = body["suggestions"]["from_notes"]
    assert (notes["created"], notes["accepted"], notes["dismissed"], notes["pending"]) == (
        2,
        1,
        1,
        0,
    )
    assert notes["edited_before_decision"] == 1
    assert (
        notes["median_seconds_to_decision"] is not None and notes["median_seconds_to_decision"] >= 0
    )
    assert body["requests"]["notes"]["proposed"] == 1
    assert body["cost"]["window_microusd"] == 165 == body["cost"]["this_month_microusd"]
    assert body["latency_ms"]["count"] == 1
    # Nothing in the report names the text, a title or an identifier, and nothing changed.
    raw = json.dumps(body)
    assert ts.MARKER not in raw and "Book" not in raw and str(workspace) not in raw
    assert counts(engine) == before


def test_other_people_and_other_workspaces_are_never_counted(ai_client):
    client, workspace, other, users, sign, _, engine = ai_client
    for person in ("owner", "observer", "outsider"):
        usage(engine, users[person], cost=999)
    proposal(engine, workspace, users["owner"], reference="gmail:x", candidate=1)
    proposal(engine, other, users["outsider"], reference="gmail:y", candidate=1)
    reply_events(engine, workspace, users["owner"], ["ai_filled", "approved", "saved"])
    body = report(client, sign)
    assert body["cost"]["window_microusd"] == 0 == body["cost"]["this_month_microusd"]
    assert body["suggestions"]["from_email"]["created"] == 0
    assert body["reply_drafts"]["ai_filled"] == 0
    assert body["requests"]["notes"]["proposed"] == 0
    # The owner sees their own, which shows the rows were real.
    mine = report(client, sign, "owner")
    assert mine["cost"]["window_microusd"] == 999
    assert mine["suggestions"]["from_email"]["created"] == 1
    assert mine["reply_drafts"]["saved_after_fill"] == 1


def test_a_typed_ai_reference_without_a_real_request_is_not_counted(ai_client):
    client, workspace, _, users, sign, _, engine = ai_client
    me = users["member"]
    proposal(engine, workspace, me, reference=f"ai-suggestion:{uuid4()}:1")
    proposal(engine, workspace, me, reference="ai-suggestion:not-a-uuid:1")
    proposal(engine, workspace, me, reference="note:typed by hand")
    assert report(client, sign)["suggestions"]["from_notes"]["created"] == 0
    request = uuid4()
    usage(engine, me, request=request)
    proposal(engine, workspace, me, reference=f"ai-suggestion:{request}:1")
    assert report(client, sign)["suggestions"]["from_notes"]["created"] == 1


def test_outcomes_unsettled_requests_cost_and_the_window(ai_client):
    client, _, _, users, sign, _, engine = ai_client
    me = users["member"]
    usage(engine, me, prompt="email-v1", outcome="abstained", cost=40, latency=100)
    usage(engine, me, prompt="reply-v1", outcome="provider_error", cost=0, latency=300)
    usage(engine, me, outcome=None)  # a request still running, or lost: its reserve counts
    usage(engine, me, prompt="tasks-v0", outcome="proposed", cost=7)  # a retired prompt
    usage(engine, me, age="10 days", cost=11, latency=900)
    body = report(client, sign, days=7)
    assert body["window"]["days"] == 7
    assert body["requests"]["email"]["abstained"] == 1
    assert body["requests"]["replies"]["provider_error"] == 1
    assert body["requests"]["notes"]["unsettled"] == 1
    assert body["requests"]["notes"]["proposed"] == 0  # the 10-day-old one is outside
    assert body["cost"]["window_microusd"] == 40 + 0 + 5000 + 7
    assert body["latency_ms"]["count"] == 3  # settled rows in the window only
    assert body["latency_ms"]["p50"] == 200
    wide = report(client, sign, days=30)
    assert wide["requests"]["notes"]["proposed"] == 1
    assert wide["cost"]["window_microusd"] == 40 + 5000 + 7 + 11


def test_this_month_follows_utc_months(ai_client):
    client, _, _, users, sign, _, engine = ai_client
    me = users["member"]
    with engine.connect() as c:
        into_month = c.execute(
            text("""SELECT statement_timestamp()
                - (date_trunc('month', statement_timestamp() AT TIME ZONE 'UTC')
                   AT TIME ZONE 'UTC')""")
        ).scalar_one()
    seconds = int(into_month.total_seconds())
    usage(engine, me, age=f"{seconds + 60} seconds", cost=30)  # last month
    usage(engine, me, age=f"{max(seconds - 60, 0)} seconds", cost=50)  # this month
    body = report(client, sign, days=90)
    assert body["cost"]["window_microusd"] == 80
    # The older row is always last month; the newer one is at most a minute old, so in
    # the first minute of a month it is already this month's.
    assert body["cost"]["this_month_microusd"] == 50


def test_replies_the_ai_filled_and_what_happened_next(ai_client):
    client, workspace, _, users, sign, _, engine = ai_client
    me = users["member"]
    reply_events(engine, workspace, me, ["prepared", "ai_filled", "edited", "approved", "saved"])
    reply_events(engine, workspace, me, ["prepared", "ai_filled", "deleted"])
    reply_events(engine, workspace, me, ["prepared", "edited", "approved"])  # no AI text
    reply_events(engine, workspace, me, ["ai_filled", "approved"], age="40 days")
    assert report(client, sign)["reply_drafts"] == {
        "ai_filled": 2,
        "edited_after_fill": 1,
        "approved_after_fill": 1,
        "saved_after_fill": 1,
    }


def test_a_workspace_the_person_left_is_not_counted(ai_client):
    client, workspace, _, users, sign, _, engine = ai_client
    me = users["member"]
    proposal(engine, workspace, me, reference="gmail:z", candidate=2)
    reply_events(engine, workspace, me, ["ai_filled"])
    assert report(client, sign)["suggestions"]["from_email"]["created"] == 1
    with engine.begin() as c:
        c.execute(
            text("UPDATE memberships SET active=false WHERE workspace_id=:ws AND user_id=:me"),
            {"ws": workspace, "me": me},
        )
    body = report(client, sign)
    assert body["suggestions"]["from_email"]["created"] == 0
    assert body["reply_drafts"]["ai_filled"] == 0


def test_suggestions_older_than_the_window_are_left_out(ai_client):
    client, workspace, _, users, sign, _, engine = ai_client
    proposal(engine, workspace, users["member"], reference="gmail:old", candidate=1, age="10 days")
    assert report(client, sign, days=7)["suggestions"]["from_email"]["created"] == 0
    assert report(client, sign, days=11)["suggestions"]["from_email"]["created"] == 1


def test_with_ai_off_a_signed_in_tab_still_sees_its_history(setup, token_tools):
    service, _, _, users = setup
    config, verifier, sign = token_tools
    origin = "http://127.0.0.1"
    with service.engine.begin() as c:
        c.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    usage(service.engine, users["member"], cost=120)
    # No `ai=` argument: AI suggestions are off, as on a deployment that never enabled them.
    app = create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=origin)
    with TestClient(app, base_url=origin) as client:
        issued = client.post(
            "/api/v2/session",
            headers={"Authorization": f"Bearer {sign('member')}", "Origin": origin},
        )
        assert issued.status_code == 201
        csrf = issued.json()["csrf_token"]
        # A cookie request without the tab's CSRF token is refused, as for /ai/settings.
        assert client.get(REPORT).status_code == 401
        assert client.get(REPORT, headers={"X-CSRF-Token": "0" * 64}).status_code == 401
        answer = client.get(REPORT, headers={"X-CSRF-Token": csrf})
        assert answer.status_code == 200, answer.text
        assert answer.json()["cost"]["window_microusd"] == 120
        assert answer.json()["requests"]["notes"]["proposed"] == 1


def test_candidate_counts_rates_and_requests_without_counts(ai_client):
    client, _, _, users, sign, _, engine = ai_client
    me = users["member"]
    usage(engine, me, counts=(2, 1, 1, 0))
    usage(engine, me, outcome="none", counts=(0, 0, 1, 1))
    usage(engine, me, outcome="abstained", counts=(0, 0, 0, 0))
    usage(engine, me)  # settled before counts were stored: unknown, not zero
    usage(engine, me, outcome="provider_error")  # no candidates: neither counted nor unknown
    usage(engine, me, outcome=None)  # still running
    usage(engine, me, prompt="email-v1", counts=(1, 0, 0, 0))
    usage(engine, me, prompt="reply-v1", cost=1)  # replies have no candidates
    usage(engine, users["owner"], counts=(5, 0, 0, 0))  # someone else's
    usage(engine, me, outcome="none", age="40 days", counts=(0, 3, 0, 0))  # outside the window
    body = report(client, sign)
    assert body["candidates"]["from_notes"] == {
        "requests_counted": 3,
        "requests_unknown": 1,
        "candidates": 6,
        "proposed": 2,
        "duplicate": 1,
        "ungrounded": 2,
        "not_task": 1,
        "duplicate_rate": 0.167,
        "ungrounded_rate": 0.333,
        "not_task_rate": 0.167,
    }
    email = body["candidates"]["from_email"]
    assert (email["requests_counted"], email["candidates"], email["duplicate_rate"]) == (1, 1, 0.0)


@pytest.mark.parametrize("days", ["0", "91", "x", "1.5", "-3"])
def test_a_bad_window_is_a_generic_422(ai_client, days):
    client, *_, sign, _, _ = ai_client
    response = client.get(REPORT, params={"days": days}, headers=auth(sign))
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid AI suggestion request"}


def test_the_report_needs_a_signed_in_person(ai_client):
    client, *_ = ai_client
    assert client.get(REPORT).status_code == 401
