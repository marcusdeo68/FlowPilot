"""Approved reply drafts on PostgreSQL with a fake Google (0121a). Nothing is sent."""

import base64
import email
import threading
import time
from email.policy import default
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

import pytest
import test_gmail_connections as gc
from alembic import command
from flowpilot_api import delete_gmail_draft_data, purge_expired
from flowpilot_api.gmail_connections import GmailConnectionService
from flowpilot_api.gmail_draft_client import (
    GMAIL_COMPOSE,
    CreatedDraft,
    DraftRefused,
    DraftUncertain,
    FakeGmailDraftClient,
)
from flowpilot_api.gmail_drafts import GmailDraftConnectionService, GmailDraftSettings
from flowpilot_api.gmail_import import _delete_old_source, purge_imported_sources
from flowpilot_api.google_client import (
    GOOGLE_ISSUER,
    FakeGoogleClient,
    GoogleNotFound,
    GoogleRejected,
    GoogleUnavailable,
)
from flowpilot_api.provider_connections import ProviderUnavailable
from flowpilot_api.reply_drafts import ReplyConflict, ReplyDraftService
from flowpilot_api.work_service import Principal
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_gmail_text import message, part
from test_slack_import import link

pytestmark = pytest.mark.postgres

ORIGIN = gc.ORIGIN
DRAFTS = "/api/v2/connections/gmaildraft"
DSETTINGS = GmailDraftSettings(True, gc.CLIENT_ID, gc.SECRET, gc.SETTINGS.keys)
rows = gc.rows


@pytest.fixture
def env(setup, token_tools):
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as c:
        c.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    fake, drafts = FakeGoogleClient(), FakeGmailDraftClient()
    fake.messages = {
        "a1": message(
            part("text/plain", "Can you send the plan?"),
            Subject="Plans",
            From="Ana <ana@example.com>",
            **{"Message-ID": "<orig@mail.example>"},
        )
        | {"id": "a1", "threadId": "t1"}
    }
    app = create_workspace_app(
        engine=engine,
        verifier=verifier,
        browser_origin=ORIGIN,
        gmail=lambda e: GmailConnectionService(e, gc.SETTINGS, origin=ORIGIN, client=fake),
        gmail_drafts=lambda e: GmailDraftConnectionService(
            e, DSETTINGS, origin=ORIGIN, client=drafts
        ),
    )
    return SimpleNamespace(
        app=app,
        engine=engine,
        sign=sign,
        fake=fake,
        drafts=drafts,
        users=users,
        workspace=workspace,
        issuer=config.issuer,
    )


def connect_drafts(client, headers):
    started = client.post(DRAFTS + "/start", json={"disclosure_version": 1}, headers=headers)
    assert started.status_code == 200, started.text
    state = gc.parse_qs(gc.urlsplit(started.json()["authorization_url"]).query)["state"][0]
    query = {"state": state, "code": gc.CODE, "scope": GMAIL_COMPOSE, "iss": GOOGLE_ISSUER}
    page = client.get(DRAFTS + "/callback?" + urlencode(query))
    assert page.status_code == 200, page.text
    return client.post(
        DRAFTS + "/complete",
        data=gc.hidden(page),
        headers={"Origin": ORIGIN},
        follow_redirects=False,
    )


@pytest.fixture
def ready(env):
    """Both connections, and one imported email."""
    client, headers = gc.browser(env)
    assert gc.connect(client, headers).status_code == 303
    assert connect_drafts(client, headers).status_code == 303
    imported = client.post(
        gc.BASE + "/import", json={"workspace_id": str(env.workspace)}, headers=headers
    )
    assert imported.json()["imported"] == 1, imported.text
    (source,) = rows(env, "SELECT id FROM source_items")
    path = f"/api/v2/workspaces/{env.workspace}/sources/{source['id']}/reply"
    return SimpleNamespace(client=client, headers=headers, path=path, source=source["id"])


def prepare(ready):
    made = ready.client.post(ready.path, headers=ready.headers)
    assert made.status_code == 201, made.text
    return made.json()


