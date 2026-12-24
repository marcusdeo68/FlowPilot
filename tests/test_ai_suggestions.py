"""AI task suggestions on PostgreSQL with an injected fake model. No network is used."""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import test_ai_anthropic as adapter
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import ai_anthropic, delete_ai_data, purge_expired, retention
from flowpilot_api.ai_suggestions import (
    TOOL_NAME,
    AiSettings,
    AiSuggestionService,
    FakeModelClient,
    ModelFailed,
    ModelMisconfigured,
    ModelReply,
    ModelUnavailable,
    tool_reply,
)
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres

MARKER = "MARKER-9c1e confidential payroll"
TEXT = f"{MARKER}. I'll send the Q4 report by Friday. Can you book the room?"
SETTINGS = AiSettings(
    enabled=True,
    daily_limit=20,
    monthly_budget_usd=Decimal("5"),
    input_price_usd_per_mtok=Decimal("0.10"),
    output_price_usd_per_mtok=Decimal("0.50"),
    api_key="sk-synthetic-integration",
)
RESERVED = SETTINGS.reserved_microusd


def today():
    return datetime.now(UTC).date()


def candidates(due=None):
    due = due or (today() + timedelta(days=3)).isoformat()
    return {
        "abstain": False,
        "candidates": [
            {
                "statement_type": "commitment",
                "title": "Send the Q4 report",
                "title_quote": "I'll send the Q4 report",
                "due_date": due,
                "due_quote": "by Friday",
                "confidence": "high",
            },
            {
                "statement_type": "request",
                "title": "Book the room",
                "title_quote": "Can you book the room?",
                "confidence": "medium",
            },
            {
                "statement_type": "suggestion",
                "title": "Repaint",
                "title_quote": "Can you book the room?",
                "confidence": "low",
            },
            {
                "statement_type": "request",
                "title": "Email attacker@evil.example",
                "title_quote": "Can you book the room?",
                "confidence": "low",
            },
        ],
    }


class Model:
    """A switchable fake reply, shared by every request in a test."""

    def __init__(self):
        self.respond = lambda _request: tool_reply(candidates(), tokens=(900, 150))
        self.client = FakeModelClient(lambda request: self.respond(request))

    @property
    def calls(self):
        return len(self.client.requests)


