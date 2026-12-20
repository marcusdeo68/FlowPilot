"""Connecting Slack and importing marked messages on PostgreSQL with a fake Slack (0118)."""

import os
import threading
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_gmail_connections as gc
from alembic import command
from flowpilot_api import delete_slack_data, purge_expired
from flowpilot_api.slack_client import (
    AUTHORIZE_URL,
    FakeSlackClient,
    SlackRateLimited,
    SlackRejected,
    SlackTokenDead,
    SlackTooLarge,
    SlackUnavailable,
)
from flowpilot_api.slack_connections import (
    SlackConnectionService,
    SlackSettings,
    delete_for_subject,
)
from flowpilot_api.slack_import import expire_removed, purge_slack_imports_all
from flowpilot_api.work_service import Principal, WorkService
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.postgres

ORIGIN = gc.ORIGIN
BASE = "/api/v2/connections/slack"
SETTINGS = SlackSettings(True, "1.2", gc.SECRET, gc.SETTINGS.keys, "T0TEST")
OFF = SlackSettings(enabled=False)
rows = gc.rows


@pytest.fixture
def env(setup, token_tools):
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    engine = service.engine
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    fake = FakeSlackClient()
    app = create_workspace_app(
        engine=engine,
        verifier=verifier,
        browser_origin=ORIGIN,
        slack=lambda e: SlackConnectionService(e, SETTINGS, origin=ORIGIN, client=fake),
    )
    return SimpleNamespace(
        app=app,
        engine=engine,
        sign=sign,
        fake=fake,
        users=users,
        workspace=workspace,
        issuer=config.issuer,
    )


def reacted(number, text_=None, *, emoji="inbox_tray", user="U0TEST"):
    return {
        "type": "message",
        "channel": "C0ONE",
        "message": {
            "type": "message",
            "ts": f"17973350{number:02}.000100",
            "text": text_ or f"Message {number}",
            "reactions": [{"name": emoji, "users": [user], "count": 1}],
        },
    }


def begin(client, headers):
    started = client.post(BASE + "/start", json={"disclosure_version": 1}, headers=headers)
    assert started.status_code == 200, started.text
    url = started.json()["authorization_url"]
    return url, {k: v[0] for k, v in gc.parse_qs(gc.urlsplit(url).query).items()}


def finish(client, state):
    page = client.get(BASE + "/callback?" + gc.urlencode({"state": state, "code": gc.CODE}))
    assert "Finish connecting Slack" in page.text, page.text
    return client.post(
        BASE + "/complete",
        data=gc.hidden(page),
        headers={"Origin": ORIGIN},
        follow_redirects=False,
    )


@pytest.fixture
def connected(env):
    client, headers = gc.browser(env)
    assert finish(client, begin(client, headers)[1]["state"]).status_code == 303
    return client, headers


def run(env, connected, workspace=None):
    client, headers = connected
    with env.engine.begin() as c:  # Skip the one-minute wait.
        c.execute(text("UPDATE provider_connections SET last_import_at=NULL"))
    return client.post(
        BASE + "/import", json={"workspace_id": str(workspace or env.workspace)}, headers=headers
    )


def counts(response):
    assert response.status_code == 200, response.text
    return {k: v for k, v in response.json().items() if v}


def sources(env):
    return rows(env, "SELECT * FROM source_items ORDER BY created_at, id")


def ledger(env):
    return rows(env, "SELECT * FROM slack_imported_messages ORDER BY message_ts")


def service(env):
    return SlackConnectionService(env.engine, SETTINGS, origin=ORIGIN, client=env.fake)


def test_connecting_asks_for_one_scope_in_one_workspace_without_pkce(env):
    client, headers = gc.browser(env)
    url, query = begin(client, headers)
    assert url.startswith(AUTHORIZE_URL + "?")
    assert set(query) == {"client_id", "redirect_uri", "user_scope", "team", "state"}
    assert (query["user_scope"], query["team"]) == ("reactions:read", "T0TEST")
    assert finish(client, query["state"]).status_code == 303
    status = client.get(BASE, headers=headers).json()
    assert (status["status"], status["account_name"]) == ("active", "Test Team")
    (stored,) = rows(env, "SELECT * FROM provider_connections")
    assert stored["scopes"] == "reactions:read"
    assert b"synthetic-slack-token" not in bytes(stored["token_ciphertext"])