def write(ready, view, body="Here is the plan."):
    edited = ready.client.put(
        ready.path, json={"version": view["version"], "body": body}, headers=ready.headers
    )
    assert edited.status_code == 200, edited.text
    return edited.json()


def approve(ready, view):
    body = {"version": view["version"], "payload_sha256": view["payload_sha256"]}
    return ready.client.post(ready.path + "/approve", json=body, headers=ready.headers)


def save(ready, view, request_id=None):
    body = {
        "version": view["version"],
        "payload_sha256": view["payload_sha256"],
        "request_id": str(request_id or uuid4()),
    }
    return ready.client.post(ready.path + "/save", json=body, headers=ready.headers)


def approved(ready, body="Here is the plan."):
    view = write(ready, prepare(ready), body)
    answer = approve(ready, view)
    assert answer.status_code == 200, answer.text
    return answer.json()


def service(env, **options):
    return ReplyDraftService(
        env.engine,
        GmailConnectionService(env.engine, gc.SETTINGS, origin=ORIGIN, client=env.fake),
        GmailDraftConnectionService(env.engine, DSETTINGS, origin=ORIGIN, client=env.drafts),
        **options,
    )


def member(env):
    return Principal(env.issuer, "member")


def operations(env):
    return [
        r["operation"]
        for r in rows(env, "SELECT operation FROM reply_draft_events ORDER BY occurred_at")
    ]


def test_review_approve_and_save_exactly_one_draft(env, ready):
    view = prepare(ready)
    assert view | {"payload_sha256": None} == view | {
        "state": "editing",
        "version": 1,
        "account_email": "gmail-test@example.com",
        "to": "ana@example.com",
        "reply_to_differs": False,
        "subject": "Re: Plans",
        "body": "",
        "payload_sha256": None,
    }
    assert approve(ready, view).status_code == 409  # Nothing written yet.
    view = write(ready, view, "Here is the plan.\nBcc: x@evil.example")
    view = approve(ready, view).json()
    assert view["state"] == "approved" and view["approval_expires_at"]
    saved = save(ready, view)
    assert saved.status_code == 200, saved.text
    assert saved.json()["state"] == "saved" and saved.json()["threaded"] is True
    ((created, header),) = env.drafts.drafts
    parsed = email.message_from_bytes(base64.urlsafe_b64decode(env.drafts.raws[0]), policy=default)
    assert parsed["To"] == "ana@example.com" and parsed["Bcc"] is None
    assert parsed["In-Reply-To"] == "<orig@mail.example>" and created.thread_id == "t1"
    assert "Bcc: x@evil.example" in parsed.get_content()
    assert operations(env) == [
        "prepared",
        "edited",
        "approved",
        "save_started",
        "saved",
    ]
    assert ready.client.get(ready.path, headers=ready.headers).json()["state"] == "saved"
    assert write_status(ready, saved.json()) == 409  # A saved reply is final.


def write_status(ready, view):
    return ready.client.put(
        ready.path, json={"version": view["version"], "body": "x"}, headers=ready.headers
    ).status_code


def test_an_edit_after_approval_needs_a_new_approval(env, ready):
    view = approved(ready)
    changed = write(ready, view, "Something else")
    assert changed["state"] == "editing"
    assert save(ready, view).status_code == 409
    assert save(ready, changed).status_code == 409  # Not approved.
    assert env.drafts.creates == 0
    assert "approval_invalidated" in operations(env)


def test_a_payload_that_differs_from_the_approval_is_refused(env, ready):
    view = approved(ready)
    forged = view | {"payload_sha256": "0" * 64}
    assert save(ready, forged).status_code == 409
    assert approve(ready, write(ready, view) | {"payload_sha256": "f" * 64}).status_code == 409
    assert env.drafts.creates == 0