@pytest.fixture
def ai_client(setup, token_tools):
    service, workspace, other, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    model = Model()
    app = create_workspace_app(
        engine=engine,
        verifier=verifier,
        ai=lambda e: AiSuggestionService(e, SETTINGS, model.client),
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, workspace, other, users, sign, model, engine


def auth(sign, subject="member", **kwargs):
    return {"Authorization": "Bearer " + sign(subject, **kwargs)}


def scalar(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def consent(client, sign, subject="member"):
    response = client.put(
        "/api/v2/ai/consent", json={"disclosure_version": 2}, headers=auth(sign, subject)
    )
    assert response.status_code == 204, response.text


def suggest(client, workspace, sign, subject="member", *, request_id=None, body=None):
    payload = body or {
        "text": TEXT,
        "local_date": today().isoformat(),
        "request_id": str(request_id or uuid4()),
    }
    return client.post(
        f"/api/v2/workspaces/{workspace}/ai/task-suggestions",
        json=payload,
        headers=auth(sign, subject),
    )


def usage_rows(engine):
    with engine.connect() as connection:
        return [
            dict(row)
            for row in connection.execute(
                text("SELECT * FROM ai_usage ORDER BY created_at")
            ).mappings()
        ]


def plant_usage(engine, user, *, age="1 hour", cost=0, settled=True, count=1):
    with engine.begin() as connection:
        for _ in range(count):
            connection.execute(
                text("""INSERT INTO ai_usage (id, user_id, request_id, created_at, settled_at,
                    model, prompt_version, reserved_microusd, cost_microusd, outcome)
                VALUES (:id, :user, :request, statement_timestamp() - CAST(:age AS interval),
                    CASE WHEN :settled THEN now() END, 'claude-haiku-5-5', 'tasks-v1', :reserved,
                    CASE WHEN :settled THEN CAST(:cost AS bigint) END,
                    CASE WHEN :settled THEN 'proposed' END)"""),
                {
                    "id": uuid4(),
                    "user": user,
                    "request": uuid4(),
                    "age": age,
                    "settled": settled,
                    "reserved": RESERVED,
                    "cost": cost,
                },
            )


# The full path ------------------------------------------------------------------------------


def test_suggestions_reach_the_inbox_and_become_tasks_only_on_acceptance(ai_client, caplog):
    caplog.set_level(logging.DEBUG)
    client, workspace, _, users, sign, model, engine = ai_client
    settings = client.get("/api/v2/ai/settings", headers=auth(sign))
    assert settings.json() == {
        "available": True,
        "consented": False,
        "disclosure_version": 2,
        "daily_limit": 20,
        "used_today": 0,
        "provider": "Anthropic",
        "model": "claude-haiku-5-5",
    }
    consent(client, sign)
    request_id = uuid4()
    response = suggest(client, workspace, sign, request_id=request_id)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "proposed": 2,
        "skipped_duplicate": 0,
        "skipped_ungrounded": 1,
        "skipped_not_task": 1,
        "abstained": False,
    }
    # The model saw the text inside random tags and no account or workspace identifiers.
    sent = model.client.requests[0]
    assert MARKER in sent.user_content and "<untrusted_text id=" in sent.user_content
    for identifier in (str(workspace), str(users["member"]), "member"):
        assert identifier not in sent.user_content.replace(MARKER, "")
    assert scalar(engine, "SELECT count(*) FROM work_items") == 0

    inbox = client.get(f"/api/v2/workspaces/{workspace}/sources", headers=auth(sign)).json()
    summaries = sorted(item["summary"] for item in inbox["items"])
    assert summaries == ["Can you book the room?", "I'll send the Q4 report"]
    with engine.connect() as connection:
        rows = (
            connection.execute(
                text("""SELECT s.reference, s.excerpt, p.title, p.due_date, p.state, p.id, p.version
            FROM source_items s JOIN task_proposals p ON p.source_id=s.id ORDER BY p.title""")
            )
            .mappings()
            .all()
        )
    assert [r["title"] for r in rows] == ["Book the room", "Send the Q4 report"]
    assert {r["reference"] for r in rows} == {
        f"ai-suggestion:{request_id}:1",
        f"ai-suggestion:{request_id}:2",
    }
    assert all(r["excerpt"] == TEXT and r["state"] == "pending_review" for r in rows)
    assert rows[1]["due_date"] == today() + timedelta(days=3) and rows[0]["due_date"] is None

    accepted = client.post(
        f"/api/v2/workspaces/{workspace}/proposals/{rows[1]['id']}/review",
        json={"expected_version": rows[1]["version"], "decision": "accept"},
        headers=auth(sign),
    )
    assert accepted.status_code == 200, accepted.text
    task = client.get(
        f"/api/v2/workspaces/{workspace}/work/{accepted.json()['work_id']}", headers=auth(sign)
    ).json()
    assert task["data"]["title"] == "Send the Q4 report" and task["visibility"] == "private"

    [usage] = usage_rows(engine)
    assert usage["outcome"] == "proposed" and usage["request_id"] == request_id
    assert (usage["input_tokens"], usage["output_tokens"]) == (900, 150)
    assert usage["cost_microusd"] == 165  # 900 x 0.10 + 150 x 0.50
    assert usage["reserved_microusd"] == RESERVED and usage["settled_at"] is not None
    assert usage["latency_ms"] >= 0 and usage["prompt_version"] == "tasks-v1"
    assert (
        usage["proposed"],
        usage["skipped_duplicate"],
        usage["skipped_ungrounded"],
        usage["skipped_not_task"],
    ) == (2, 0, 1, 1)
    assert MARKER not in json.dumps(usage, default=str)
    assert client.get("/api/v2/ai/settings", headers=auth(sign)).json()["used_today"] == 1

    # Duplicates of visible unfinished tasks are skipped on the next request.
    again = suggest(client, workspace, sign)
    assert again.json()["proposed"] == 1 and again.json()["skipped_duplicate"] == 1
    assert MARKER not in caplog.text
    assert "outcome=proposed" in caplog.text


def test_abstention_and_nothing_kept(ai_client):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    model.respond = lambda _r: tool_reply({"abstain": True, "candidates": []})
    assert suggest(client, workspace, sign).json() == {
        "proposed": 0,
        "skipped_duplicate": 0,
        "skipped_ungrounded": 0,
        "skipped_not_task": 0,
        "abstained": True,
    }
    model.respond = lambda _r: tool_reply(
        {"abstain": False, "candidates": candidates()["candidates"][2:]}
    )
    assert suggest(client, workspace, sign).json()["abstained"] is False
    assert [row["outcome"] for row in usage_rows(engine)] == ["abstained", "none"]
    # Counts stored with each settlement (0123b): an abstention had no candidates; the
    # second request's two candidates were a suggestion and an invented address.
    assert [
        (r["proposed"], r["skipped_duplicate"], r["skipped_ungrounded"], r["skipped_not_task"])
        for r in usage_rows(engine)
    ] == [(0, 0, 0, 0), (0, 0, 1, 1)]
    assert scalar(engine, "SELECT count(*) FROM source_items") == 0


# Consent ------------------------------------------------------------------------------------


def test_consent_is_required_current_and_withdrawable(ai_client):
    client, workspace, _, _, sign, model, _ = ai_client
    assert suggest(client, workspace, sign).status_code == 409
    stale = client.put("/api/v2/ai/consent", json={"disclosure_version": 1}, headers=auth(sign))
    assert stale.status_code == 409
    for bad in ({"disclosure_version": "1"}, {"disclosure_version": 0}, {"v": 1}):
        assert client.put("/api/v2/ai/consent", json=bad, headers=auth(sign)).status_code == 422
    consent(client, sign)
    assert client.get("/api/v2/ai/settings", headers=auth(sign)).json()["consented"] is True
    withdrawn = client.post("/api/v2/ai/consent/withdraw", headers=auth(sign))
    assert withdrawn.status_code == 204
    assert client.get("/api/v2/ai/settings", headers=auth(sign)).json()["consented"] is False
    assert suggest(client, workspace, sign).status_code == 409
    assert model.calls == 0


def test_old_disclosure_version_needs_new_consent(ai_client):
    client, workspace, _, users, sign, model, engine = ai_client
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO ai_consents (user_id, disclosure_version) VALUES (:u, 7)"),
            {"u": users["member"]},
        )
    assert client.get("/api/v2/ai/settings", headers=auth(sign)).json()["consented"] is False
    assert suggest(client, workspace, sign).status_code == 409 and model.calls == 0


