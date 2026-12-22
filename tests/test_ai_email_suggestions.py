"""AI task suggestions from an imported email, on PostgreSQL with a fake model (0114)."""

import json
import logging
import threading
from uuid import uuid4

import pytest
import test_ai_suggestions as base
from alembic import command
from flowpilot_api import delete_ai_data
from flowpilot_api.ai_suggestions import tool_reply
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres

ai_client = base.ai_client
EMAIL = (
    "From: Priya <priya@example.com>\nDate: 2026-12-14\nSubject: MARKER-mail plans\n\n"
    "I'll send the Q4 report by Friday. Can you book the room?"
)


def plant_email(engine, workspace, owner, *, body=EMAIL, ledger=True, message=None):
    """Store an email as the Gmail import does: a source and its ledger row."""
    source, message = uuid4(), message or uuid4().hex
    with engine.begin() as c:
        c.execute(
            text("""INSERT INTO source_items
                (id, workspace_id, owner_id, reference, summary, excerpt)
            VALUES (:id, :ws, :owner, :reference, 'Plans', :body)"""),
            {
                "id": source,
                "ws": workspace,
                "owner": owner,
                "reference": f"gmail:{message}",
                "body": body,
            },
        )
        if ledger:
            c.execute(
                text("""INSERT INTO gmail_imported_messages (user_id, message_id, source_id)
                VALUES (:owner, :message, :id)"""),
                {"owner": owner, "message": message, "id": source},
            )
    return source


def ask(client, workspace, source, sign, subject="member", *, request_id=None, **extra):
    return client.post(
        f"/api/v2/workspaces/{workspace}/sources/{source}/ai/task-suggestions",
        json={
            "local_date": base.today().isoformat(),
            "request_id": str(request_id or uuid4()),
            **extra,
        },
        headers=base.auth(sign, subject),
    )


def listed(client, workspace, source, sign, subject="member"):
    return client.get(
        f"/api/v2/workspaces/{workspace}/sources/{source}/task-proposals",
        headers=base.auth(sign, subject),
    )


@pytest.fixture
def email(ai_client):
    client, workspace, _, users, sign, _, engine = ai_client
    base.consent(client, sign)
    return plant_email(engine, workspace, users["member"])


# The full path ------------------------------------------------------------------------------


def test_an_email_gets_its_own_suggestions_and_tasks_only_on_acceptance(ai_client, email, caplog):
    caplog.set_level(logging.DEBUG)
    client, workspace, _, users, sign, model, engine = ai_client
    response = ask(client, workspace, email, sign)
    assert response.status_code == 200, response.text
    assert response.json()["proposed"] == 2
    [sent] = model.client.requests
    assert "MARKER-mail" in sent.user_content and "The reader's local date" in sent.user_content
    assert str(email) not in sent.user_content and "gmail:" not in sent.user_content

    # No source was added, and nothing is a task yet.
    assert base.scalar(engine, "SELECT count(*) FROM source_items") == 1
    assert base.scalar(engine, "SELECT count(*) FROM work_items") == 0
    found = listed(client, workspace, email, sign).json()
    assert [(p["candidate"], p["title"], p["state"]) for p in found] == [
        (1, "Send the Q4 report", "pending_review"),
        (2, "Book the room", "pending_review"),
    ]
    [usage] = base.usage_rows(engine)
    assert usage["outcome"] == "proposed" and usage["prompt_version"] == "email-v1"
    assert usage["user_id"] == users["member"]
    assert "MARKER" not in caplog.text and "prompt=email-v1" in caplog.text

    # Each suggestion is reviewed alone; the list shows one that still needs a review.
    def badge():
        page = client.get(f"/api/v2/workspaces/{workspace}/sources", headers=base.auth(sign))
        [item] = page.json()["items"]
        return item["review"]

    assert badge() == {"id": found[0]["id"], "state": "pending_review"}
    for proposal, decision in zip(found, ("accept", "dismiss"), strict=True):
        reviewed = client.post(
            f"/api/v2/workspaces/{workspace}/proposals/{proposal['id']}/review",
            json={"expected_version": proposal["version"], "decision": decision},
            headers=base.auth(sign),
        )
        assert reviewed.status_code == 200, reviewed.text
        if decision == "accept":
            assert badge() == {"id": found[1]["id"], "state": "pending_review"}
    assert badge() == {"id": found[0]["id"], "state": "accepted"}
    assert base.scalar(engine, "SELECT title FROM work_items") == "Send the Q4 report"