def test_an_expired_approval_is_refused(env, ready):
    view = write(ready, prepare(ready))
    short = service(env, approval_seconds=1)
    view = short.approve(
        member(env), env.workspace, ready.source, view["version"], view["payload_sha256"]
    )
    time.sleep(1.2)
    with pytest.raises(ReplyConflict, match="approval_expired"):
        short.save(
            member(env),
            env.workspace,
            ready.source,
            view["version"],
            view["payload_sha256"],
            uuid4(),
        )
    assert env.drafts.creates == 0


def test_the_same_request_again_never_calls_gmail_twice(env, ready):
    view = approved(ready)
    request_id = uuid4()
    first = save(ready, view, request_id)
    again = save(ready, view, request_id)
    assert first.json() == again.json() and env.drafts.creates == 1
    assert save(ready, view).status_code == 409  # Saved: a new request is refused.


def test_two_saves_at_once_create_one_draft(env, ready):
    view = approved(ready)
    entered, release = threading.Event(), threading.Event()

    def hold():
        entered.set()
        assert release.wait(20)

    env.drafts.on_create = hold
    results = []
    thread = threading.Thread(target=lambda: results.append(save(ready, view).status_code))
    thread.start()
    try:
        assert entered.wait(20)
        second = save(ready, view)
        assert second.status_code == 409 and second.headers["retry-after"] == "5"
        assert write_status(ready, view) == 409  # No edit while saving.
    finally:
        release.set()
        thread.join(20)
    assert results == [200] and env.drafts.creates == 1


def test_a_lost_answer_is_checked_in_gmail_not_repeated(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    lost = save(ready, view).json()
    assert lost["state"] == "uncertain" and lost["retry_after"] > 0
    early = ready.client.post(ready.path + "/verify", headers=ready.headers)
    assert early.status_code == 409 and int(early.headers["retry-after"]) > 0
    assert ready.client.delete(ready.path, headers=ready.headers).status_code == 409
    found = service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)
    assert found["state"] == "saved" and env.drafts.creates == 1
    assert operations(env)[-2:] == ["save_uncertain", "verified_present"]


def test_a_draft_that_was_never_made_can_be_saved_again(env, ready):
    view = approved(ready)
    env.drafts.create_error = DraftUncertain("timeout")
    assert save(ready, view).json()["state"] == "uncertain"
    quiet = service(env, quiet_seconds=0)
    assert quiet.verify(member(env), env.workspace, ready.source)["state"] == "failed"
    env.drafts.create_error = None
    view = approve(ready, ready.client.get(ready.path, headers=ready.headers).json()).json()
    assert save(ready, view).json()["state"] == "saved"
    assert env.drafts.creates == 2 and len(env.drafts.drafts) == 1


def test_a_retry_finds_an_earlier_draft_instead_of_making_another(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    assert save(ready, view).json()["state"] == "uncertain"
    env.drafts.lose_answer = False
    wrongly_absent(env)
    view = approve(ready, ready.client.get(ready.path, headers=ready.headers).json()).json()
    assert save(ready, view).json()["state"] == "saved"
    assert env.drafts.creates == 1 and len(env.drafts.drafts) == 1


def wrongly_absent(env):
    """As if Check Gmail had searched everything and wrongly found nothing."""
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE reply_drafts SET state='failed', last_outcome='absent',
            checked_absent=true""")
        )


def test_a_refusal_fails_and_an_unreachable_check_fails_the_save(env, ready):
    view = approved(ready)
    env.drafts.create_error = DraftRefused("status_400")
    assert save(ready, view).json()["state"] == "failed"
    wrongly_absent(env)  # A search runs before the next save.
    env.drafts.create_error = DraftUncertain("timeout")
    view = approve(ready, ready.client.get(ready.path, headers=ready.headers).json()).json()
    env.drafts.list_error = GoogleUnavailable("down")
    assert save(ready, view).json()["state"] == "failed"  # The check before saving failed.
    assert env.drafts.creates == 1


def test_a_failure_that_never_reached_gmail_saves_again_in_a_full_mailbox(env, ready):
    view = approved(ready)
    other_drafts(env, 40, "t9")  # Too many drafts for a complete search.
    env.drafts.refresh_error = GoogleUnavailable("down")
    assert save(ready, view).json()["state"] == "failed"
    env.drafts.refresh_error = None
    view = approve(ready, ready.client.get(ready.path, headers=ready.headers).json()).json()
    assert save(ready, view).json()["state"] == "saved"
    assert env.drafts.creates == 1


def test_a_save_that_never_finished_becomes_uncertain(env, ready):
    view = approved(ready)
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE reply_drafts SET state='saving', attempts=1,
            idempotency_key=gen_random_uuid(),
            attempt_started_at=clock_timestamp() - interval '5 minutes'""")
        )
    assert ready.client.get(ready.path, headers=ready.headers).json()["state"] == "uncertain"
    assert save(ready, view).status_code == 409