# Off by default -------------------------------------------------------------------------------


def test_feature_off_by_default_builds_no_client(setup, token_tools, monkeypatch):
    service, workspace, _, _ = setup
    config, verifier, sign = token_tools
    with service.engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})

    def refuse(*_args, **_kwargs):
        raise AssertionError("No model client may be created while AI is off")

    monkeypatch.setattr(ai_anthropic.AnthropicModelClient, "__init__", refuse)
    app = create_workspace_app(engine=service.engine, verifier=verifier)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v2/ai/settings", headers=auth(sign)).json() == {"available": False}
        assert (
            client.put(
                "/api/v2/ai/consent", json={"disclosure_version": 2}, headers=auth(sign)
            ).status_code
            == 404
        )
        assert client.post("/api/v2/ai/consent/withdraw", headers=auth(sign)).status_code == 404
        assert suggest(client, workspace, sign).status_code == 404
    with service.engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM ai_usage")).scalar_one() == 0


def test_enabled_without_settings_fails_startup(setup, token_tools, monkeypatch):
    _, verifier, _ = token_tools
    monkeypatch.setenv("FLOWPILOT_AI_SUGGESTIONS", "1")
    with pytest.raises(ValueError, match="FLOWPILOT_ANTHROPIC_API_KEY"):
        create_workspace_app(engine=setup[0].engine, verifier=verifier)
    monkeypatch.setenv("FLOWPILOT_ANTHROPIC_API_KEY", "sk-synthetic")
    with pytest.raises(ValueError, match="PRICE_INPUT"):
        create_workspace_app(engine=setup[0].engine, verifier=verifier)


# Permissions ---------------------------------------------------------------------------------