@pytest.mark.parametrize(
    ("change", "status", "words"),
    [
        ({"team_id": "T0OTHER"}, 400, "could not be used"),
        ({"scopes": frozenset({"reactions:read", "chat:write"})}, 400, "exactly the permission"),
        ({"scopes": frozenset({"identify"})}, 400, "exactly the permission"),
        ({"exchange_error": SlackRejected("refused")}, 400, "could not be used"),
        ({"exchange_error": SlackUnavailable("timeout")}, 503, "temporarily unavailable"),
    ],
)
def test_any_other_grant_stores_nothing(env, change, status, words):
    for name, value in change.items():
        setattr(env.fake, name, value)
    client, headers = gc.browser(env)
    answer = finish(client, begin(client, headers)[1]["state"])
    assert answer.status_code == status and words in answer.text
    assert rows(env, "SELECT * FROM provider_connections") == []


def test_only_messages_this_person_marked_are_imported_once(env, connected):
    env.fake.reacted = [
        reacted(3),
        reacted(2, emoji="+1"),
        reacted(1, user="U0OTHER"),
        reacted(0, "Please send the &lt;plan&gt;"),
    ]
    assert counts(run(env, connected)) == {"imported": 2}
    stored = sources(env)
    assert [s["summary"] for s in stored] == ["Please send the <plan>", "Message 3"]
    assert {s["owner_id"] for s in stored} == {env.users["member"]}
    assert stored[0]["reference"] == "slack:C0ONE:1797335000.000100"
    assert counts(run(env, connected)) == {}
    client, headers = connected
    path = f"/api/v2/workspaces/{env.workspace}/sources/{stored[0]['id']}/delete"
    assert client.post(path, headers=headers).status_code == 204
    assert counts(run(env, connected)) == {}  # A deleted message stays away.
    assert [r["source_id"] for r in ledger(env)] == [None, stored[1]["id"]]


def test_a_full_batch_leaves_the_rest_for_the_next_click(env, connected):
    env.fake.reacted = [reacted(n) for n in range(45, 0, -1)]
    assert counts(run(env, connected)) == {"imported": 20, "more": True}
    assert [s["summary"] for s in sources(env)][-1] == "Message 45"
    assert counts(run(env, connected)) == {"imported": 20, "more": True}
    assert counts(run(env, connected)) == {"imported": 5}


def test_a_failure_after_the_first_page_keeps_what_was_read(env, connected):
    env.fake.reacted = [reacted(n % 60) for n in range(60, 0, -1)]
    env.fake.reacted[:50] = [reacted(n, emoji="+1") for n in range(50)]
    env.fake.reacted[0] = reacted(55)
    env.fake.page_errors = {1: SlackRateLimited("status_429")}
    assert counts(run(env, connected)) == {"imported": 1, "more": True, "stopped": "busy"}
    env.fake.page_errors = {len(env.fake.pages): SlackUnavailable("timeout")}
    assert run(env, connected).status_code == 503


def test_a_page_that_is_too_large_is_asked_for_again_in_small(env, connected):
    env.fake.reacted = [reacted(1)]
    env.fake.page_errors = {0: SlackTooLarge("response_too_large")}
    assert counts(run(env, connected)) == {"imported": 1}
    assert env.fake.pages == [(None, 50), (None, 5)]


def test_nothing_is_stored_after_a_disconnect_or_without_write_access(env, connected):
    client, headers = connected
    env.fake.reacted = [reacted(1)]
    env.fake.on_page = lambda: client.post(BASE + "/disconnect", headers=headers)
    assert run(env, connected).status_code == 409
    env.fake.on_page = None
    assert finish(client, begin(client, headers)[1]["state"]).status_code == 303

    def demote():
        with env.engine.begin() as c:
            c.execute(
                text("UPDATE memberships SET role='observer' WHERE user_id=:u"),
                {"u": env.users["member"]},
            )

    env.fake.on_page = demote
    assert run(env, connected).status_code == 403
    assert sources(env) == [] and ledger(env) == []


def link(env, source):
    """A workspace task that uses the source as evidence."""
    work = uuid4()
    with env.engine.begin() as c:
        c.execute(
            text("""INSERT INTO work_items
            (id, workspace_id, creator_id, owner_id, kind, title, status, visibility, version)
            VALUES (:id, :ws, :user, :user, 'task', 'Keep me', 'open', 'workspace', 1)"""),
            {"id": work, "ws": env.workspace, "user": env.users["member"]},
        )
        c.execute(
            text("""INSERT INTO evidence_links
            (workspace_id, work_id, source_id, source_owner_id, visibility, shared_by,
             shared_at)
            VALUES (:ws, :work, :source, :user, 'excerpt_shared', :user, now())"""),
            {
                "ws": env.workspace,
                "work": work,
                "source": source,
                "user": env.users["member"],
            },
        )
    return work