def test_deleting_the_email_during_a_save_records_nothing(env, ready):
    view = approved(ready)

    def delete_source():
        with env.engine.begin() as c:
            c.execute(text("DELETE FROM reply_drafts"))

    env.drafts.on_create = delete_source
    assert save(ready, view).status_code == 404
    assert rows(env, "SELECT * FROM reply_drafts") == []


def test_only_the_owner_of_an_imported_email_can_reply(env, ready):
    prepare(ready)
    for subject in ("owner", "observer", "outsider"):
        other, headers = gc.browser(env, subject)
        assert other.get(ready.path, headers=headers).status_code in (403, 404)
        assert other.post(ready.path, headers=headers).status_code in (403, 404)
    with env.engine.begin() as c:  # A hand-made source that only looks imported.
        source = c.execute(
            text("""INSERT INTO source_items (id, workspace_id, owner_id, reference, summary,
            excerpt) SELECT gen_random_uuid(), workspace_id, owner_id, 'gmail:a2', 'x', 'x'
            FROM source_items RETURNING id"""),
        ).scalar_one()
    fake = ready.path.replace(str(ready.source), str(source))
    assert ready.client.post(fake, headers=ready.headers).status_code == 404


def test_each_way_preparing_can_be_refused(env, ready):
    env.drafts.email = "someone-else@example.com"
    client, headers = gc.browser(env)
    client.post(DRAFTS + "/disconnect", headers=headers)
    assert connect_drafts(client, headers).status_code == 303
    refused = ready.client.post(ready.path, headers=ready.headers)
    assert refused.status_code == 409 and "different accounts" in refused.json()["detail"]
    env.drafts.email = "GMAIL-TEST@example.com"
    client.post(DRAFTS + "/disconnect", headers=headers)
    connect_drafts(client, headers)
    env.fake.get_errors["a1"] = GoogleNotFound("gone")
    assert ready.client.post(ready.path, headers=ready.headers).status_code == 409
    env.fake.get_errors["a1"] = GoogleUnavailable("down")
    assert ready.client.post(ready.path, headers=ready.headers).status_code == 503
    del env.fake.get_errors["a1"]
    env.fake.messages["a1"]["payload"]["headers"] = [
        {"name": "From", "value": "a@x.example, b@y.example"}
    ]
    assert ready.client.post(ready.path, headers=ready.headers).status_code == 422
    assert rows(env, "SELECT * FROM reply_drafts") == []


def test_disconnecting_drafts_keeps_gmail_reading_and_saved_drafts(env, ready):
    view = approved(ready)
    assert save(ready, view).json()["state"] == "saved"
    gone = ready.client.post(DRAFTS + "/disconnect", headers=ready.headers)
    assert gone.json()["revoked"] is True
    assert ready.client.get(gc.BASE, headers=ready.headers).json()["connected"] is True
    assert len(env.drafts.drafts) == 1 and env.fake.revoked == []
    assert ready.client.post(DRAFTS + "/import", json={}, headers=ready.headers).status_code in (
        404,
        405,
    )


