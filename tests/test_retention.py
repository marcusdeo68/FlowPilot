"""Retention of sign-in and session records, and the 0056 follow-ups (0063)."""

import threading
import time
from uuid import uuid4

import pytest
from alembic import command
from flowpilot_api import login_transactions, purge_expired, retention
from flowpilot_api.login_transactions import LoginBusy, LoginStorageUnavailable
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_login_transactions import service

pytestmark = pytest.mark.postgres


def _login(engine, *, expired_days_ago: float) -> str:
    row, audit = uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO login_transactions
            (id, state_hash, verifier_hash, issuer, audience, client_id, redirect_uri,
             created_at, expires_at)
            VALUES (:id, :state, :verifier, 'https://identity.example', 'flowpilot-api',
                    'synthetic-client', 'http://127.0.0.1:8001/api/v2/login/callback',
                    now() - make_interval(secs => :ago * 86400 + 300),
                    now() - make_interval(secs => :ago * 86400))"""),
            {
                "id": row,
                "state": uuid4().hex * 2,
                "verifier": uuid4().hex * 2,
                "ago": expired_days_ago,
            },
        )
        connection.execute(
            text("""INSERT INTO login_transaction_audit (id, transaction_id, operation)
            VALUES (:audit, :id, 'created')"""),
            {"audit": audit, "id": row},
        )
    return str(row)


def _session(engine, *, expired_days_ago: float, revoked_days_ago: float | None = None) -> str:
    row = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO browser_sessions
            (id, credential_hash, issuer, subject, audience, origin, scopes, expires_at,
             revoked_at)
            VALUES (:id, :hash, 'https://identity.example', 'retention-user', 'flowpilot-api',
                    'http://127.0.0.1', ARRAY['flowpilot:read'], :expires,
                    CASE WHEN CAST(:revoked AS float8) IS NULL THEN NULL
                         ELSE now() - make_interval(secs => CAST(:revoked AS float8) * 86400) END)"""),
            {
                "id": row,
                "hash": uuid4().hex * 2,
                "expires": int(time.time() - expired_days_ago * 86400),
                "revoked": revoked_days_ago,
            },
        )
        connection.execute(
            text("""INSERT INTO browser_session_audit (id, session_id, operation)
            VALUES (:audit, :id, 'created')"""),
            {"audit": uuid4(), "id": row},
        )
    return str(row)


def _ids(engine, table):
    with engine.connect() as connection:
        return {
            str(value) for value in connection.execute(text(f"SELECT id FROM {table}")).scalars()
        }  # noqa: S608


def test_purge_removes_only_records_past_retention(pg):
    engine, _ = pg
    old_login = _login(engine, expired_days_ago=8)
    recent_login = _login(engine, expired_days_ago=6)
    old_session = _session(engine, expired_days_ago=31)
    revoked_long_ago = _session(engine, expired_days_ago=-1, revoked_days_ago=31)
    recently_revoked = _session(engine, expired_days_ago=-1, revoked_days_ago=29)
    recently_expired = _session(engine, expired_days_ago=29)
    active = _session(engine, expired_days_ago=-1)
    with engine.begin() as connection:
        deleted = retention.purge_expired(connection)
    assert deleted == {"login_transactions": 1, "browser_sessions": 2}
    assert _ids(engine, "login_transactions") == {recent_login}
    assert old_login not in _ids(engine, "login_transactions")
    assert _ids(engine, "browser_sessions") == {recently_revoked, recently_expired, active}
    assert old_session not in _ids(engine, "browser_sessions")
    assert revoked_long_ago not in _ids(engine, "browser_sessions")
    with engine.connect() as connection:
        assert (
            connection.execute(text("SELECT count(*) FROM login_transaction_audit")).scalar() == 1
        )
        assert connection.execute(text("SELECT count(*) FROM browser_session_audit")).scalar() == 3


def test_purge_batches_are_bounded(pg):
    engine, _ = pg
    for _ in range(3):
        _login(engine, expired_days_ago=9)
    with engine.begin() as connection:
        assert retention.purge_expired(connection, batch=2)["login_transactions"] == 2
    assert retention.purge_all(engine, batch=2) == {"login_transactions": 1, "browser_sessions": 0}
    with pytest.raises(ValueError), engine.begin() as connection:
        retention.purge_expired(connection, batch=0)


