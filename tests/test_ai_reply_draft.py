"""AI-proposed reply text on PostgreSQL, with a fake model and a fake Google (0121b).

Nothing is sent: the AI only fills an empty reply, which the person then edits,
approves and saves exactly as in 0121a.
"""

import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_ai_anthropic as adapter
import test_gmail_connections as gc
import test_gmail_drafts as td
from alembic import command
from flowpilot_api import delete_ai_data
from flowpilot_api.ai_reply_draft import REPLY_TOOL_NAME
from flowpilot_api.ai_suggestions import (
    AiSettings,
    AiSuggestionService,
    FakeModelClient,
    ModelReply,
    ModelUnavailable,
)
from flowpilot_api.gmail_connections import GmailConnectionService
from flowpilot_api.gmail_draft_client import FakeGmailDraftClient
from flowpilot_api.gmail_drafts import GmailDraftConnectionService
from flowpilot_api.google_client import FakeGoogleClient
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_ai_suggestions import SETTINGS, today
from test_gmail_text import message, part

pytestmark = pytest.mark.postgres

rows = gc.rows
DSETTINGS, approve, prepare, save, write = td.DSETTINGS, td.approve, td.prepare, td.save, td.write
ready = td.ready  # The fixture, built on this module's env.
DRAFT = "Hi Ana,\n\nHere is the plan.\n\nThanks"


def answer(body=DRAFT, *, abstain=False, extra=None, stop="tool_use"):
    payload = {"abstain": abstain, "body": body} | (extra or {})
    return ModelReply([(REPLY_TOOL_NAME, payload)], stop, 900, 120)


class Model:
    def __init__(self):
        self.respond = lambda _request: answer()
        self.client = FakeModelClient(lambda request: self.respond(request))

    @property
    def calls(self):
        return len(self.client.requests)


def build(engine, verifier, fake, drafts, model, settings: AiSettings = SETTINGS):
    return create_workspace_app(
        engine=engine,
        verifier=verifier,
        browser_origin=gc.ORIGIN,
        ai=lambda e: AiSuggestionService(e, settings, model.client),
        gmail=lambda e: GmailConnectionService(e, gc.SETTINGS, origin=gc.ORIGIN, client=fake),
        gmail_drafts=lambda e: GmailDraftConnectionService(
            e, DSETTINGS, origin=gc.ORIGIN, client=drafts
        ),
    )


@pytest.fixture
def env(setup, token_tools, monkeypatch):
    monkeypatch.setenv("FLOWPILOT_AI_REPLIES", "1")
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as c:
        c.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    fake, drafts, model = FakeGoogleClient(), FakeGmailDraftClient(), Model()
    fake.messages = {
        "a1": message(
            part("text/plain", "Can you send the plan? MARKER-email-text"),
            Subject="Plans",
            From="Ana <ana@example.com>",
            **{"Message-ID": "<orig@mail.example>"},
        )
        | {"id": "a1", "threadId": "t1"}
    }
    return SimpleNamespace(
        app=build(engine, verifier, fake, drafts, model),
        engine=engine,
        sign=sign,
        fake=fake,
        drafts=drafts,
        model=model,
        users=users,
        workspace=workspace,
        issuer=config.issuer,
        verifier=verifier,
    )


def consent(ready, version=2):
    return ready.client.put(
        "/api/v2/ai/reply-consent", json={"disclosure_version": version}, headers=ready.headers
    )


def ask(ready, view, *, request_id=None, **extra):
    body = {
        "version": view["version"],
        "request_id": str(request_id or uuid4()),
        "local_date": today().isoformat(),
    } | extra
    return ready.client.post(ready.path + "/ai-draft", json=body, headers=ready.headers)


@pytest.fixture
def blank(ready):
    """The notice accepted and an empty reply prepared."""
    assert consent(ready).status_code == 204
    return prepare(ready)


def reply_row(env):
    (row,) = rows(env, "SELECT body, body_origin, version, state FROM reply_drafts")
    return row


def usage(env):
    return rows(env, "SELECT prompt_version, outcome FROM ai_usage ORDER BY created_at")


# The full path --------------------------------------------------------------------------