def test_deleting_a_reply_forgets_it_but_not_the_gmail_draft(env, ready):
    view = approved(ready)
    save(ready, view)
    assert ready.client.delete(ready.path, headers=ready.headers).status_code == 204
    assert ready.client.get(ready.path, headers=ready.headers).status_code == 404
    assert len(env.drafts.drafts) == 1
    assert operations(env)[-1] == "deleted"
    with pytest.raises(DBAPIError), env.engine.begin() as c:
        c.execute(text("UPDATE reply_draft_events SET operation='saved'"))


def test_export_and_operator_deletion(env, ready, monkeypatch, capsys):
    view = approved(ready)
    save(ready, view)
    exported = ready.client.get(
        f"/api/v2/workspaces/{env.workspace}/export", headers=ready.headers
    ).json()["gmail_drafts"]
    assert exported["connections"][0]["scopes"] == GMAIL_COMPOSE
    (reply,) = exported["replies"]
    assert reply["to_address"] == "ana@example.com" and "marker" not in reply
    assert len(exported["approvals"]) == 1 and exported["reply_events"]
    assert [e["operation"] for e in exported["events"]] == ["connected"]
    assert "synthetic" not in str(exported)  # No token.
    monkeypatch.setattr(
        delete_gmail_draft_data, "create_database_engine", lambda: gc._Undisposed(env.engine)
    )
    monkeypatch.setattr(
        GmailDraftSettings,
        "from_environment",
        classmethod(lambda cls, environ=None: GmailDraftSettings(enabled=False)),
    )
    for name, value in {
        "FLOWPILOT_OIDC_ISSUER": env.issuer,
        "FLOWPILOT_OIDC_AUDIENCE": "flowpilot-api",
        "FLOWPILOT_OIDC_JWKS_URL": env.issuer + "/jwks",
    }.items():
        monkeypatch.setenv(name, value)
    assert delete_gmail_draft_data.main(["--subject", "member"]) == 0
    assert "Deleted 1 Gmail drafts connection(s)" in capsys.readouterr().out
    assert rows(env, "SELECT * FROM reply_drafts") == []
    assert rows(env, "SELECT * FROM reply_draft_events") == []
    assert rows(env, "SELECT * FROM provider_connections WHERE provider='gmaildraft'") == []


def test_off_unless_both_flags_are_on(env, token_tools, monkeypatch):
    app = create_workspace_app(engine=env.engine, verifier=token_tools[1], browser_origin=ORIGIN)
    env.app = app
    client, headers = gc.browser(env)
    path = f"/api/v2/workspaces/{env.workspace}/sources/{uuid4()}/reply"
    assert client.get(path, headers=headers).status_code == 404
    assert client.get(DRAFTS, headers=headers).status_code == 404
    with pytest.raises(ValueError, match="FLOWPILOT_GMAIL=1"):
        GmailDraftSettings.from_environment(
            {
                "FLOWPILOT_GMAIL_DRAFTS": "1",
                "FLOWPILOT_GMAIL_DRAFTS_CLIENT_ID": gc.CLIENT_ID,
                "FLOWPILOT_GMAIL_DRAFTS_CLIENT_SECRET": gc.SECRET,
                "FLOWPILOT_TOKEN_KEYS": f"k1:{gc.KEY}",
            }
        )


def test_the_cleanup_command_still_finishes(env, ready, monkeypatch, capsys):
    monkeypatch.setattr(purge_expired, "create_database_engine", lambda: gc._Undisposed(env.engine))
    assert purge_expired.main([]) == 0
    assert "Gmail drafts" not in capsys.readouterr().out  # Nothing was old enough.


def test_a_token_outage_is_unavailable_and_never_creates(env, ready):
    view = approved(ready)
    env.fake.refresh_error = GoogleUnavailable("down")
    with env.engine.begin() as c:  # Approvals go with the reply.
        c.execute(text("DELETE FROM reply_drafts"))
    assert ready.client.post(ready.path, headers=ready.headers).status_code == 503
    env.fake.refresh_error = None
    view = approved(ready)
    for error in (GoogleUnavailable("down"), GoogleRejected("odd")):
        env.drafts.refresh_error = error
        failed = save(ready, view)
        assert failed.status_code == 200 and failed.json()["state"] == "failed"
        view = approve(ready, failed.json()).json()
    assert env.drafts.creates == 0
    env.drafts.refresh_error = None
    env.drafts.lose_answer = True
    assert save(ready, view).json()["state"] == "uncertain"
    env.drafts.refresh_error = GoogleUnavailable("down")
    with pytest.raises(ProviderUnavailable):
        service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)
    assert ready.client.get(ready.path, headers=ready.headers).json()["state"] == "uncertain"