def test_recent_audit_stays_immutable(pg):
    engine, _ = pg
    _login(engine, expired_days_ago=1)
    _session(engine, expired_days_ago=1)
    old = _login(engine, expired_days_ago=10)
    for sql in (
        "DELETE FROM login_transaction_audit",
        "DELETE FROM browser_session_audit",
        "UPDATE login_transaction_audit SET operation='created' WHERE transaction_id=:old",
        "TRUNCATE login_transaction_audit CASCADE",
        "TRUNCATE browser_session_audit CASCADE",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
            connection.execute(text(sql), {"old": old})


def test_sign_in_start_purges_a_batch_and_survives_purge_failure(pg, token_tools, monkeypatch):
    engine, _ = pg
    old = _login(engine, expired_days_ago=8)
    logins = service(engine, token_tools, client_id="synthetic-client")
    logins.begin()
    assert old not in _ids(engine, "login_transactions")

    def broken(*args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("synthetic purge failure"))

    monkeypatch.setattr(login_transactions, "purge_expired", broken)
    logins.begin()
    assert len(_ids(engine, "login_transactions")) == 2


def test_busy_retry_after_reports_when_the_window_reopens(pg, token_tools, monkeypatch):
    engine, _ = pg
    monkeypatch.setattr(login_transactions, "LOGIN_STARTS_PER_HOUR", 2)
    logins = service(engine, token_tools, client_id="synthetic-client")
    logins.begin()
    logins.begin()
    with engine.begin() as connection:
        connection.execute(
            text("""UPDATE login_transactions SET created_at=created_at - interval '50 minutes',
            expires_at=expires_at - interval '50 minutes'""")
        )
    with pytest.raises(LoginBusy) as busy:
        logins.begin()
    assert 590 <= busy.value.retry_after <= 600


def test_start_lock_wait_times_out_as_unavailable(pg, token_tools):
    engine, _ = pg
    logins = service(engine, token_tools, client_id="synthetic-client")
    held = threading.Event()
    release = threading.Event()

    def hold():
        with engine.begin() as connection:
            connection.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": login_transactions._START_LOCK}
            )
            held.set()
            release.wait(20)

    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert held.wait(10)
        started = time.monotonic()
        with pytest.raises(LoginStorageUnavailable):
            logins.begin()
        assert 4 <= time.monotonic() - started < 15
    finally:
        release.set()
        thread.join(30)


def test_purge_command_prints_only_counts(pg, monkeypatch, capsys):
    engine, _ = pg
    _login(engine, expired_days_ago=8)

    class Engine:
        def __getattr__(self, name):
            return getattr(engine, name)

        def dispose(self):
            pass

    monkeypatch.setattr(purge_expired, "create_database_engine", Engine)
    assert purge_expired.main([]) == 0
    assert capsys.readouterr().out == "Deleted 1 sign-in record(s) and 0 session(s).\n"
    assert purge_expired.main(["--now"]) == 2


def test_auth_retention_migration_roundtrip(pg):
    engine, config = pg
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0015_workspace_erasure")
        function = connection.execute(
            text("""SELECT p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
            WHERE t.tgname='browser_session_audit_immutable'
            AND t.tgrelid='browser_session_audit'::regclass""")
        ).scalar_one()
        assert function == "reject_audit_edit"
        command.upgrade(config, "head")
        assert (
            connection.execute(
                text("SELECT to_regclass('ix_browser_sessions_expires_at')")
            ).scalar()
            is not None
        )


def test_sql_failure_inside_purge_savepoint_keeps_sign_in_working(pg, token_tools, monkeypatch):
    engine, _ = pg
    logins = service(engine, token_tools, client_id="synthetic-client")

    def failing(connection, **kwargs):
        connection.execute(text("SELECT 1/0"))

    monkeypatch.setattr(login_transactions, "purge_expired", failing)
    logins.begin()
    logins.begin()
    assert len(_ids(engine, "login_transactions")) == 2
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": login_transactions._START_LOCK}
        ).scalar_one()
        connection.execute(
            text("SELECT pg_advisory_unlock(:key)"), {"key": login_transactions._START_LOCK}
        )