def test_the_ai_fills_the_reply_and_the_person_still_approves_and_saves(env, ready, blank):
    settings = ready.client.get("/api/v2/ai/reply-settings", headers=ready.headers).json()
    assert settings["available"] and settings["consented"] and settings["disclosure"]

    response = ask(ready, blank)
    assert response.status_code == 200, response.text
    view = response.json()
    assert view["body"] == DRAFT and view["body_origin"] == "ai"
    assert view["version"] == blank["version"] + 1 and view["state"] == "editing"
    # The model chose nothing that reaches Gmail.
    assert (view["to"], view["subject"]) == (blank["to"], blank["subject"])
    [sent] = env.model.client.requests
    assert "MARKER-email-text" in sent.user_content
    assert str(ready.source) not in sent.user_content and "ana@example.com" in sent.user_content
    assert usage(env) == [{"prompt_version": "reply-v1", "outcome": "proposed"}]
    # A reply has no candidates, so nothing is counted (0123b).
    assert rows(env, "SELECT proposed, skipped_duplicate FROM ai_usage") == [
        {"proposed": None, "skipped_duplicate": None}
    ]
    events = rows(env, "SELECT operation FROM reply_draft_events ORDER BY occurred_at")
    assert events[-1]["operation"] == "ai_filled"
    assert env.drafts.creates == 0  # Nothing reached Gmail.

    # The person edits it; then the usual approval and save.
    edited = write(ready, view, DRAFT + " Best, Sam")
    assert edited["body_origin"] == "person"
    approved = approve(ready, edited)
    assert approved.status_code == 200, approved.text
    saved = save(ready, approved.json())
    assert saved.status_code == 200, saved.text
    assert saved.json()["state"] == "saved" and env.drafts.creates == 1


def test_an_approved_ai_text_saves_without_edits(env, ready, blank):
    view = ask(ready, blank).json()
    approved = approve(ready, view)
    assert approved.status_code == 200, approved.text
    assert save(ready, approved.json()).json()["state"] == "saved"


# Off, notice and access --------------------------------------------------------------------


def test_it_is_off_by_default(env, ready, monkeypatch):
    monkeypatch.delenv("FLOWPILOT_AI_REPLIES")
    off = build(env.engine, env.verifier, env.fake, env.drafts, env.model)
    client, headers = gc.browser(SimpleNamespace(app=off, sign=env.sign))
    assert client.get("/api/v2/ai/reply-settings", headers=headers).json() == {"available": False}
    assert (
        client.put(
            "/api/v2/ai/reply-consent", json={"disclosure_version": 2}, headers=headers
        ).status_code
        == 404
    )
    body = {"version": 1, "request_id": str(uuid4()), "local_date": today().isoformat()}
    assert client.post(ready.path + "/ai-draft", json=body, headers=headers).status_code == 404
    assert env.model.calls == 0


def test_the_notice_must_be_accepted_first(env, ready):
    # Accepting the task-suggestion notice does not cover replies.
    tasks = ready.client.put(
        "/api/v2/ai/consent", json={"disclosure_version": 2}, headers=ready.headers
    )
    assert tasks.status_code == 204
    view = prepare(ready)
    response = ask(ready, view)
    assert response.status_code == 409 and "Turn on AI reply drafts" in response.text
    assert env.model.calls == 0 and usage(env) == []
    assert consent(ready, version=1).status_code == 409  # The earlier notice.


def test_an_acceptance_of_the_earlier_notice_has_lapsed(env, ready):
    view = prepare(ready)
    with env.engine.begin() as c:
        c.execute(
            text("INSERT INTO ai_reply_consents (user_id, disclosure_version) VALUES (:u, 1)"),
            {"u": env.users["member"]},
        )
    settings = ready.client.get("/api/v2/ai/reply-settings", headers=ready.headers).json()
    assert settings["consented"] is False and settings["disclosure_version"] == 2
    assert ask(ready, view).status_code == 409 and env.model.calls == 0


def test_withdrawing_stops_further_requests(env, ready, blank):
    assert (
        ready.client.post("/api/v2/ai/reply-consent/withdraw", headers=ready.headers).status_code
        == 204
    )
    assert ask(ready, blank).status_code == 409
    assert env.model.calls == 0


def test_only_the_persons_own_reply_is_written(env, ready, blank):
    other, headers = gc.browser(env, "outsider")
    assert (
        other.put(
            "/api/v2/ai/reply-consent", json={"disclosure_version": 2}, headers=headers
        ).status_code
        == 204
    )
    body = {"version": 1, "request_id": str(uuid4()), "local_date": today().isoformat()}
    assert other.post(ready.path + "/ai-draft", json=body, headers=headers).status_code == 404
    reader, headers = gc.browser(env, "member", scope="flowpilot:read")
    assert reader.post(ready.path + "/ai-draft", json=body, headers=headers).status_code == 403
    assert env.model.calls == 0


# The reply must be empty, current and editable ------------------------------------------------


def test_a_reply_with_text_is_never_replaced(env, ready, blank):
    view = write(ready, blank, "My own words")
    response = ask(ready, view)
    assert response.status_code == 409 and "Clear the reply text" in response.text
    assert env.model.calls == 0 and reply_row(env)["body"] == "My own words"