def other_drafts(env, count, thread="t1"):
    env.drafts.extra = [
        (CreatedDraft(f"x-{n}", f"xm{n}", thread), f"<other{n}@mail.example>") for n in range(count)
    ]


@pytest.mark.parametrize(("count", "thread"), [(30, "t1"), (500, "t9")])
def test_a_partial_search_never_reports_the_draft_absent(env, ready, count, thread):
    view = approved(ready)
    env.drafts.lose_answer = True
    assert save(ready, view).json()["state"] == "uncertain"
    other_drafts(env, count, thread)
    quiet = service(env, quiet_seconds=0)
    with pytest.raises(ReplyConflict, match="search_incomplete"):
        quiet.verify(member(env), env.workspace, ready.source)
    assert quiet.get(member(env), env.workspace, ready.source)["state"] == "uncertain"
    wrongly_absent(env)
    view = approve(ready, ready.client.get(ready.path, headers=ready.headers).json()).json()
    failed = save(ready, view).json()
    assert failed["state"] == "failed" and env.drafts.creates == 1  # check_incomplete
    assert rows(env, "SELECT last_outcome FROM reply_drafts")[0]["last_outcome"] == (
        "check_incomplete"
    )


def test_an_uncertain_reply_can_be_given_up_after_the_wait(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    save(ready, view)
    early = ready.client.delete(ready.path, headers=ready.headers)
    assert early.status_code == 409 and int(early.headers["retry-after"]) > 0
    service(env, quiet_seconds=0).delete(member(env), env.workspace, ready.source)
    assert rows(env, "SELECT * FROM reply_drafts") == [] and len(env.drafts.drafts) == 1


def test_a_create_never_starts_late_in_an_attempt(env, ready):
    view = approved(ready)
    slow = service(env, create_by_seconds=-1)
    done = slow.save(
        member(env), env.workspace, ready.source, view["version"], view["payload_sha256"], uuid4()
    )
    assert done["state"] == "failed" and env.drafts.creates == 0
    with pytest.raises(AssertionError):
        service(env, create_by_seconds=60)  # Could start after the lease ended.


def test_the_reply_body_limit_holds_through_the_route(env, ready):
    view = prepare(ready)
    longest = write(ready, view, "✓" * 5000)
    assert len(longest["body"]) == 5000
    too_long = ready.client.put(
        ready.path, json={"version": longest["version"], "body": "✓" * 5001}, headers=ready.headers
    )
    assert too_long.status_code == 422


def test_leaving_the_workspace_deletes_the_members_replies(env, ready):
    view = approved(ready)
    save(ready, view)
    with env.engine.begin() as c:  # Another workspace's event stays out of this download.
        c.execute(
            text("""INSERT INTO reply_draft_events (id, workspace_id, user_id, draft_id,
            operation) VALUES (gen_random_uuid(), gen_random_uuid(), :user,
            gen_random_uuid(), 'prepared')"""),
            {"user": env.users["member"]},
        )
    exported = ready.client.get(
        f"/api/v2/workspaces/{env.workspace}/export", headers=ready.headers
    ).json()["gmail_drafts"]
    assert len(exported["reply_events"]) == 5
    link(env, ready.source)  # A shared task keeps the email's source.
    left = ready.client.post(
        f"/api/v2/workspaces/{env.workspace}/leave",
        json={"expected_version": 1},
        headers=ready.headers,
    )
    assert left.status_code == 200, left.text
    assert len(rows(env, "SELECT * FROM source_items")) == 1
    assert rows(env, "SELECT * FROM reply_drafts") == []
    assert rows(env, "SELECT * FROM reply_draft_approvals") == []
    assert len(rows(env, "SELECT * FROM reply_draft_events")) == 1  # The other workspace's.
    assert len(env.drafts.drafts) == 1


def test_downgrade_refuses_while_reply_records_exist(env, ready, pg):
    _, config = pg
    approved(ready)
    with pytest.raises(DBAPIError, match="Cannot downgrade"), env.engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0031_slack_imports")
    ready.client.delete(ready.path, headers=ready.headers)
    ready.client.post(DRAFTS + "/disconnect", headers=ready.headers)
    with env.engine.begin() as c:
        c.execute(text("DELETE FROM reply_draft_events"))
        c.execute(text("DELETE FROM provider_connection_events WHERE provider='gmaildraft'"))
        config.attributes["connection"] = c
        command.downgrade(config, "0031_slack_imports")
        assert c.execute(text("SELECT to_regclass('reply_drafts')")).scalar() is None
        command.upgrade(config, "head")
        assert c.execute(text("SELECT to_regclass('reply_drafts')")).scalar() is not None


def test_an_unexpected_failure_while_saving_is_recorded_as_uncertain(env, ready):
    view = approved(ready)

    def broken():
        raise RuntimeError("bug")

    env.drafts.on_create = broken
    with pytest.raises(RuntimeError):
        service(env).save(
            member(env),
            env.workspace,
            ready.source,
            view["version"],
            view["payload_sha256"],
            uuid4(),
        )
    assert rows(env, "SELECT state, last_outcome FROM reply_drafts")[0] == {
        "state": "uncertain",
        "last_outcome": "error",
    }


def test_a_draft_gmail_filed_in_another_thread_is_still_found(env, ready):
    view = approved(ready)
    env.drafts.threads = {"t1": "t7"}  # Gmail started a new thread.
    env.drafts.lose_answer = True
    assert save(ready, view).json()["state"] == "uncertain"
    other_drafts(env, 10, "t1")  # In-thread drafts are checked first.
    found = service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)
    assert found["state"] == "saved" and found["threaded"] is False
    assert env.drafts.creates == 1