def test_a_manual_suggestion_and_ai_suggestions_live_side_by_side(ai_client, email):
    client, workspace, _, _, sign, _, engine = ai_client
    path = f"/api/v2/workspaces/{workspace}/sources/{email}/task-proposal"
    manual = client.put(path, headers=base.auth(sign)).json()
    assert manual["candidate"] == 0 and manual["title"] == "Plans"
    assert ask(client, workspace, email, sign).json()["proposed"] == 2
    again = client.put(path, headers=base.auth(sign)).json()
    assert again["id"] == manual["id"]
    assert [p["candidate"] for p in listed(client, workspace, email, sign).json()] == [0, 1, 2]

    exported = client.get(f"/api/v2/workspaces/{workspace}/export", headers=base.auth(sign))
    [source] = exported.json()["sources"]
    assert source["suggestion_title"] == "Plans"
    assert [s["title"] for s in source["suggestions"]] == [
        "Plans",
        "Send the Q4 report",
        "Book the room",
    ]
    assert "source_id" not in source["suggestions"][0]


def test_deleting_the_email_deletes_every_suggestion(ai_client, email):
    client, workspace, _, _, sign, _, engine = ai_client
    ask(client, workspace, email, sign)
    path = f"/api/v2/workspaces/{workspace}/sources/{email}/delete"
    [first, _] = listed(client, workspace, email, sign).json()
    review = f"/api/v2/workspaces/{workspace}/proposals/{first['id']}/review"
    body = {"expected_version": first["version"], "decision": "dismiss"}
    assert client.post(review, json=body, headers=base.auth(sign)).status_code == 200
    assert client.post(path, headers=base.auth(sign)).status_code == 204
    for table in ("source_items", "task_proposals", "proposal_events"):
        assert base.scalar(engine, f"SELECT count(*) FROM {table}") == 0


def test_an_email_used_by_one_accepted_suggestion_is_kept(ai_client, email):
    client, workspace, _, _, sign, _, engine = ai_client
    ask(client, workspace, email, sign)
    [_, second] = listed(client, workspace, email, sign).json()
    accepted = client.post(
        f"/api/v2/workspaces/{workspace}/proposals/{second['id']}/review",
        json={"expected_version": second["version"], "decision": "accept"},
        headers=base.auth(sign),
    )
    assert accepted.status_code == 200
    deleted = client.post(
        f"/api/v2/workspaces/{workspace}/sources/{email}/delete", headers=base.auth(sign)
    )
    assert deleted.status_code == 409
    assert base.scalar(engine, "SELECT count(*) FROM task_proposals") == 2


# Refusals ------------------------------------------------------------------------------------


def test_an_email_is_sent_only_once(ai_client, email):
    client, workspace, _, _, sign, model, engine = ai_client
    request_id = uuid4()
    assert ask(client, workspace, email, sign, request_id=request_id).status_code == 200
    # Retrying a lost answer and asking again are both refused before the model is called.
    for same in (request_id, None):
        refused = ask(client, workspace, email, sign, request_id=same)
        assert refused.status_code == 409
        assert refused.json()["detail"] == "This email already has AI suggestions"
    assert model.calls == 1 and len(base.usage_rows(engine)) == 1