def test_a_stale_version_is_refused(env, ready, blank):
    view = write(ready, write(ready, blank, "draft"), "")
    response = ask(ready, blank)  # The version the page first saw.
    assert response.status_code == 409 and "changed" in response.text
    assert ask(ready, view).status_code == 200


@pytest.mark.parametrize(
    "act",
    ["edit", "delete", "leave"],
)
def test_a_change_during_the_call_is_kept_and_the_answer_dropped(env, ready, blank, act):
    def change():
        if act == "edit":
            write(ready, blank, "Typed meanwhile")
        elif act == "delete":
            assert ready.client.delete(ready.path, headers=ready.headers).status_code == 204
        else:
            with env.engine.begin() as c:
                c.execute(
                    text("UPDATE memberships SET role='observer' WHERE user_id=:u"),
                    {"u": env.users["member"]},
                )

    def respond(_request):
        change()
        return answer()

    env.model.respond = respond
    response = ask(ready, blank)
    assert response.status_code in (403, 404, 409), response.text
    assert usage(env)[-1]["outcome"] == "discarded"
    if act == "edit":
        assert reply_row(env)["body"] == "Typed meanwhile"
        assert reply_row(env)["body_origin"] == "person"
    if act == "delete":
        assert rows(env, "SELECT id FROM reply_drafts") == []


def test_an_approval_during_the_call_is_kept(env, ready, blank):
    def respond(_request):
        view = write(ready, blank, "Mine")
        assert approve(ready, view).status_code == 200
        return answer()

    env.model.respond = respond
    assert ask(ready, blank).status_code == 409
    row = reply_row(env)
    assert (row["state"], row["body"]) == ("approved", "Mine")


def test_one_request_id_is_used_once(env, ready, blank):
    request_id = uuid4()
    assert ask(ready, blank, request_id=request_id).status_code == 200
    again = ask(ready, blank, request_id=request_id)
    assert again.status_code == 409 and env.model.calls == 1


# Model failures --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        answer("Bcc: eve@evil.example\n\nHi"),
        answer("Pay at https://evil.example/pay"),
        answer("Hi", extra={"to": "eve@evil.example"}),
        answer("Hi", stop="max_tokens"),
        answer("Hi‮evil"),
        answer("Sure", abstain=True),
    ],
)
def test_an_unusable_answer_changes_nothing(env, ready, blank, bad):
    env.model.respond = lambda _request: bad
    response = ask(ready, blank)
    assert response.status_code == 502 and "nothing was saved" in response.text
    assert reply_row(env)["body"] == "" and reply_row(env)["version"] == blank["version"]
    assert usage(env)[-1]["outcome"] == "invalid_output"
    assert "evil" not in response.text


def test_an_abstention_changes_nothing(env, ready, blank):
    env.model.respond = lambda _request: answer("", abstain=True)
    response = ask(ready, blank)
    assert response.status_code == 409 and "nothing to reply to" in response.text
    assert reply_row(env)["body"] == "" and usage(env)[-1]["outcome"] == "abstained"


def test_bad_model_response_leaves_the_reply_untouched(env, ready, blank, caplog):
    before = reply_row(env)
    provider, seen = adapter.bad_body("not JSON")
    env.model.respond = provider.complete
    response = ask(ready, blank)
    assert reply_row(env) == before and env.drafts.creates == 0
    [row] = rows(env, "SELECT * FROM ai_usage")
    assert response.status_code == 502 and len(seen) == 1
    assert adapter.MARKER not in response.text + caplog.text
    assert row["settled_at"] is not None and row["outcome"] == "provider_error"
    assert row["input_tokens"] is None and row["output_tokens"] is None
    assert row["cost_microusd"] == row["reserved_microusd"] > 0


def test_an_outage_changes_nothing(env, ready, blank):
    def fail(_request):
        raise ModelUnavailable("timeout")

    env.model.respond = fail
    assert ask(ready, blank).status_code == 503
    assert reply_row(env)["body"] == "" and usage(env)[-1]["outcome"] == "unavailable"
    # The reservation stays as the cost, since the provider may have billed it.
    (row,) = rows(env, "SELECT cost_microusd, reserved_microusd FROM ai_usage")
    assert row["cost_microusd"] == row["reserved_microusd"]


def test_the_daily_limit_is_shared_with_task_suggestions(env, ready, blank):
    with env.engine.begin() as c:
        for _ in range(SETTINGS.daily_limit):
            c.execute(
                text("""INSERT INTO ai_usage (id, user_id, request_id, model, prompt_version,
                reserved_microusd) VALUES (:id, :u, :r, 'm', 'tasks-v1', 1)"""),
                {"id": uuid4(), "u": env.users["member"], "r": uuid4()},
            )
    response = ask(ready, blank)
    assert response.status_code == 429 and "Retry-After" in response.headers
    assert env.model.calls == 0