def assert_forgotten(env, work):
    """Unused messages are gone, used ones hold no Slack text, and the task stays."""
    (kept,) = sources(env)
    assert (kept["summary"], kept["excerpt"]) == ("(removed)", "(removed)")
    assert kept["reference"].startswith("removed-source:")
    assert ledger(env) == []
    assert [r["id"] for r in rows(env, "SELECT id FROM work_items")] == [work]


def test_disconnecting_deletes_the_slack_messages(env, connected):
    env.fake.reacted = [reacted(2), reacted(1)]
    run(env, connected)
    work = link(env, sources(env)[0]["id"])
    client, headers = connected
    answer = client.post(BASE + "/disconnect", headers=headers)
    assert answer.json() == {"disconnected": True, "revoked": True}
    assert env.fake.revoked == ["synthetic-slack-token-1"]
    assert_forgotten(env, work)


def test_removing_the_app_in_slack_deletes_them_too(env, connected):
    env.fake.reacted = [reacted(2), reacted(1)]
    run(env, connected)
    work = link(env, sources(env)[0]["id"])
    env.fake.identity_error = SlackTokenDead("token")
    answer = run(env, connected)
    assert answer.status_code == 409 and "expired" in answer.json()["detail"]
    assert_forgotten(env, work)


def suggest(env, connected, source):
    client, headers = connected
    path = f"/api/v2/workspaces/{env.workspace}/sources/{source}/task-proposal"
    answer = client.put(path, headers=headers)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_suggestions_keep_no_copy_of_a_removed_message(env, connected):
    env.fake.reacted = [reacted(2, "SECRET two"), reacted(1, "SECRET one")]
    run(env, connected)
    first, second = sources(env)
    link(env, first["id"])
    suggest(env, connected, first["id"])
    accepted = suggest(env, connected, second["id"])
    client, headers = connected
    review = f"/api/v2/workspaces/{env.workspace}/proposals/{accepted['id']}/review"
    body = {"expected_version": accepted["version"], "decision": "accept"}
    assert client.post(review, json=body, headers=headers).status_code == 200
    assert client.post(BASE + "/disconnect", headers=headers).status_code == 200
    proposals = rows(env, "SELECT * FROM task_proposals ORDER BY state")
    assert [(p["state"], p["title"]) for p in proposals] == [
        ("accepted", "(removed)"),
        ("dismissed", "(removed)"),
    ]
    events = rows(env, "SELECT * FROM proposal_events ORDER BY created_at, version")
    assert [e["operation"] for e in events if e["proposal_id"] == proposals[1]["id"]] == [
        "suggested",
        "dismissed",
    ]
    # The accepted task is the person's own work and keeps its title.
    titles = {r["title"] for r in rows(env, "SELECT title FROM work_items")}
    assert titles == {"Keep me", "SECRET two"}
    kept = rows(env, "SELECT summary, excerpt, reference FROM source_items")
    assert len(kept) == 2 and "SECRET" not in str(kept)


def test_messages_of_someone_who_cannot_write_are_emptied(env, connected):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    suggest(env, connected, sources(env)[0]["id"])
    with env.engine.begin() as c:
        c.execute(
            text("UPDATE memberships SET role='observer' WHERE user_id=:u"),
            {"u": env.users["member"]},
        )
        service(env)._forget(c, env.users["member"])
    (kept,) = sources(env)
    assert kept["excerpt"] == "(removed)" and ledger(env) == []
    assert [p["title"] for p in rows(env, "SELECT title FROM task_proposals")] == ["(removed)"]


def test_an_expiry_waits_for_a_running_import_and_deletes_it(env, connected, monkeypatch):
    env.fake.reacted = [reacted(1)]
    ended = []

    def expire():
        env.fake.identity_error = SlackTokenDead("token")
        ended.append(expire_removed(service(env)))

    thread = threading.Thread(target=expire)
    insert = WorkService.insert_source

    def overtaken(self, *args, **kwargs):
        thread.start()
        thread.join(1)
        assert thread.is_alive() and ended == []
        return insert(self, *args, **kwargs)

    monkeypatch.setattr(WorkService, "insert_source", overtaken)
    assert counts(run(env, connected)) == {"imported": 1}
    thread.join(20)
    assert ended == [(1, 0)]
    assert sources(env) == [] and ledger(env) == []