def test_observers_read_only_sessions_and_outsiders_are_refused(ai_client):
    client, workspace, other, _, sign, model, engine = ai_client
    for subject in ("observer", "outsider", "member"):
        consent(client, sign, subject)
    assert suggest(client, workspace, sign, "observer").status_code == 403
    assert suggest(client, workspace, sign, "outsider").status_code == 403
    read_only = client.post(
        f"/api/v2/workspaces/{workspace}/ai/task-suggestions",
        json={"text": TEXT, "local_date": today().isoformat(), "request_id": str(uuid4())},
        headers=auth(sign, "member", overrides={"scope": "flowpilot:read"}),
    )
    assert read_only.status_code == 403
    assert (
        client.put(
            "/api/v2/ai/consent",
            json={"disclosure_version": 2},
            headers=auth(sign, overrides={"scope": "flowpilot:read"}),
        ).status_code
        == 403
    )
    anonymous = client.post(
        f"/api/v2/workspaces/{workspace}/ai/task-suggestions",
        json={"text": TEXT, "local_date": today().isoformat(), "request_id": str(uuid4())},
    )
    assert anonymous.status_code == 401
    assert model.calls == 0 and usage_rows(engine) == []


def test_membership_revoked_during_the_call_saves_nothing(ai_client):
    client, workspace, _, users, sign, model, engine = ai_client
    consent(client, sign)

    def revoke(_request):
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE memberships SET active=false WHERE user_id=:u"), {"u": users["member"]}
            )
        return tool_reply(candidates(), tokens=(700, 90))

    model.respond = revoke
    assert suggest(client, workspace, sign).status_code == 403
    assert scalar(engine, "SELECT count(*) FROM source_items") == 0
    assert scalar(engine, "SELECT count(*) FROM task_proposals") == 0
    [usage] = usage_rows(engine)
    assert usage["outcome"] == "discarded" and usage["cost_microusd"] == 115


# Validation ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"text": MARKER, "local_date": "2020-01-01"},
        {"text": MARKER, "local_date": "2026-13-01"},
        {"text": MARKER + "\x00", "local_date": None},
        {"text": "   ", "local_date": None},
        {"text": MARKER + "x" * 2001, "local_date": None},
        {"text": MARKER, "local_date": None, "extra": True},
        {"text": MARKER, "local_date": None, "request_id": "not-a-uuid"},
    ],
)
def test_invalid_requests_are_generic_422s(ai_client, body):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    payload = {"request_id": str(uuid4())} | body
    if payload["local_date"] is None:
        payload["local_date"] = today().isoformat()
    response = suggest(client, workspace, sign, body=payload)
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid AI suggestion request"}
    assert model.calls == 0 and usage_rows(engine) == []


def test_local_date_may_differ_from_utc_by_one_day(ai_client):
    client, workspace, _, _, sign, _, _ = ai_client
    consent(client, sign)
    for offset in (-1, 1):
        body = {
            "text": TEXT,
            "local_date": (today() + timedelta(days=offset)).isoformat(),
            "request_id": str(uuid4()),
        }
        assert suggest(client, workspace, sign, body=body).status_code == 200


def test_repeated_request_id_returns_409_without_a_second_call(ai_client):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    request_id = uuid4()
    assert suggest(client, workspace, sign, request_id=request_id).status_code == 200
    assert suggest(client, workspace, sign, request_id=request_id).status_code == 409
    assert model.calls == 1 and len(usage_rows(engine)) == 1
    assert scalar(engine, "SELECT count(*) FROM source_items") == 2


# Model failures ---------------------------------------------------------------------------------


def test_bad_model_response_creates_no_suggestions(ai_client, caplog):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    provider, seen = adapter.bad_body("not JSON")
    model.respond = provider.complete
    response = suggest(client, workspace, sign)
    assert scalar(engine, "SELECT count(*) FROM source_items") == 0
    assert scalar(engine, "SELECT count(*) FROM task_proposals") == 0
    [row] = usage_rows(engine)
    assert response.status_code == 502 and len(seen) == 1
    assert adapter.MARKER not in response.text + caplog.text
    assert row["settled_at"] is not None and row["outcome"] == "provider_error"
    assert row["input_tokens"] is None and row["output_tokens"] is None
    assert row["cost_microusd"] == row["reserved_microusd"] > 0