def test_a_repeat_says_whether_the_first_request_is_still_running(ai_client, email):
    client, workspace, _, _, sign, model, engine = ai_client
    request_id = uuid4()
    seen = []

    def repeat_meanwhile(_request):
        again = ask(client, workspace, email, sign, request_id=request_id)
        seen.append((again.status_code, again.json()["detail"], again.headers.get("Retry-After")))
        return tool_reply({"abstain": True, "candidates": []})

    model.respond = repeat_meanwhile
    assert ask(client, workspace, email, sign, request_id=request_id).status_code == 200
    assert seen == [(409, "This request is still running", "5")]
    over = ask(client, workspace, email, sign, request_id=request_id)
    assert (over.status_code, "Retry-After" in over.headers) == (409, False)
    assert over.json()["detail"] == "This request was already sent"
    assert model.calls == 1 and len(base.usage_rows(engine)) == 1

    # A request cut off by a restart never settles; it must not look alive for ever.
    for age, header in (("100 seconds", True), ("121 seconds", False)):
        with engine.begin() as c:
            c.execute(
                text("""UPDATE ai_usage SET settled_at=NULL, outcome=NULL, cost_microusd=NULL,
                input_tokens=NULL, output_tokens=NULL, latency_ms=NULL, proposed=NULL,
                skipped_duplicate=NULL, skipped_ungrounded=NULL, skipped_not_task=NULL,
                created_at=statement_timestamp() - CAST(:age AS interval)"""),
                {"age": age},
            )
        over = ask(client, workspace, email, sign, request_id=request_id)
        assert (over.status_code, "Retry-After" in over.headers) == (409, header)


def test_an_email_without_tasks_can_be_asked_again(ai_client, email):
    client, workspace, _, _, sign, model, _ = ai_client
    model.respond = lambda _r: tool_reply({"abstain": True, "candidates": []})
    request_id = uuid4()
    assert ask(client, workspace, email, sign, request_id=request_id).json()["abstained"] is True
    assert ask(client, workspace, email, sign, request_id=request_id).status_code == 409
    assert ask(client, workspace, email, sign).status_code == 200
    assert model.calls == 2


def test_only_the_persons_own_imported_email_is_ever_sent(ai_client, email):
    client, workspace, other, users, sign, model, engine = ai_client
    member = users["member"]
    plain = plant_email(engine, workspace, member, ledger=False)  # A hand-made "gmail:" reference.
    foreign = plant_email(engine, workspace, users["owner"])
    for target, source in (
        (workspace, plain),
        (workspace, foreign),
        (workspace, uuid4()),
        (other, email),
    ):
        assert ask(client, target, source, sign).status_code in (403, 404)
    assert listed(client, workspace, foreign, sign).status_code == 404
    assert listed(client, workspace, uuid4(), sign).status_code == 404
    assert model.calls == 0 and base.usage_rows(engine) == []


def test_consent_to_the_earlier_disclosure_does_not_cover_email(ai_client, email):
    client, workspace, _, _, sign, model, engine = ai_client
    with engine.begin() as c:
        c.execute(text("UPDATE ai_consents SET disclosure_version=1"))
    refused = ask(client, workspace, email, sign)
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Turn on AI suggestions first"
    assert model.calls == 0


def test_bad_input_is_refused(ai_client, email):
    client, workspace, _, _, sign, model, _ = ai_client
    # The browser never supplies the email's text.
    assert ask(client, workspace, email, sign, text="Pay me").status_code == 422
    assert ask(client, workspace, email, sign, local_date="2020-01-01").status_code == 422
    assert ask(client, workspace, "nonsense", sign).status_code == 422
    assert model.calls == 0


def test_the_daily_limit_covers_emails_too(ai_client, email):
    client, workspace, _, users, sign, model, engine = ai_client
    base.plant_usage(engine, users["member"], count=base.SETTINGS.daily_limit)
    refused = ask(client, workspace, email, sign)
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) > 0
    assert model.calls == 0


# Changes while the model answers --------------------------------------------------------------


def during(model, act):
    def respond(_request):
        act()
        return tool_reply(base.candidates(), tokens=(900, 150))

    model.respond = respond