def test_a_doubtful_answer_never_deletes_anything(env, connected):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    env.fake.identity_error = SlackRejected("refused")
    assert expire_removed(service(env)) == (0, 1)
    assert run(env, connected).status_code == 503
    assert len(sources(env)) == len(ledger(env)) == 1


def test_an_active_connection_is_not_replaced(env, connected):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    client, headers = connected
    start = {"json": {"disclosure_version": 1}, "headers": headers}
    refused = client.post(BASE + "/start", **start)
    assert refused.status_code == 409 and "already connected" in refused.json()["detail"]
    assert len(sources(env)) == 1
    env.fake.identity_error = SlackTokenDead("token")
    assert run(env, connected).status_code == 409
    env.fake.identity_error = None
    assert finish(client, begin(client, headers)[1]["state"]).status_code == 303


def test_a_grant_that_arrives_after_another_connection_is_refused(env):
    client, headers = gc.browser(env)
    state = begin(client, headers)[1]["state"]
    service(env).finish(Principal(env.issuer, "member"), "code", "verifier")
    before = rows(env, "SELECT * FROM provider_connections")
    refused = finish(client, state)
    assert refused.status_code == 400 and "already connected" in refused.text
    assert rows(env, "SELECT * FROM provider_connections") == before


def test_the_operator_check_ends_only_removed_connections(env, connected):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    assert expire_removed(service(env)) == (0, 0)
    env.fake.identity_error = SlackUnavailable("timeout")
    assert expire_removed(service(env)) == (0, 1)
    assert len(sources(env)) == 1
    env.fake.identity_error = SlackTokenDead("token")
    assert expire_removed(service(env)) == (1, 0)
    assert sources(env) == []
    assert [r["status"] for r in rows(env, "SELECT status FROM provider_connections")] == [
        "expired"
    ]