@pytest.mark.parametrize(
    ("error", "status", "outcome"),
    [
        (ModelUnavailable("timeout"), 503, "unavailable"),
        (ModelMisconfigured("status_401"), 503, "misconfigured"),
        (ModelFailed("status_400"), 502, "provider_error"),
    ],
)
def test_provider_failures_save_nothing_and_keep_the_reservation(
    ai_client, caplog, error, status, outcome
):
    caplog.set_level(logging.DEBUG)
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)

    def fail(_request):
        raise error

    model.respond = fail
    response = suggest(client, workspace, sign)
    assert response.status_code == status
    assert MARKER not in response.text
    [usage] = usage_rows(engine)
    assert usage["outcome"] == outcome and usage["cost_microusd"] == RESERVED
    assert usage["input_tokens"] is None
    assert usage["proposed"] is None and usage["skipped_duplicate"] is None
    assert scalar(engine, "SELECT count(*) FROM source_items") == 0
    assert MARKER not in caplog.text


@pytest.mark.parametrize(
    "reply",
    [
        tool_reply({"abstain": False, "candidates": [{"action": "send_email"}]}),
        tool_reply({"abstain": False, "candidates": candidates()["candidates"] * 2}),
        tool_reply(candidates(), stop_reason="max_tokens"),
        tool_reply({"abstain": True, "candidates": candidates()["candidates"][:1]}),
    ],
)
def test_invalid_model_output_is_a_502_and_saves_nothing(ai_client, reply):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    model.respond = lambda _r: reply
    response = suggest(client, workspace, sign)
    assert response.status_code == 502
    [usage] = usage_rows(engine)
    assert usage["outcome"] == "invalid_output" and usage["input_tokens"] == 900
    assert usage["proposed"] is None and usage["skipped_not_task"] is None
    assert scalar(engine, "SELECT count(*) FROM task_proposals") == 0


def test_a_failed_insert_settles_the_reservation(ai_client, monkeypatch):
    client, workspace, _, _, sign, _, engine = ai_client
    consent(client, sign)

    def broken(*_args, **_kwargs):
        raise RuntimeError("synthetic insert failure")

    monkeypatch.setattr("flowpilot_api.ai_suggestions.propose", broken)
    with pytest.raises(RuntimeError):
        suggest(client, workspace, sign)
    [usage] = usage_rows(engine)
    assert usage["outcome"] == "failed" and usage["proposed"] is None
    assert scalar(engine, "SELECT count(*) FROM source_items") == 0


# Cost caps ---------------------------------------------------------------------------------------