def age(env, days):
    with env.engine.begin() as c:
        c.execute(
            text(
                "UPDATE gmail_imported_messages SET imported_at=now() - make_interval(days => :d)"
            ),
            {"d": days},
        )


def test_the_cleanup_keeps_an_email_while_its_reply_is_unresolved(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    assert save(ready, view).json()["state"] == "uncertain"
    age(env, 91)
    assert purge_imported_sources(env.engine) == 0
    assert len(rows(env, "SELECT * FROM reply_drafts")) == 1
    found = service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)
    assert found["state"] == "saved"
    assert purge_imported_sources(env.engine) == 1  # Resolved: the usual rule applies.
    assert rows(env, "SELECT * FROM reply_drafts") == []


def test_the_cleanup_waits_for_a_save_that_is_running(env, ready):
    approved(ready)
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE reply_drafts SET state='saving', attempts=1,
            idempotency_key=gen_random_uuid(), attempt_started_at=clock_timestamp()""")
        )
    age(env, 91)
    source = rows(env, "SELECT workspace_id, owner_id, id FROM source_items")[0]
    assert _delete_old_source(env.engine, *source.values()) is False
    assert len(rows(env, "SELECT * FROM source_items")) == 1


def test_the_cleanup_waits_for_a_save_starting_at_the_same_time(env, ready):
    """A save's first step holds the source; the cleanup waits, then sees "saving"."""
    view = approved(ready)
    age(env, 91)
    source = rows(env, "SELECT workspace_id, owner_id, id FROM source_items")[0]
    results = []
    with env.engine.connect() as save:
        tx = save.begin()
        save.execute(
            text("SELECT 1 FROM source_items WHERE id=:id FOR KEY SHARE"), {"id": source["id"]}
        )
        save.execute(
            text(
                "UPDATE reply_drafts SET state='saving', attempts=1, "
                "idempotency_key=gen_random_uuid(), attempt_started_at=now()"
            )
        )
        cleanup = threading.Thread(
            target=lambda: results.append(_delete_old_source(env.engine, *source.values()))
        )
        cleanup.start()
        cleanup.join(1.5)
        assert cleanup.is_alive() and results == []  # Waiting on the source lock.
        tx.commit()
    cleanup.join(20)
    assert results == [False]
    assert len(rows(env, "SELECT * FROM source_items")) == 1
    assert view["state"] == "approved"  # The reply was approved before the save began.