def test_retention_export_and_operator_deletion(env, connected):
    env.fake.reacted = [reacted(2), reacted(1)]
    run(env, connected)
    client, headers = connected
    export = client.get(f"/api/v2/workspaces/{env.workspace}/export", headers=headers)
    assert export.status_code == 200, export.text
    slack = export.json()["slack"]
    assert len(slack["imported_messages"]) == 2 and "synthetic-slack-token" not in export.text
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE slack_imported_messages
            SET imported_at=imported_at - interval '91 days' WHERE message_ts LIKE '%01.000100'""")
        )
    assert purge_slack_imports_all(env.engine) == {"sources": 1, "records": 0}
    with env.engine.begin() as c:
        c.execute(
            text("""UPDATE slack_imported_messages
            SET imported_at=imported_at - interval '300 days' WHERE source_id IS NULL""")
        )
    assert purge_slack_imports_all(env.engine) == {"sources": 0, "records": 1}
    deleted = delete_for_subject(
        env.engine, env.issuer, "member", keys=SETTINGS.keys, client=env.fake
    )
    assert (deleted.connections, deleted.imported, deleted.revoked) == (1, 1, True)
    assert sources(env) == [] and ledger(env) == []


@pytest.fixture
def operator(env, monkeypatch):
    """The operator commands, run against this database and the fake Slack."""
    for module in (purge_expired, delete_slack_data):
        monkeypatch.setattr(module, "create_database_engine", lambda: gc._Undisposed(env.engine))
    monkeypatch.setattr(SlackConnectionService, "_http_client", lambda self, settings: env.fake)
    monkeypatch.setattr(delete_slack_data, "HttpSlackClient", lambda *_: env.fake)
    for name, value in {
        "FLOWPILOT_BROWSER_ORIGIN": ORIGIN,
        "FLOWPILOT_SLACK": "1",
        "FLOWPILOT_SLACK_CLIENT_ID": "1.2",
        "FLOWPILOT_SLACK_CLIENT_SECRET": gc.SECRET,
        "FLOWPILOT_SLACK_TEAM_ID": "T0TEST",
        "FLOWPILOT_OIDC_ISSUER": env.issuer,
        "FLOWPILOT_OIDC_AUDIENCE": "flowpilot-api",
        "FLOWPILOT_OIDC_JWKS_URL": env.issuer + "/jwks",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(SlackSettings, "from_environment", classmethod(_settings))


def _settings(cls, environ=None):
    if os.environ["FLOWPILOT_SLACK_TEAM_ID"] != "T0TEST":
        raise ValueError("Slack connections require FLOWPILOT_SLACK_TEAM_ID")
    return SETTINGS


def test_the_cleanup_command_reports_each_outcome(env, connected, operator, monkeypatch, capsys):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    assert purge_expired.main([]) == 0
    assert "Slack" not in capsys.readouterr().out and len(sources(env)) == 1
    env.fake.identity_error = SlackUnavailable("timeout")
    assert purge_expired.main([]) == 1
    assert "Could not check 1 Slack connection(s)" in capsys.readouterr().err
    with monkeypatch.context() as wrong:
        wrong.setenv("FLOWPILOT_SLACK_TEAM_ID", "wrong")
        assert purge_expired.main([]) == 2
    shown = capsys.readouterr()  # What was already deleted is still reported.
    assert "sign-in record(s)" in shown.out and "Slack settings are invalid" in shown.err
    monkeypatch.setattr(
        SlackSettings, "from_environment", classmethod(lambda cls, environ=None: OFF)
    )
    assert purge_expired.main([]) == 1  # Off, but someone is still connected.
    assert "Could not check 1 Slack connection(s)" in capsys.readouterr().err
    monkeypatch.setattr(SlackSettings, "from_environment", classmethod(_settings))
    env.fake.identity_error = SlackTokenDead("token")
    assert purge_expired.main([]) == 0
    assert "Ended 1 Slack connection(s) removed in Slack" in capsys.readouterr().out
    assert sources(env) == [] and ledger(env) == []


def test_the_cleanup_command_deletes_leftovers(env, connected, operator, capsys):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    with env.engine.begin() as c:  # As if the access had ended without the deletion.
        c.execute(text("DELETE FROM provider_connections"))
    assert purge_expired.main([]) == 0
    assert "Deleted 1 Slack message(s) whose connection had" in capsys.readouterr().out
    assert sources(env) == [] and ledger(env) == []


def test_the_deletion_command_names_slack(env, connected, operator, capsys):
    env.fake.reacted = [reacted(1)]
    run(env, connected)
    assert delete_slack_data.main(["--subject", "member"]) == 0
    shown = capsys.readouterr().out
    assert shown.startswith("Deleted 1 Slack connection(s), ")
    assert "1 imported-message record(s)." in shown
    assert "Slack confirmed the access was revoked." in shown and "Google" not in shown
    assert sources(env) == [] and env.fake.revoked == ["synthetic-slack-token-1"]


def test_the_downgrade_is_refused_while_slack_records_exist(env, connected, pg):
    _, config = pg
    for allowed in (False, True):
        refused = pytest.raises(DBAPIError, match="Cannot downgrade while Slack records exist")
        with nullcontext() if allowed else refused, env.engine.begin() as c:
            config.attributes["connection"] = c
            command.downgrade(config, "0030_email_suggestions")
            command.upgrade(config, "head")
        delete_for_subject(env.engine, env.issuer, "member")
    assert ledger(env) == []


def test_settings_need_every_value():
    env = {
        "FLOWPILOT_SLACK": "1",
        "FLOWPILOT_SLACK_CLIENT_ID": "1.2",
        "FLOWPILOT_SLACK_CLIENT_SECRET": gc.SECRET,
        "FLOWPILOT_SLACK_TEAM_ID": "T0TEST",
        "FLOWPILOT_TOKEN_KEYS": "k1:" + "A" * 43,
    }
    assert SlackSettings.from_environment(env).team_id == "T0TEST"
    assert not SlackSettings.from_environment({}).enabled
    for name in env:
        with pytest.raises(ValueError) as caught:
            SlackSettings.from_environment(env | {name: "bad value"})
        assert gc.SECRET not in str(caught.value)


def test_work_service_is_unchanged_for_hand_made_references(env, connected):
    env.fake.reacted = [reacted(1)]
    with env.engine.begin() as c:
        member = SimpleNamespace(workspace_id=env.workspace, user_id=env.users["member"])
        WorkService(env.engine).insert_source(
            c,
            member,  # type: ignore[arg-type]
            reference="slack:C0ONE:1797335001.000100",
            summary="Mine",
            excerpt="Mine",
        )
    assert counts(run(env, connected)) == {}
    assert [s["summary"] for s in sources(env)] == ["Mine"] and ledger(env) == []
