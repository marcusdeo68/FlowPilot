"""Durable per-account write rate limits (0077): settings, windows, races, scope, purge."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient
from flowpilot_api import purge_expired, retention
from flowpilot_api.browser_sessions import COOKIE_NAME
from flowpilot_api.storage import SCHEMA_REVISION
from flowpilot_api.work_service import Principal
from flowpilot_api.workspace_api import create_workspace_app
from flowpilot_api.write_limits import (
    WRITE_LIMIT_DETAIL,
    WriteLimiter,
    WriteLimits,
    WriteLimitUnavailable,
    WriteRateLimited,
    WriteWindows,
    retry_after,
)
from sqlalchemy import create_engine, event, text

ISSUER = "https://identity.example"
ORIGIN = "http://127.0.0.1"
T0 = datetime(2030, 1, 7, 9, 0, tzinfo=UTC)
LIMITED = {"detail": WRITE_LIMIT_DETAIL}


# Settings ---------------------------------------------------------------------


def test_defaults_and_valid_settings():
    assert WriteLimits.from_environment({}) == WriteLimits(per_minute=120, per_day=2000)
    assert WriteLimits.from_environment(
        {"FLOWPILOT_WRITE_LIMIT_PER_MINUTE": "10", "FLOWPILOT_WRITE_LIMIT_PER_DAY": "100"}
    ) == WriteLimits(per_minute=10, per_day=100)
    assert WriteLimits.from_environment(
        {"FLOWPILOT_WRITE_LIMIT_PER_MINUTE": "10000", "FLOWPILOT_WRITE_LIMIT_PER_DAY": "1000000"}
    ) == WriteLimits(per_minute=10_000, per_day=1_000_000)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "9"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "10001"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "0"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "-5"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "1e3"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", " 60"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "60\n"),
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "١٢٠"),  # Arabic-Indic digits
        ("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", ""),
        ("FLOWPILOT_WRITE_LIMIT_PER_DAY", "99"),
        ("FLOWPILOT_WRITE_LIMIT_PER_DAY", "1000001"),
        ("FLOWPILOT_WRITE_LIMIT_PER_DAY", "0"),
        ("FLOWPILOT_WRITE_LIMIT_PER_DAY", "２０００"),  # full-width digits
        ("FLOWPILOT_WRITE_LIMIT_PER_DAY", "2000.0"),
    ],
)
def test_invalid_settings_fail_with_the_variable_name(name, value):
    with pytest.raises(ValueError, match=name):
        WriteLimits.from_environment({name: value})


def test_daily_limit_must_cover_the_minute_limit():
    with pytest.raises(ValueError, match="at least FLOWPILOT_WRITE_LIMIT_PER_MINUTE"):
        WriteLimits.from_environment(
            {"FLOWPILOT_WRITE_LIMIT_PER_MINUTE": "500", "FLOWPILOT_WRITE_LIMIT_PER_DAY": "400"}
        )
    with pytest.raises(ValueError):
        WriteLimits(per_minute=5, per_day=4)
    with pytest.raises(ValueError):
        WriteLimits(per_minute=0, per_day=4)


def test_invalid_settings_fail_at_app_startup(monkeypatch, token_tools):
    monkeypatch.setenv("FLOWPILOT_WRITE_LIMIT_PER_MINUTE", "5")
    with pytest.raises(ValueError, match="FLOWPILOT_WRITE_LIMIT_PER_MINUTE"):
        create_workspace_app(engine=create_engine("postgresql+psycopg://"), verifier=token_tools[1])


def windows(minute_at, minute_writes, day_at, day_writes, now):
    return WriteWindows(minute_at, minute_writes, day_at, day_writes, now)


def test_retry_after_waits_for_every_exceeded_window():
    limits = WriteLimits(per_minute=3, per_day=10)
    # Only the minute window is exceeded: 23 seconds remain of it.
    assert retry_after(windows(T0, 3, T0, 4, T0 + timedelta(seconds=37)), limits) == 23
    # Fractions round up so a client never retries early.
    assert retry_after(windows(T0, 3, T0, 4, T0 + timedelta(seconds=59.5)), limits) == 1
    # Only the day window: the rest of the day.
    later = T0 + timedelta(hours=1)
    assert retry_after(windows(later, 1, T0, 10, later), limits) == 23 * 3600
    # Both windows: the later of the two.
    assert retry_after(windows(later, 3, T0, 10, later), limits) == 23 * 3600
    # Clamped to 1..86400 even for odd clocks.
    assert retry_after(windows(T0, 3, T0, 4, T0 + timedelta(minutes=5)), limits) == 1
    assert retry_after(windows(T0, 1, T0, 10, T0 - timedelta(days=3)), limits) == 86400


# PostgreSQL ---------------------------------------------------------------------


def auth(sign, subject="member", scope="flowpilot:read flowpilot:write"):
    return {"Authorization": "Bearer " + sign(subject, overrides={"scope": scope})}


def row(engine, subject="member"):
    with engine.connect() as connection:
        found = (
            connection.execute(
                text("SELECT * FROM write_rate_limits WHERE subject=:s"), {"s": subject}
            )
            .mappings()
            .one_or_none()
        )
    return None if found is None else dict(found)


def count(engine, sql, **params):
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def seed(engine, subject, minute_writes, day_writes=None, *, issuer=ISSUER):
    """Put a principal's current windows at the given counts, starting now."""
    with engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO write_rate_limits
                (issuer, subject, minute_start, minute_writes, day_start, day_writes)
                VALUES (:i, :s, now(), :m, now(), :d)
                ON CONFLICT (issuer, subject) DO UPDATE SET minute_start=now(),
                    minute_writes=:m, day_start=now(), day_writes=:d"""),
            {"i": issuer, "s": subject, "m": minute_writes, "d": day_writes or minute_writes},
        )


@pytest.fixture
def limited_app(setup, token_tools):
    """Build clients with small limits and, optionally, a test clock or browser origin."""
    service, workspace, _, users = setup
    config, verifier, sign = token_tools
    with service.engine.begin() as connection:
        connection.execute(text("UPDATE users SET issuer=:issuer"), {"issuer": config.issuer})
    clients = []

    def build(per_minute=3, per_day=100, *, clock=None, origin=None):
        app = create_workspace_app(
            engine=service.engine,
            verifier=verifier,
            browser_origin=origin,
            write_limits=WriteLimits(per_minute=per_minute, per_day=per_day),
            write_clock=clock,
        )
        client = TestClient(app, base_url=origin or ORIGIN)
        clients.append(client.__enter__())
        return client

    yield build, service.engine, workspace, users, sign
    for client in clients:
        client.__exit__(None, None, None)


def create_task(client, workspace, headers, title="Synthetic task"):
    return client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=headers,
        json={"item": {"kind": "task", "title": title}},
    )


def work_count(engine):
    return count(engine, "SELECT count(*) FROM work_items")


@pytest.mark.postgres
def test_fourth_write_in_a_minute_is_refused_without_running(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3)
    for index in range(3):
        assert create_task(client, workspace, auth(sign), f"Task {index}").status_code == 201
    before = work_count(engine)
    refused = create_task(client, workspace, auth(sign), "SYNTHETIC-SECRET-MARK")
    assert refused.status_code == 429
    assert refused.json() == LIMITED
    assert 1 <= int(refused.headers["retry-after"]) <= 60
    assert refused.headers["cache-control"] == "no-store"
    assert refused.headers["x-content-type-options"] == "nosniff"
    assert refused.headers["x-frame-options"] == "DENY"
    assert "SYNTHETIC-SECRET-MARK" not in refused.text
    assert work_count(engine) == before
    stored = row(engine)
    assert stored is not None
    # A refusal stores nothing: the counts are still the three admitted writes.
    assert (stored["minute_writes"], stored["day_writes"]) == (3, 3)


@pytest.mark.postgres
def test_minute_window_rolls_over_and_refusals_do_not_move_it(limited_app):
    build, engine, workspace, _, sign = limited_app
    now = [T0]
    client = build(per_minute=3, clock=lambda: now[0])
    for _ in range(3):
        assert create_task(client, workspace, auth(sign)).status_code == 201
    first = row(engine)
    assert first is not None and first["minute_start"] == T0 and first["minute_writes"] == 3

    now[0] = T0 + timedelta(seconds=30)
    refused = create_task(client, workspace, auth(sign))
    assert (refused.status_code, refused.headers["retry-after"]) == (429, "30")
    assert row(engine) == first

    now[0] = T0 + timedelta(seconds=59.5)
    refused = create_task(client, workspace, auth(sign))
    assert (refused.status_code, refused.headers["retry-after"]) == (429, "1")
    assert row(engine) == first

    now[0] = T0 + timedelta(seconds=60)
    assert create_task(client, workspace, auth(sign)).status_code == 201
    assert row(engine) == {
        **first,
        "minute_start": now[0],
        "minute_writes": 1,
        "day_writes": 4,
    }


@pytest.mark.postgres
def test_daily_limit_refuses_until_the_day_window_ends(setup):
    engine = setup[0].engine
    now = [T0]
    limiter = WriteLimiter(engine, WriteLimits(per_minute=2, per_day=3), lambda: now[0])
    member = Principal(ISSUER, "member")
    for minutes in (0, 1, 2):
        now[0] = T0 + timedelta(minutes=minutes)
        limiter.admit(member)
    now[0] = T0 + timedelta(minutes=3)
    with pytest.raises(WriteRateLimited) as refused:
        limiter.admit(member)
    assert refused.value.retry_after == 86400 - 180
    stored = row(engine)
    assert stored is not None
    # The minute window had ended but the request was refused, so it did not move.
    assert stored["minute_start"] == T0 + timedelta(minutes=2)
    assert (stored["minute_writes"], stored["day_writes"]) == (1, 3)

    now[0] = T0 + timedelta(days=1)
    limiter.admit(member)
    stored = row(engine)
    assert stored is not None
    assert (stored["day_start"], stored["day_writes"], stored["minute_writes"]) == (now[0], 1, 1)


@pytest.mark.postgres
def test_a_refusal_preserves_the_row_when_limits_are_lowered(setup):
    engine = setup[0].engine
    now = [T0]
    member = Principal(ISSUER, "member")
    generous = WriteLimiter(engine, WriteLimits(per_minute=10, per_day=100), lambda: now[0])
    for seconds in range(5):
        now[0] = T0 + timedelta(seconds=seconds)
        generous.admit(member)
    before = row(engine)
    assert before is not None and (before["minute_writes"], before["day_writes"]) == (5, 5)
    # An operator lowers the limits mid-window: the next request is refused,
    # and the admitted counts and window starts are kept exactly.
    strict = WriteLimiter(engine, WriteLimits(per_minute=3, per_day=4), lambda: now[0])
    with pytest.raises(WriteRateLimited) as refused:
        strict.admit(member)
    assert row(engine) == before
    assert refused.value.retry_after == 86400 - 4
    # Raising them again admits the next write on top of the real counts.
    generous.admit(member)
    after = row(engine)
    assert after is not None and (after["minute_writes"], after["day_writes"]) == (6, 6)


@pytest.mark.postgres
def test_a_day_is_86400_seconds_in_any_session_time_zone(setup):
    """Across the US spring DST change, interval '1 day' is 23 hours in that zone."""
    engine = setup[0].engine
    start = datetime(2030, 3, 9, 12, 0, tzinfo=UTC)  # the day before US DST starts
    now = [start]
    member = Principal(ISSUER, "member")
    limiter = WriteLimiter(engine, WriteLimits(per_minute=1, per_day=1), lambda: now[0])

    # Run the limiter on connections whose session zone observes DST.
    def los_angeles(dbapi_connection, _record):
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE 'America/Los_Angeles'")

    event.listen(engine, "connect", los_angeles)
    try:
        engine.dispose()
        limiter.admit(member)
        now[0] = start + timedelta(hours=23, minutes=30)
        with pytest.raises(WriteRateLimited) as refused:
            limiter.admit(member)
        assert refused.value.retry_after == 30 * 60
        now[0] = start + timedelta(hours=24)
        limiter.admit(member)
    finally:
        event.remove(engine, "connect", los_angeles)
        engine.dispose()


def race(limiter, principal, attempts):
    barrier = threading.Barrier(attempts)
    outcomes = []

    def attempt():
        barrier.wait()
        try:
            limiter.admit(principal)
            outcomes.append("admitted")
        except WriteRateLimited:
            outcomes.append("limited")

    threads = [threading.Thread(target=attempt) for _ in range(attempts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(outcomes) == attempts
    return outcomes.count("admitted")


@pytest.mark.postgres
@pytest.mark.parametrize("existing", [0, 2])
def test_parallel_writes_never_pass_the_limit(setup, existing):
    engine = setup[0].engine
    if existing:
        seed(engine, "member", existing)
    limiter = WriteLimiter(engine, WriteLimits(per_minute=5, per_day=100))
    # Twelve threads fit the default pool of 5 plus 10 overflow connections.
    assert race(limiter, Principal(ISSUER, "member"), 12) == 5 - existing
    stored = row(engine)
    assert stored is not None
    assert (stored["minute_writes"], stored["day_writes"]) == (5, 5)


@pytest.mark.postgres
def test_one_account_limit_never_affects_another(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3)
    seed(engine, "member", 3)
    assert create_task(client, workspace, auth(sign)).status_code == 429
    assert create_task(client, workspace, auth(sign, "owner")).status_code == 201
    owner = row(engine, "owner")
    assert owner is not None and owner["minute_writes"] == 1


@pytest.mark.postgres
def test_a_limited_account_can_still_read_and_search(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3)
    seed(engine, "member", 4, 4)
    base = f"/api/v2/workspaces/{workspace}"
    assert client.get(base + "/work", headers=auth(sign)).status_code == 200
    assert client.get("/api/v2/me", headers=auth(sign)).status_code in (200, 404)
    search = client.post(base + "/work-page/search", headers=auth(sign), json={"q": ""})
    assert search.status_code == 200
    sorted_search = client.post(
        base + "/work-page/sorted/search", headers=auth(sign), json={"sort": "due"}
    )
    assert sorted_search.status_code == 200, sorted_search.text
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    stored = row(engine)
    assert stored is not None and (stored["minute_writes"], stored["day_writes"]) == (4, 4)


def start_session(client, sign, subject="member"):
    return client.post(
        "/api/v2/session",
        headers={"Authorization": f"Bearer {sign(subject)}", "Origin": ORIGIN},
    )


@pytest.mark.postgres
def test_a_limited_cookie_session_can_still_check_and_end_its_session(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3, origin=ORIGIN)
    started = start_session(client, sign)
    assert started.status_code == 201
    csrf = started.json()["csrf_token"]
    seed(engine, "member", 3)
    refused = create_task(client, workspace, {"Origin": ORIGIN, "X-CSRF-Token": csrf})
    assert (refused.status_code, refused.json()) == (429, LIMITED)
    assert client.get("/api/v2/session", headers={"X-CSRF-Token": csrf}).status_code == 200
    ended = client.delete("/api/v2/session", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf})
    assert ended.status_code == 204
    assert COOKIE_NAME in ended.headers["set-cookie"] and "Max-Age=0" in ended.headers["set-cookie"]
    assert count(engine, "SELECT count(*) FROM browser_sessions WHERE revoked_at IS NULL") == 0
    stored = row(engine)
    assert stored is not None and stored["minute_writes"] == 3


@pytest.mark.postgres
def test_starting_a_session_counts_and_is_refused_when_limited(limited_app):
    build, engine, _, _, sign = limited_app
    client = build(per_minute=3, origin=ORIGIN)
    assert start_session(client, sign).status_code == 201
    stored = row(engine)
    assert stored is not None and stored["minute_writes"] == 1
    seed(engine, "member", 3)
    client.cookies.clear()
    refused = start_session(client, sign)
    assert (refused.status_code, refused.json()) == (429, LIMITED)
    assert COOKIE_NAME not in refused.headers.get("set-cookie", "")
    assert count(engine, "SELECT count(*) FROM browser_sessions") == 1
    # The origin check runs first, so a cross-site page cannot spend someone's writes.
    client.cookies.clear()
    foreign = client.post(
        "/api/v2/session",
        headers={"Authorization": f"Bearer {sign('owner')}", "Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403
    assert row(engine, "owner") is None


@pytest.mark.postgres
def test_requests_rejected_before_the_hook_store_nothing(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3)
    path = f"/api/v2/workspaces/{workspace}/work"
    body = {"item": {"kind": "task", "title": "Synthetic"}}
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, json=body, headers={"Authorization": "Bearer nope"}).status_code == 401
    read_only = client.post(path, json=body, headers=auth(sign, scope="flowpilot:read"))
    assert read_only.status_code == 403
    oversize = client.post(
        path,
        headers={**auth(sign), "Content-Type": "application/json"},
        content=b'{"item": {"kind": "task", "title": "' + b"x" * 2_000_000 + b'"}}',
    )
    assert oversize.status_code == 413
    malformed = client.post(
        path, headers={**auth(sign), "Content-Type": "application/json"}, content=b"{"
    )
    assert malformed.status_code == 422
    assert count(engine, "SELECT count(*) FROM write_rate_limits") == 0

    cookie_client = build(per_minute=3, origin=ORIGIN)
    started = start_session(cookie_client, sign, "owner")
    assert started.status_code == 201
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM write_rate_limits"))
    bad_csrf = create_task(cookie_client, workspace, {"Origin": ORIGIN, "X-CSRF-Token": "0" * 64})
    assert bad_csrf.status_code == 403
    foreign = create_task(
        cookie_client,
        workspace,
        {"Origin": "https://evil.example", "X-CSRF-Token": started.json()["csrf_token"]},
    )
    assert foreign.status_code == 403
    assert count(engine, "SELECT count(*) FROM write_rate_limits") == 0


@pytest.mark.postgres
def test_admitted_writes_that_fail_still_count(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3)
    invalid = client.post(
        f"/api/v2/workspaces/{workspace}/work",
        headers=auth(sign),
        json={"item": {"kind": "task"}},
    )
    assert invalid.status_code == 422
    missing = client.post(
        "/api/v2/workspaces/00000000-0000-4000-8000-000000000000/work",
        headers=auth(sign),
        json={"item": {"kind": "task", "title": "Nowhere"}},
    )
    assert missing.status_code in (403, 404)
    stored = row(engine)
    assert stored is not None and stored["minute_writes"] == 2


@pytest.mark.postgres
def test_limiter_failure_returns_503_without_running_the_route(limited_app):
    build, engine, workspace, _, sign = limited_app
    client = build(per_minute=3)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE write_rate_limits RENAME TO write_rate_limits_gone"))
    failed = create_task(client, workspace, auth(sign))
    assert failed.status_code == 503
    assert failed.json() == {"detail": "Changes are temporarily unavailable"}
    assert failed.headers["x-content-type-options"] == "nosniff"
    assert work_count(engine) == 0


def test_unreachable_database_is_unavailable():
    # Nothing listens on port 9; the connection error must not escape as a 500.
    engine = create_engine(
        "postgresql+psycopg://synthetic:synthetic@127.0.0.1:9/none_test",
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
    )
    try:
        with pytest.raises(WriteLimitUnavailable):
            WriteLimiter(engine, WriteLimits()).admit(Principal(ISSUER, "member"))
    finally:
        engine.dispose()


@pytest.mark.postgres
def test_feedback_while_limited_gets_the_general_message(limited_app):
    build, engine, _, _, sign = limited_app
    client = build(per_minute=3)
    seed(engine, "member", 3)
    refused = client.post("/api/v2/feedback", headers=auth(sign), json={"message": "Hello"})
    assert (refused.status_code, refused.json()) == (429, LIMITED)
    assert count(engine, "SELECT count(*) FROM pilot_feedback") == 0


# Retention and migration --------------------------------------------------------


@pytest.mark.postgres
def test_purge_deletes_only_stale_counters(pg, monkeypatch, capsys):
    engine, _ = pg
    with engine.begin() as connection:
        for subject, age in (("stale", "3 days"), ("older", "10 days"), ("fresh", "1 day")):
            connection.execute(
                text("""INSERT INTO write_rate_limits VALUES
                    (:i, :s, now() - CAST(:a AS interval), 1, now() - CAST(:a AS interval), 1)"""),
                {"i": ISSUER, "s": subject, "a": age},
            )
    with engine.begin() as connection:
        assert retention.purge_write_limits(connection, batch=1) == 1
        with pytest.raises(ValueError):
            retention.purge_write_limits(connection, batch=0)

    class Engine:
        def __getattr__(self, name):
            return getattr(engine, name)

        def dispose(self):
            pass

    monkeypatch.setattr(purge_expired, "create_database_engine", Engine)
    assert purge_expired.main([]) == 0
    assert capsys.readouterr().out == (
        "Deleted 0 sign-in record(s) and 0 session(s).\nDeleted 1 write-limit record(s).\n"
    )
    assert count(engine, "SELECT string_agg(subject, ',') FROM write_rate_limits") == "fresh"
    assert purge_expired.main([]) == 0
    assert capsys.readouterr().out == "Deleted 0 sign-in record(s) and 0 session(s).\n"


@pytest.mark.postgres
def test_migration_round_trips_with_counters_present(pg):
    engine, config = pg
    seed(engine, "member", 2)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0020_ai_usage")
        assert connection.execute(text("SELECT to_regclass('write_rate_limits')")).scalar() is None
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT to_regclass('write_rate_limits')")).scalar()
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == SCHEMA_REVISION
            == "0022_evidence_event_audience"
        )
    with engine.begin() as connection:
        columns = set(
            connection.execute(
                text("""SELECT column_name FROM information_schema.columns
                WHERE table_name='write_rate_limits' AND table_schema=current_schema()""")
            ).scalars()
        )
    assert columns == {
        "issuer",
        "subject",
        "minute_start",
        "minute_writes",
        "day_start",
        "day_writes",
    }
