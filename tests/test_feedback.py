"""Pilot feedback: own-only reads and deletes, validation, limits, cookies, data rights, CLIs."""

import json
import threading
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import delete_feedback, list_feedback
from flowpilot_api.feedback import (
    SENDS_PER_DAY,
    STORED_PER_USER,
    FeedbackCreate,
    FeedbackRateLimited,
    FeedbackService,
)
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work_service import Principal
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

postgres = pytest.mark.postgres
PATH = "/api/v2/feedback"
MARK = "SYNTHETIC-SECRET-MARK"


def auth(sign, subject, scope="flowpilot:read flowpilot:write"):
    return {"Authorization": "Bearer " + sign(subject, overrides={"scope": scope})}


def send(client, sign, subject, message, **fields):
    response = client.post(PATH, json={"message": message, **fields}, headers=auth(sign, subject))
    assert response.status_code == 201, response.text
    return response.json()


def scalar(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def user_id(engine, subject, issuer="https://identity.example"):
    return scalar(
        engine, "SELECT id FROM users WHERE issuer=:i AND subject=:s", i=issuer, s=subject
    )


def plant(engine, user, count, *, age="0 seconds", message="Planted synthetic feedback"):
    with engine.begin() as connection:
        for _ in range(count):
            connection.execute(
                text("""INSERT INTO pilot_feedback (id, user_id, category, message, created_at)
                VALUES (:id, :user, 'other', :message, now() - CAST(:age AS interval))"""),
                {"id": uuid4(), "user": user, "message": message, "age": age},
            )


# HTTP flow ------------------------------------------------------------------


@postgres
def test_send_list_and_delete_only_own_feedback(workspace_client, setup):
    client, _, _, _, sign = workspace_client
    engine = setup[0].engine
    first = send(client, sign, "member", "First idea", category="idea", screen="notes")
    second = send(client, sign, "member", "Line one\nLine two\ttabbed\r\n")
    theirs = send(client, sign, "owner", "Owner's bug", category="bug")
    assert first["category"] == "idea" and first["screen"] == "notes"
    assert second["category"] == "other" and second["screen"] is None
    assert set(first) == {"id", "category", "screen", "message", "created_at"}

    listed = client.get(PATH, headers=auth(sign, "member"))
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [second["id"], first["id"]]
    assert theirs["id"] not in listed.text

    # Someone else's ID is indistinguishable from a missing one, and survives.
    stolen = client.post(f"{PATH}/{theirs['id']}/delete", headers=auth(sign, "member"))
    assert stolen.status_code == 404 and stolen.json() == {"detail": "Feedback not found"}
    assert scalar(engine, "SELECT count(*) FROM pilot_feedback WHERE id=:id", id=theirs["id"]) == 1

    deleted = client.post(f"{PATH}/{first['id']}/delete", headers=auth(sign, "member"))
    assert deleted.status_code == 204 and deleted.content == b""
    assert scalar(engine, "SELECT count(*) FROM pilot_feedback WHERE id=:id", id=first["id"]) == 0
    again = client.post(f"{PATH}/{first['id']}/delete", headers=auth(sign, "member"))
    assert again.status_code == 404
    remaining = client.get(PATH, headers=auth(sign, "member")).json()["items"]
    assert [item["message"] for item in remaining] == ["Line one\nLine two\ttabbed\r\n"]


@postgres
@pytest.mark.parametrize(
    "body",
    [
        {"message": ""},
        {"message": "   \n\t "},
        {"message": MARK + "x" * (2001 - len(MARK))},
        {"message": MARK + "\x00"},
        {"message": MARK + "\x1b[31m"},
        {"message": MARK + "\x07"},
        {"message": MARK + "\x7f"},
        {"message": MARK + "\x85"},
        {"message": MARK + "\x9f"},
        {"message": MARK, "extra": "field"},
        {"message": MARK, "category": "rant"},
        {"message": MARK, "screen": "settings"},
        {"message": MARK, "screen": ""},
        {"message": 7},
        {"message": [MARK]},
        {"category": "bug"},
    ],
)
def test_invalid_feedback_is_refused_without_echoing_input(workspace_client, setup, body):
    client, _, _, _, sign = workspace_client
    response = client.post(PATH, json=body, headers=auth(sign, "member"))
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid feedback request"}
    assert MARK not in response.text and "rant" not in response.text
    assert scalar(setup[0].engine, "SELECT count(*) FROM pilot_feedback") == 0


@postgres
@pytest.mark.parametrize(
    "raw",
    [
        '{"message": "' + MARK + '\\ud800"}',
        '{"message": "' + MARK + '\\udfff tail"}',
        '{"message": "' + MARK,
        "",
    ],
)
def test_lone_surrogates_and_malformed_json_are_refused(workspace_client, raw):
    client, _, _, _, sign = workspace_client
    headers = auth(sign, "member") | {"Content-Type": "application/json"}
    response = client.post(PATH, content=raw.encode("utf-8"), headers=headers)
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid feedback request"}
    assert MARK not in response.text


@postgres
def test_length_counts_code_points(workspace_client, setup):
    client, _, _, _, sign = workspace_client
    send(client, sign, "member", "x" * 2000)
    send(client, sign, "member", "\U0001f600" * 2000)
    too_long = client.post(
        PATH, json={"message": "\U0001f600" * 2001}, headers=auth(sign, "member")
    )
    assert too_long.status_code == 422
    assert scalar(setup[0].engine, "SELECT max(char_length(message)) FROM pilot_feedback") == 2000


@postgres
def test_invalid_feedback_id_is_generic(workspace_client):
    client, _, _, _, sign = workspace_client
    response = client.post(f"{PATH}/not-a-uuid/delete", headers=auth(sign, "member"))
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid feedback request"}


# Scope and profile ----------------------------------------------------------


@postgres
def test_read_only_sessions_can_list_but_not_send_or_delete(workspace_client):
    client, _, _, _, sign = workspace_client
    mine = send(client, sign, "member", "Read-only check")
    reader = auth(sign, "member", "flowpilot:read")
    assert client.post(PATH, json={"message": "No"}, headers=reader).status_code == 403
    assert client.post(f"{PATH}/{mine['id']}/delete", headers=reader).status_code == 403
    listed = client.get(PATH, headers=reader)
    assert listed.status_code == 200 and len(listed.json()["items"]) == 1
    assert client.get(PATH).status_code == 401
    assert client.get(PATH, headers=auth(sign, "member", "openid")).status_code == 403


@postgres
def test_send_creates_a_profile_and_reading_does_not(workspace_client, setup):
    client, _, _, _, sign = workspace_client
    engine = setup[0].engine
    empty = client.get(PATH, headers=auth(sign, "stranger"))
    assert empty.status_code == 200 and empty.json() == {"items": []}
    assert scalar(engine, "SELECT count(*) FROM users WHERE subject='stranger'") == 0
    send(client, sign, "newcomer", "Hello from someone without a workspace")
    assert scalar(engine, "SELECT count(*) FROM users WHERE subject='newcomer'") == 1
    assert len(client.get(PATH, headers=auth(sign, "newcomer")).json()["items"]) == 1


# Limits ---------------------------------------------------------------------


@postgres
def test_daily_send_limit_returns_retry_after(workspace_client, setup):
    client, _, _, _, sign = workspace_client
    for index in range(SENDS_PER_DAY):
        send(client, sign, "member", f"Message {index}")
    limited = client.post(PATH, json={"message": MARK}, headers=auth(sign, "member"))
    assert limited.status_code == 429
    assert limited.json() == {"detail": "You can send 10 messages a day; try again later."}
    assert 1 <= int(limited.headers["retry-after"]) <= 86400
    assert MARK not in limited.text
    # The limit is per person.
    send(client, sign, "owner", "Someone else can still send")
    assert scalar(setup[0].engine, "SELECT count(*) FROM pilot_feedback") == SENDS_PER_DAY + 1


@postgres
def test_sends_older_than_a_day_do_not_count(workspace_client, setup):
    client, _, _, users, sign = workspace_client
    plant(setup[0].engine, users["member"], SENDS_PER_DAY, age="25 hours")
    send(client, sign, "member", "Still allowed")
    plant(setup[0].engine, users["member"], SENDS_PER_DAY - 1, age="23 hours")
    limited = client.post(PATH, json={"message": "Blocked"}, headers=auth(sign, "member"))
    assert limited.status_code == 429
    # The oldest counted send is 23 hours old, so the wait is about an hour.
    assert 3000 <= int(limited.headers["retry-after"]) <= 3700


@postgres
def test_stored_limit_returns_conflict(workspace_client, setup):
    client, _, _, users, sign = workspace_client
    plant(setup[0].engine, users["member"], STORED_PER_USER, age="3 days")
    full = client.post(PATH, json={"message": MARK}, headers=auth(sign, "member"))
    assert full.status_code == 409
    assert full.json() == {"detail": "You have 50 saved messages; delete some first."}
    assert len(client.get(PATH, headers=auth(sign, "member")).json()["items"]) == STORED_PER_USER
    oldest = client.get(PATH, headers=auth(sign, "member")).json()["items"][-1]["id"]
    assert client.post(f"{PATH}/{oldest}/delete", headers=auth(sign, "member")).status_code == 204
    send(client, sign, "member", "Room again")


@postgres
def test_concurrent_sends_at_the_limit_admit_exactly_one(setup):
    service = FeedbackService(setup[0].engine)
    member = Principal("test", "member")
    plant(setup[0].engine, setup[3]["member"], SENDS_PER_DAY - 1)
    barrier = threading.Barrier(4)
    outcomes = []

    def attempt():
        barrier.wait()
        try:
            service.create(member, FeedbackCreate(message="Race"))
            outcomes.append("sent")
        except FeedbackRateLimited:
            outcomes.append("limited")

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["limited", "limited", "limited", "sent"]
    assert (
        scalar(
            setup[0].engine,
            "SELECT count(*) FROM pilot_feedback WHERE user_id=:u",
            u=setup[3]["member"],
        )
        == SENDS_PER_DAY
    )


@postgres
def test_a_held_profile_lock_times_out_as_unavailable(workspace_client, setup):
    client, _, _, users, sign = workspace_client
    with setup[0].engine.begin() as holder:
        holder.execute(text("SELECT id FROM users WHERE id=:u FOR UPDATE"), {"u": users["member"]})
        blocked = client.post(PATH, json={"message": MARK}, headers=auth(sign, "member"))
    assert blocked.status_code == 503
    assert blocked.json() == {"detail": "Feedback is temporarily unavailable"}
    assert scalar(setup[0].engine, "SELECT count(*) FROM pilot_feedback") == 0


# Browser cookies ------------------------------------------------------------


@postgres
def test_cookie_requests_need_origin_and_csrf(setup, token_tools):
    service, _, _, _ = setup
    config, verifier, sign = token_tools
    origin = "http://127.0.0.1"
    with service.engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    app = create_workspace_app(engine=service.engine, verifier=verifier, browser_origin=origin)
    with TestClient(app, base_url=origin) as client:
        issued = client.post(
            "/api/v2/session",
            headers={"Authorization": f"Bearer {sign('member')}", "Origin": origin},
        )
        assert issued.status_code == 201
        csrf = issued.json()["csrf_token"]
        body = {"message": "Cookie feedback"}
        assert client.post(PATH, json=body, headers={"Origin": origin}).status_code == 403
        foreign = client.post(
            PATH, json=body, headers={"Origin": "https://evil.example", "X-CSRF-Token": csrf}
        )
        assert foreign.status_code == 403
        assert client.get(PATH).status_code == 401
        assert client.get(PATH, headers={"X-CSRF-Token": "0" * 64}).status_code == 401
        sent = client.post(PATH, json=body, headers={"Origin": origin, "X-CSRF-Token": csrf})
        assert sent.status_code == 201
        listed = client.get(PATH, headers={"X-CSRF-Token": csrf})
        assert listed.status_code == 200 and len(listed.json()["items"]) == 1
        no_csrf = client.post(f"{PATH}/{sent.json()['id']}/delete", headers={"Origin": origin})
        assert no_csrf.status_code == 403
        removed = client.post(
            f"{PATH}/{sent.json()['id']}/delete", headers={"Origin": origin, "X-CSRF-Token": csrf}
        )
        assert removed.status_code == 204


# Your data ------------------------------------------------------------------


def member_version(engine, workspace, user):
    return scalar(
        engine,
        "SELECT version FROM memberships WHERE workspace_id=:w AND user_id=:u",
        w=workspace,
        u=user,
    )


@postgres
def test_export_carries_only_own_feedback(workspace_client):
    client, workspace, _, _, sign = workspace_client
    mine = send(client, sign, "member", "Member feedback", category="bug", screen="data")
    send(client, sign, "owner", "Owner feedback")
    exported = client.get(f"/api/v2/workspaces/{workspace}/export", headers=auth(sign, "member"))
    assert exported.status_code == 200
    document = json.loads(exported.content)
    assert document["format_version"] == 1
    assert document["feedback"] == [
        {
            "id": mine["id"],
            "category": "bug",
            "screen": "data",
            "message": "Member feedback",
            "created_at": document["feedback"][0]["created_at"],
        }
    ]
    assert "Owner feedback" not in exported.text


@postgres
def test_leaving_or_deleting_a_workspace_keeps_feedback(workspace_client, setup):
    client, workspace, other, users, sign = workspace_client
    engine = setup[0].engine
    send(client, sign, "member", "Kept after leaving")
    send(client, sign, "outsider", "Kept after deleting")
    left = client.post(
        f"/api/v2/workspaces/{workspace}/leave",
        json={"expected_version": member_version(engine, workspace, users["member"])},
        headers=auth(sign, "member"),
    )
    assert left.status_code == 200, left.text
    deleted = client.post(
        f"/api/v2/workspaces/{other}/delete",
        json={
            "expected_version": member_version(engine, other, users["outsider"]),
            "confirm_name": "Synthetic B",
        },
        headers=auth(sign, "outsider"),
    )
    assert deleted.status_code == 204, deleted.text
    for subject, message in (("member", "Kept after leaving"), ("outsider", "Kept after deleting")):
        items = client.get(PATH, headers=auth(sign, subject)).json()["items"]
        assert [item["message"] for item in items] == [message]
        removed = client.post(f"{PATH}/{items[0]['id']}/delete", headers=auth(sign, subject))
        assert removed.status_code == 204


# Database -------------------------------------------------------------------


@postgres
@pytest.mark.parametrize(
    ("category", "screen", "message"),
    [
        ("rant", None, "Valid text"),
        ("other", "settings", "Valid text"),
        ("other", None, "   "),
        ("other", None, "Escape \x1b[31m"),
        ("other", None, "C1 \x85 control"),
        ("other", None, "Delete \x7f"),
        ("other", None, "x" * 2001),
    ],
)
def test_database_checks_refuse_invalid_rows(setup, category, screen, message):
    engine = setup[0].engine
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO pilot_feedback (id, user_id, category, screen, message)
            VALUES (:id, :user, :category, :screen, :message)"""),
            {
                "id": uuid4(),
                "user": setup[3]["member"],
                "category": category,
                "screen": screen,
                "message": message,
            },
        )
    assert scalar(engine, "SELECT count(*) FROM pilot_feedback") == 0


@postgres
def test_database_accepts_tabs_and_line_breaks(setup):
    plant(setup[0].engine, setup[3]["member"], 1, message="One\tTwo\r\nThree")
    assert scalar(setup[0].engine, "SELECT message FROM pilot_feedback") == "One\tTwo\r\nThree"


@postgres
def test_migration_round_trips_when_empty(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0018_task_recurrence")
        assert connection.execute(text("SELECT to_regclass('pilot_feedback')")).scalar() is None
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT to_regclass('pilot_feedback')")).scalar()
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
            == "0022_evidence_event_audience"
        )


@postgres
def test_migration_refuses_lossy_downgrade(setup, pg):
    engine, config = pg
    plant(engine, setup[3]["member"], 1)
    with (
        pytest.raises(DBAPIError, match="pilot feedback exists"),
        engine.begin() as connection,
    ):
        config.attributes["connection"] = connection
        command.downgrade(config, "0018_task_recurrence")
    assert scalar(engine, "SELECT version_num FROM alembic_version") == SCHEMA_REVISION
    assert scalar(engine, "SELECT count(*) FROM pilot_feedback") == 1


# Operator commands ----------------------------------------------------------


class Borrowed:
    """Lend the test engine to a command without letting it dispose the pool."""

    def __init__(self, engine):
        self.engine = engine
        self.disposed = 0

    def __getattr__(self, name):
        return getattr(self.engine, name)

    def dispose(self):
        self.disposed += 1


def lend(monkeypatch, module, engine):
    borrowed = Borrowed(engine)
    monkeypatch.setattr(module, "create_database_engine", lambda: borrowed)
    return borrowed


@postgres
def test_list_command_prints_ascii_json_lines(setup, monkeypatch, capsys):
    engine = setup[0].engine
    borrowed = lend(monkeypatch, list_feedback, engine)
    assert list_feedback.main([]) == 0
    assert capsys.readouterr().out == "No feedback.\n"

    hostile = "Invoice ‮gnp.exe café   next"
    plant(engine, setup[3]["member"], 1, message=hostile, age="2 days")
    plant(engine, setup[3]["owner"], 1, message="Newest")
    assert list_feedback.main([]) == 0
    out = capsys.readouterr().out
    assert out.isascii() and "\\u202e" in out and "‮" not in out
    lines = [json.loads(line) for line in out.splitlines()]
    assert [line["message"] for line in lines] == ["Newest", hostile]
    assert list(lines[0]) == [
        "created_at",
        "id",
        "user_id",
        "subject",
        "category",
        "screen",
        "message",
    ]
    assert lines[1]["subject"] == "member" and lines[1]["user_id"] == str(setup[3]["member"])

    assert list_feedback.main(["--limit", "1"]) == 0
    assert [json.loads(line)["message"] for line in capsys.readouterr().out.splitlines()] == [
        "Newest"
    ]
    assert list_feedback.main(["--since", "2999-01-01"]) == 0
    assert capsys.readouterr().out == "No feedback.\n"
    assert borrowed.disposed == 4


@pytest.mark.parametrize(
    "argv",
    [
        ["--limit", "0"],
        ["--limit", "501"],
        ["--limit", "abc"],
        ["--limit", "-1"],
        ["--limit", "５"],
        ["--since", "2026-13-01"],
        ["--since", "20261201"],
        ["--since", "2026-02-30"],
        ["--since", "２026-01-01"],
    ],
)
def test_list_command_rejects_bad_arguments_before_database(monkeypatch, capsys, argv):
    def fail():
        raise AssertionError("database must not be opened")

    monkeypatch.setattr(list_feedback, "create_database_engine", fail)
    assert list_feedback.main(argv) == 2
    assert capsys.readouterr().out == ""


def test_list_command_reports_settings_and_outages_without_values(monkeypatch, capsys):
    monkeypatch.delenv("FLOWPILOT_DATABASE_URL", raising=False)
    assert list_feedback.main([]) == 2
    monkeypatch.setenv("FLOWPILOT_DATABASE_URL", "sqlite:///secret-path.db")
    assert list_feedback.main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "secret-path" not in captured.err

    class Engine:
        def dispose(self):
            pass

    def unavailable(*args, **kwargs):
        raise OperationalError("SELECT", {}, Exception("synthetic outage"))

    monkeypatch.setattr(list_feedback, "create_database_engine", Engine)
    monkeypatch.setattr(list_feedback, "list_all", unavailable)
    assert list_feedback.main([]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "synthetic outage" not in captured.err


@postgres
def test_delete_command_is_scoped_to_issuer_and_subject(setup, monkeypatch, capsys):
    engine = setup[0].engine
    issuer = "https://identity.example"
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:i"), {"i": issuer})
        other = uuid4()
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, 'https://other', 'member')"),
            {"id": other},
        )
    plant(engine, setup[3]["member"], 2, message="Private words")
    plant(engine, other, 1)
    plant(engine, setup[3]["owner"], 1)
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", issuer)
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", issuer + "/jwks")
    borrowed = lend(monkeypatch, delete_feedback, engine)
    assert delete_feedback.main(["--subject", "member"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "Deleted 2 feedback message(s).\n" and captured.err == ""
    assert scalar(engine, "SELECT count(*) FROM pilot_feedback") == 2
    assert delete_feedback.main(["--subject", "member"]) == 0
    assert capsys.readouterr().out == "Deleted 0 feedback message(s).\n"
    assert borrowed.disposed == 2


@pytest.mark.parametrize("subject", ["", "x" * 256, "bad\nsubject", "bad\x7f"])
def test_delete_command_rejects_invalid_subject_before_database(monkeypatch, capsys, subject):
    def fail():
        raise AssertionError("database must not be opened")

    monkeypatch.setattr(delete_feedback, "create_database_engine", fail)
    assert delete_feedback.main(["--subject", subject]) == 2
    assert capsys.readouterr().out == ""


def test_delete_command_reports_missing_settings_without_values(monkeypatch, capsys):
    for name in ("FLOWPILOT_OIDC_ISSUER", "FLOWPILOT_OIDC_AUDIENCE", "FLOWPILOT_OIDC_JWKS_URL"):
        monkeypatch.delenv(name, raising=False)
    assert delete_feedback.main(["--subject", "auth0|secret-subject"]) == 2
    monkeypatch.setenv("FLOWPILOT_OIDC_ISSUER", "https://identity.example")
    monkeypatch.setenv("FLOWPILOT_OIDC_AUDIENCE", "flowpilot-api")
    monkeypatch.setenv("FLOWPILOT_OIDC_JWKS_URL", "https://identity.example/jwks")
    monkeypatch.setenv("FLOWPILOT_DATABASE_URL", "sqlite:///secret-path.db")
    assert delete_feedback.main(["--subject", "auth0|secret-subject"]) == 2

    class Engine:
        def dispose(self):
            pass

    def unavailable(*args):
        raise OperationalError("DELETE", {}, Exception("synthetic outage"))

    monkeypatch.setattr(delete_feedback, "create_database_engine", Engine)
    monkeypatch.setattr(delete_feedback, "delete_for_subject", unavailable)
    assert delete_feedback.main(["--subject", "auth0|secret-subject"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "secret-subject" not in captured.err and "secret-path" not in captured.err