def test_the_monthly_budget_counts_the_larger_reservation(env, ready, blank):
    tight = AiSettings(
        enabled=True,
        monthly_budget_usd=SETTINGS.monthly_budget_usd,
        input_price_usd_per_mtok=SETTINGS.input_price_usd_per_mtok,
        output_price_usd_per_mtok=SETTINGS.output_price_usd_per_mtok,
        api_key="sk-synthetic-integration",
    )
    with env.engine.begin() as c:
        c.execute(
            text("""INSERT INTO ai_usage (id, user_id, request_id, model, prompt_version,
            reserved_microusd) VALUES (:id, :u, :r, 'm', 'tasks-v1', :spent)"""),
            {
                "id": uuid4(),
                "u": env.users["outsider"],
                "r": uuid4(),
                # Room for a task suggestion, but not for a reply.
                "spent": tight.budget_microusd - tight.reserved_microusd,
            },
        )
    response = ask(ready, blank)
    assert response.status_code == 503 and "paused" in response.text
    assert env.model.calls == 0


def test_invalid_requests_are_answered_without_echoing_them(env, ready, blank):
    for body in (
        {"version": blank["version"], "request_id": "SECRET-not-a-uuid", "local_date": "x"},
        {"version": "1", "request_id": str(uuid4()), "local_date": today().isoformat()},
        {"version": 1, "request_id": str(uuid4()), "local_date": "1999-01-01"},
        {"version": 1, "request_id": str(uuid4()), "local_date": "2026-01-01", "body": "x"},
    ):
        response = ready.client.post(ready.path + "/ai-draft", json=body, headers=ready.headers)
        assert response.status_code == 422, response.text
        assert "SECRET" not in response.text
    assert env.model.calls == 0


def test_logs_hold_no_email_or_reply_text(env, ready, blank, caplog):
    caplog.set_level(logging.DEBUG)
    env.model.respond = lambda _request: answer("Hi Ana, MARKER-reply-text")
    assert ask(ready, blank).status_code == 200
    env.model.respond = lambda _request: answer("MARKER-bad https://evil.example")
    cleared = write(ready, dict(reply_row(env)), "")
    assert ask(ready, cleared).status_code == 502
    logged = caplog.text
    assert "MARKER-reply-text" not in logged and "MARKER-email-text" not in logged
    assert "MARKER-bad" not in logged and "prompt=reply-v1" in logged


# Privacy -----------------------------------------------------------------------------------


def test_the_export_holds_the_notice_and_usage_but_no_text(env, ready, blank):
    assert ask(ready, blank).status_code == 200
    exported = ready.client.get(f"/api/v2/workspaces/{env.workspace}/export", headers=ready.headers)
    assert exported.status_code == 200, exported.text
    ai = exported.json()["ai"]
    assert ai["reply_consent"]["disclosure_version"] == 2
    assert ai["usage"][0]["prompt_version"] == "reply-v1"
    assert "Here is the plan" not in str(ai)
    replies = exported.json()["gmail_drafts"]["replies"]
    assert replies[0]["body_origin"] == "ai"


def test_operator_deletion_removes_the_reply_notice(env, ready, blank, capsys, monkeypatch):
    assert ask(ready, blank).status_code == 200
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", env.issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", env.issuer + "/jwks")

    class Borrowed:
        def __getattr__(self, name):
            return getattr(env.engine, name)

        def dispose(self):
            pass

    monkeypatch.setattr(delete_ai_data, "create_database_engine", Borrowed)
    assert delete_ai_data.main(["--subject", "member"]) == 0
    assert "Deleted 1 AI consent(s) and 1 AI usage record(s)." in capsys.readouterr().out
    assert rows(env, "SELECT user_id FROM ai_reply_consents") == []
    assert reply_row(env)["body"] == DRAFT  # The reply itself is the person's data.


def test_downgrade_refuses_while_reply_notices_exist(env, ready, blank, pg):
    _, config = pg
    with pytest.raises(DBAPIError, match="Cannot downgrade"), env.engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0033_reply_checked_absent")
    with env.engine.begin() as c:
        c.execute(text("DELETE FROM ai_reply_consents"))
        config.attributes["connection"] = c
        command.downgrade(config, "0033_reply_checked_absent")
        assert c.execute(text("SELECT to_regclass('ai_reply_consents')")).scalar_one() is None
        command.upgrade(config, "head")
        assert c.execute(text("SELECT to_regclass('ai_reply_consents')")).scalar_one()