def test_thirty_drafts_are_checked_fully(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    save(ready, view)
    other_drafts(env, 29, "t1")  # With ours, 30: ours is the last one checked.
    quiet = service(env, quiet_seconds=0)
    assert quiet.verify(member(env), env.workspace, ready.source)["state"] == "saved"


def test_a_complete_search_of_thirty_drafts_reports_absent(env, ready):
    view = approved(ready)
    env.drafts.create_error = DraftUncertain("timeout")  # Nothing was created.
    save(ready, view)
    other_drafts(env, 30, "t9")
    quiet = service(env, quiet_seconds=0)
    assert quiet.verify(member(env), env.workspace, ready.source)["state"] == "failed"


def test_a_list_over_several_pages_is_never_complete(env, ready):
    view = approved(ready)
    env.drafts.create_error = DraftUncertain("timeout")  # Nothing was created.
    save(ready, view)
    other_drafts(env, 15, "t9")
    env.drafts.page_size = 10  # 15 drafts over two pages: a boundary could shift.
    with pytest.raises(ReplyConflict, match="search_incomplete"):
        service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)
    env.drafts.page_size = 100
    assert (
        service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)["state"]
        == "failed"
    )


def test_a_draft_in_another_thread_past_the_check_limit_stays_uncertain(env, ready):
    view = approved(ready)
    env.drafts.threads = {"t1": "t7"}
    env.drafts.lose_answer = True
    save(ready, view)
    other_drafts(env, 30, "t1")  # Checked first, and they fill the limit.
    with pytest.raises(ReplyConflict, match="search_incomplete"):
        service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)


def test_a_year_old_absent_check_still_searches_before_saving_again(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    save(ready, view)
    env.drafts.lose_answer = False
    env.drafts.hidden = True  # Gmail's list misses the draft for a moment.
    quiet = service(env, quiet_seconds=0)
    assert quiet.verify(member(env), env.workspace, ready.source)["state"] == "failed"
    env.drafts.hidden = False
    with env.engine.begin() as c:  # What the yearly cleanup does to the check's event.
        c.execute(text("DELETE FROM reply_draft_events WHERE operation='verified_absent'"))
    view = approve(ready, ready.client.get(ready.path, headers=ready.headers).json()).json()
    assert save(ready, view).json()["state"] == "saved"
    assert env.drafts.creates == 1  # Found by the search, not created again.


def test_a_listed_draft_that_cannot_be_read_is_not_checked(env, ready):
    view = approved(ready)
    env.drafts.lose_answer = True
    save(ready, view)
    env.drafts.unreadable = {"r-1"}  # Ours, e.g. in Trash where reading may fail.
    quiet = service(env, quiet_seconds=0)
    with pytest.raises(ReplyConflict, match="search_incomplete"):
        quiet.verify(member(env), env.workspace, ready.source)
    (row,) = rows(env, "SELECT state, checked_absent FROM reply_drafts")
    assert row == {"state": "uncertain", "checked_absent": False}


def test_an_incomplete_check_never_marks_the_reply_checked(env, ready):
    view = approved(ready)
    env.drafts.create_error = DraftUncertain("timeout")  # Nothing was created.
    save(ready, view)
    other_drafts(env, 40, "t9")
    with pytest.raises(ReplyConflict, match="search_incomplete"):
        service(env, quiet_seconds=0).verify(member(env), env.workspace, ready.source)
    assert rows(env, "SELECT checked_absent FROM reply_drafts")[0]["checked_absent"] is False