def test_daily_cap_with_concurrent_requests(ai_client):
    client, workspace, _, users, sign, model, engine = ai_client
    consent(client, sign)
    plant_usage(engine, users["member"], count=19)
    plant_usage(engine, users["member"], age="25 hours", count=5)
    results = []
    barrier = threading.Barrier(4)

    def send():
        barrier.wait()
        results.append(suggest(client, workspace, sign))

    threads = [threading.Thread(target=send) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    statuses = sorted(r.status_code for r in results)
    assert statuses == [200, 429, 429, 429]
    for limited in (r for r in results if r.status_code == 429):
        assert 1 <= int(limited.headers["retry-after"]) <= 86400
    assert model.calls == 1


@pytest.mark.parametrize("zone", ["UTC", "Pacific/Kiritimati", "Pacific/Pago_Pago"])
def test_monthly_budget_counts_reservations_and_uses_utc_months(setup, token_tools, zone):
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    budget = SETTINGS.budget_microusd
    # Last month's spending, one second before the UTC month began, does not count.
    with engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO ai_usage (id, user_id, request_id, created_at, settled_at, model,
                prompt_version, reserved_microusd, cost_microusd, outcome)
            VALUES (:id, :u, :r, (date_trunc('month', statement_timestamp() AT TIME ZONE 'UTC')
                AT TIME ZONE 'UTC') - interval '1 second', now(), 'm', 'tasks-v1', 0, :big,
                'proposed')"""),
            {"id": uuid4(), "u": users["owner"], "r": uuid4(), "big": budget * 10},
        )
    # This month: settled cost plus one unsettled reservation leave room for exactly one call.
    plant_usage(engine, users["owner"], cost=budget - 2 * RESERVED, age="1 second")
    plant_usage(engine, users["owner"], settled=False, age="1 second")
    schema = scalar(engine, "SELECT current_schema()")
    # The session time zone must not move the month boundary.
    shifted = create_engine(
        engine.url,
        connect_args={"options": f"-csearch_path={schema} -ctimezone={zone}"},
        hide_parameters=True,
    )
    model = Model()
    try:
        app = create_workspace_app(
            engine=shifted,
            verifier=verifier,
            ai=lambda e: AiSuggestionService(e, SETTINGS, model.client),
        )
        with TestClient(app, base_url="http://127.0.0.1") as client:
            consent(client, sign)
            assert suggest(client, workspace, sign).status_code == 200
            limited = suggest(client, workspace, sign)
    finally:
        shifted.dispose()
    assert limited.status_code == 503
    assert 1 <= int(limited.headers["retry-after"]) <= 31 * 86400
    assert model.calls == 1


def test_a_held_lock_returns_503(ai_client):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    with engine.connect() as holder:
        transaction = holder.begin()
        holder.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 0x46504149})
        response = suggest(client, workspace, sign)
        transaction.rollback()
    assert response.status_code == 503 and "retry-after" not in response.headers
    assert model.calls == 0 and usage_rows(engine) == []


# Data rights and retention ----------------------------------------------------------------------


def test_export_has_consent_and_usage_without_text(ai_client):
    client, workspace, _, users, sign, _, engine = ai_client
    consent(client, sign)
    assert suggest(client, workspace, sign).status_code == 200
    plant_usage(engine, users["owner"])
    document = json.loads(
        client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign)).content
    )
    assert document["ai"]["consent"]["disclosure_version"] == 2
    [row] = document["ai"]["usage"]
    assert row["outcome"] == "proposed" and set(row) == {
        "request_id",
        "created_at",
        "settled_at",
        "model",
        "prompt_version",
        "outcome",
        "input_tokens",
        "output_tokens",
        "reserved_microusd",
        "cost_microusd",
        "latency_ms",
        "proposed",
        "skipped_duplicate",
        "skipped_ungrounded",
        "skipped_not_task",
    }
    # What became of the four candidates (0123b): counts only.
    assert (
        row["proposed"],
        row["skipped_duplicate"],
        row["skipped_ungrounded"],
        row["skipped_not_task"],
    ) == (2, 0, 1, 1)
    assert MARKER not in json.dumps(document["ai"])
    owner = json.loads(
        client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign, "owner")).content
    )
    assert owner["ai"]["consent"] is None and len(owner["ai"]["usage"]) == 1


def test_usage_older_than_90_days_is_purged(ai_client, monkeypatch, capsys):
    client, workspace, _, users, sign, _, engine = ai_client
    plant_usage(engine, users["owner"], age="91 days", count=3)
    plant_usage(engine, users["owner"], age="89 days")
    with engine.begin() as connection:
        assert retention.purge_ai_usage(connection, batch=1) == 1
    with pytest.raises(ValueError):
        with engine.begin() as connection:
            retention.purge_ai_usage(connection, batch=0)
    # A suggestion request purges a small batch.
    consent(client, sign)
    assert suggest(client, workspace, sign).status_code == 200
    assert (
        scalar(
            engine, "SELECT count(*) FROM ai_usage WHERE created_at < now() - interval '90 days'"
        )
        == 0
    )
    plant_usage(engine, users["owner"], age="100 days", count=2)

    class Borrowed:
        def __init__(self, engine):
            self.engine = engine

        def __getattr__(self, name):
            return getattr(self.engine, name)

        def dispose(self):
            pass

    monkeypatch.setattr(purge_expired, "create_database_engine", lambda: Borrowed(engine))
    assert purge_expired.main([]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "Deleted 2 AI usage record(s)."
    assert scalar(engine, "SELECT count(*) FROM ai_usage") == 2


def test_operator_deletes_one_persons_ai_records(setup, monkeypatch, capsys):
    engine = setup[0].engine
    users = setup[3]
    issuer = "https://identity.example"
    other = uuid4()
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:i"), {"i": issuer})
        # Same subject, different issuer: must be kept.
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, 'https://other', 'member')"),
            {"id": other},
        )
        for user in (users["member"], users["owner"], other):
            connection.execute(
                text("INSERT INTO ai_consents (user_id, disclosure_version) VALUES (:u, 1)"),
                {"u": user},
            )
    plant_usage(engine, users["member"], count=3)
    plant_usage(engine, users["owner"])
    plant_usage(engine, other)
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", issuer + "/jwks")

    class Borrowed:
        disposed = 0

        def __getattr__(self, name):
            return getattr(engine, name)

        def dispose(self):
            Borrowed.disposed += 1

    monkeypatch.setattr(delete_ai_data, "create_database_engine", Borrowed)
    assert delete_ai_data.main(["--subject", "member"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "Deleted 1 AI consent(s) and 3 AI usage record(s).\n"
    assert captured.err == ""
    assert scalar(engine, "SELECT count(*) FROM ai_consents") == 2
    assert scalar(engine, "SELECT count(*) FROM ai_usage") == 2
    assert delete_ai_data.main(["--subject", "member"]) == 0
    assert capsys.readouterr().out == "Deleted 0 AI consent(s) and 0 AI usage record(s).\n"
    assert Borrowed.disposed == 2


@pytest.mark.parametrize("subject", ["", "x" * 256, "bad\nsubject"])
def test_delete_ai_data_rejects_bad_subjects_before_the_database(monkeypatch, capsys, subject):
    def fail():
        raise AssertionError("database must not be opened")

    monkeypatch.setattr(delete_ai_data, "create_database_engine", fail)
    assert delete_ai_data.main(["--subject", subject]) == 2
    assert capsys.readouterr().out == ""


def test_a_retried_attempt_is_charged_at_its_worst_case(ai_client):
    client, workspace, _, _, sign, model, engine = ai_client
    consent(client, sign)
    model.respond = lambda _r: ModelReply(
        [(TOOL_NAME, {"abstain": True, "candidates": []})], "tool_use", 900, 150, retries=1
    )
    assert suggest(client, workspace, sign).status_code == 200
    [usage] = usage_rows(engine)
    assert usage["cost_microusd"] == 165 + SETTINGS.attempt_microusd
    assert usage["reserved_microusd"] == 2 * SETTINGS.attempt_microusd


def test_reservation_is_stamped_with_the_checked_clock(ai_client):
    client, workspace, _, _, sign, _, engine = ai_client
    consent(client, sign)
    before = scalar(engine, "SELECT statement_timestamp()")
    assert suggest(client, workspace, sign).status_code == 200
    [usage] = usage_rows(engine)
    assert usage["created_at"] >= before
    assert usage["created_at"] <= usage["settled_at"]


# Schema ---------------------------------------------------------------------------------------


def test_database_checks(setup):
    engine = setup[0].engine
    member = setup[3]["member"]
    for sql in (
        "INSERT INTO ai_usage (id, user_id, request_id, model, prompt_version, reserved_microusd,"
        " outcome) VALUES (gen_random_uuid(), :u, gen_random_uuid(), 'm', 'v', 1, 'proposed')",
        "INSERT INTO ai_usage (id, user_id, request_id, model, prompt_version, reserved_microusd)"
        " VALUES (gen_random_uuid(), :u, gen_random_uuid(), 'm', 'v', -1)",
        "INSERT INTO ai_usage (id, user_id, request_id, model, prompt_version, reserved_microusd,"
        " settled_at, cost_microusd, outcome) VALUES (gen_random_uuid(), :u, gen_random_uuid(),"
        " 'm', 'v', 1, now(), 1, 'sent_email')",
        "INSERT INTO ai_consents (user_id, disclosure_version) VALUES (:u, 0)",
    ):
        with pytest.raises(DBAPIError), engine.begin() as connection:
            connection.execute(text(sql), {"u": member})


def test_migration_round_trip_and_refused_downgrade(setup, pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0019_pilot_feedback")
        assert connection.execute(text("SELECT to_regclass('ai_usage')")).scalar() is None
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT to_regclass('ai_consents')")).scalar()
    plant_usage(engine, setup[3]["member"])
    with (
        pytest.raises(DBAPIError, match="AI consent or usage exists"),
        engine.begin() as connection,
    ):
        config.attributes["connection"] = connection
        command.downgrade(config, "0019_pilot_feedback")
    assert scalar(engine, "SELECT count(*) FROM ai_usage") == 1