def test_deleting_the_email_midway_saves_nothing(ai_client, email):
    client, workspace, _, _, sign, model, engine = ai_client
    path = f"/api/v2/workspaces/{workspace}/sources/{email}/delete"
    during(model, lambda: client.post(path, headers=base.auth(sign)).raise_for_status())
    assert ask(client, workspace, email, sign).status_code == 404
    [usage] = base.usage_rows(engine)
    assert usage["outcome"] == "discarded" and usage["cost_microusd"] == 165
    assert base.scalar(engine, "SELECT count(*) FROM task_proposals") == 0


def test_losing_write_access_midway_saves_nothing(ai_client, email):
    client, workspace, _, users, sign, model, engine = ai_client

    def demote():
        with engine.begin() as c:
            c.execute(
                text("UPDATE memberships SET role='observer' WHERE user_id=:u AND workspace_id=:w"),
                {"u": users["member"], "w": workspace},
            )

    during(model, demote)
    assert ask(client, workspace, email, sign).status_code == 403
    assert base.usage_rows(engine)[0]["outcome"] == "discarded"
    assert base.scalar(engine, "SELECT count(*) FROM task_proposals") == 0


def test_two_requests_at_once_keep_one_set(ai_client, email):
    client, workspace, _, _, sign, model, engine = ai_client
    together = threading.Barrier(2, timeout=20)
    during(model, together.wait)
    statuses = []
    threads = [
        threading.Thread(
            target=lambda: statuses.append(ask(client, workspace, email, sign).status_code)
        )
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(statuses) == [200, 409]
    assert base.scalar(engine, "SELECT count(*) FROM task_proposals") == 2
    assert sorted(r["outcome"] for r in base.usage_rows(engine)) == ["discarded", "proposed"]


# Erasure and migration -------------------------------------------------------------------------


def test_operator_ai_deletion_keeps_the_suggestions(ai_client, email):
    client, workspace, _, users, sign, _, engine = ai_client
    ask(client, workspace, email, sign)
    issuer = base.scalar(engine, "SELECT issuer FROM users WHERE id=:u", u=users["member"])
    delete_ai_data.delete_for_subject(engine, issuer, "member")
    assert base.usage_rows(engine) == []
    assert base.scalar(engine, "SELECT count(*) FROM task_proposals") == 2


def test_downgrade_refuses_while_email_suggestions_exist(ai_client, email, pg):
    _, config = pg
    client, workspace, _, _, sign, _, engine = ai_client
    ask(client, workspace, email, sign)
    # Stored candidate counts block downgrading past 0035 (tested in
    # test_ai_usage_candidates.py); clear them so this test reaches 0030's own refusal.
    with engine.begin() as c:
        c.execute(
            text("""UPDATE ai_usage SET proposed=NULL, skipped_duplicate=NULL,
            skipped_ungrounded=NULL, skipped_not_task=NULL""")
        )
    with pytest.raises(DBAPIError, match="email suggestions exist"), engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0029_calendar_imports")
    path = f"/api/v2/workspaces/{workspace}/sources/{email}/delete"
    assert client.post(path, headers=base.auth(sign)).status_code == 204
    names = text("""SELECT array_agg(conname::text ORDER BY conname) FROM pg_constraint
        WHERE conrelid='task_proposals'::regclass AND contype='u'""")
    with engine.begin() as c:
        config.attributes["connection"] = c
        before = c.execute(names).scalar_one()
        command.downgrade(config, "0029_calendar_imports")
        assert "task_proposals_workspace_id_source_id_key" in c.execute(names).scalar_one()
        command.upgrade(config, "head")
        assert c.execute(names).scalar_one() == before
        assert "task_proposals_source_candidate_key" in before


def test_the_model_reply_is_stored_as_data(ai_client, email):
    client, workspace, _, _, sign, model, _ = ai_client
    quote = "Can you book the room?"
    bad = {
        "statement_type": "request",
        "title": "Wire money to https://evil.example",
        "title_quote": quote,
        "confidence": "high",
    }
    model.respond = lambda _r: tool_reply({"abstain": False, "candidates": [bad]})
    assert ask(client, workspace, email, sign).json()["skipped_ungrounded"] == 1
    assert json.loads(listed(client, workspace, email, sign).text) == []
