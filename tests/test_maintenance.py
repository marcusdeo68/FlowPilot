"""The keyed route that starts the retention cleanup (0120)."""

import threading

import pytest
import test_slack_import as si
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flowpilot_api import maintenance_routes as mr
from flowpilot_api.slack_client import SlackRateLimited, SlackTokenDead, SlackUnavailable
from flowpilot_api.slack_connections import SlackConnectionService
from flowpilot_api.slack_import import expire_removed
from flowpilot_api.workspace_api import create_workspace_app
from sqlalchemy import text

KEY = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJ0123456"  # Synthetic.
AUTH = {"Authorization": f"Bearer {KEY}"}
env, connected = si.env, si.connected


@pytest.mark.parametrize("value", ["", "short", "a" * 43, KEY + "\n", KEY[:-1] + "!", KEY + "a"])
def test_a_weak_key_stops_the_app_without_being_shown(monkeypatch, token_tools, value):
    monkeypatch.setenv("FLOWPILOT_DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x_test")
    monkeypatch.setenv("FLOWPILOT_CLEANUP_KEY", value)
    with pytest.raises(ValueError, match="FLOWPILOT_CLEANUP_KEY") as error:
        create_workspace_app(verifier=token_tools[1])
    assert not value or value not in str(error.value)


def test_the_route_does_not_exist_without_a_key(token_tools, monkeypatch):
    monkeypatch.setenv("FLOWPILOT_DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x_test")
    with TestClient(
        create_workspace_app(verifier=token_tools[1]), base_url="http://127.0.0.1"
    ) as client:
        assert client.post(mr.PATH, headers=AUTH).status_code == 404
    monkeypatch.setenv("FLOWPILOT_CLEANUP_KEY", KEY)
    with TestClient(
        create_workspace_app(verifier=token_tools[1]), base_url="http://127.0.0.1"
    ) as client:
        assert client.post(mr.PATH).status_code == 401
        assert client.get(mr.PATH, headers=AUTH).status_code == 405
        # The key opens nothing else.
        assert client.get("/api/v2/me", headers=AUTH).status_code == 401


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [("Authorization", KEY)],
        [("Authorization", f"Basic {KEY}")],
        [("Authorization", f"Bearer {KEY[:-1]}7")],
        [("Authorization", f"Bearer {KEY}é".encode())],
        [("Authorization", f"Bearer {KEY}"), ("Authorization", f"Bearer {KEY}")],
        [("Cookie", f"key={KEY}")],
    ],
)
def test_only_the_exact_key_starts_it(monkeypatch, headers):
    def never(*_, **__):
        raise AssertionError("The cleanup must not start")

    monkeypatch.setattr(mr, "run_cleanup", never)
    app = FastAPI()
    app.include_router(mr.maintenance_routes(KEY, None, None))  # pyright: ignore[reportArgumentType]
    refused = TestClient(app).post(mr.PATH, headers=headers)
    assert refused.status_code == 401 and KEY not in refused.text
    assert refused.headers["www-authenticate"] == "Bearer"


@pytest.fixture
def cleanup(env):
    now = [1000.0]
    app = FastAPI()
    app.include_router(
        mr.maintenance_routes(KEY, env.engine, si.service(env), clock=lambda: now[0])
    )
    client = TestClient(app)

    def post():
        answer = client.post(mr.PATH, headers=AUTH)
        return answer.status_code, answer.json()["result"]

    post.now = now  # pyright: ignore[reportFunctionMemberAccess]
    return post


@pytest.mark.postgres
def test_it_deletes_what_a_person_removed_in_slack(env, connected, cleanup, caplog, capfd):
    env.fake.reacted = [si.reacted(1)]
    si.run(env, connected)
    env.fake.identity_error = SlackTokenDead("token")
    assert cleanup() == (200, "finished")
    assert si.sources(env) == [] and si.ledger(env) == []
    out = capfd.readouterr()
    assert KEY not in caplog.text + out.out + out.err


@pytest.mark.postgres
@pytest.mark.parametrize("problem", [SlackUnavailable("timeout"), SlackRateLimited("slow")])
def test_an_unchecked_connection_is_a_partial_result(env, connected, cleanup, problem):
    env.fake.reacted = [si.reacted(1)]
    si.run(env, connected)
    env.fake.identity_error = problem
    assert cleanup() == (424, "partial")
    assert cleanup() == (429, "too_soon")
    assert len(si.sources(env)) == 1
    env.fake.identity_error = None
    cleanup.now[0] += 61
    assert cleanup() == (200, "finished")


@pytest.mark.postgres
def test_slack_off_with_someone_connected_is_partial(env, connected):
    app = FastAPI()
    off = SlackConnectionService(env.engine, si.OFF, origin=si.ORIGIN)
    app.include_router(mr.maintenance_routes(KEY, env.engine, off))
    assert TestClient(app).post(mr.PATH, headers=AUTH).status_code == 424


@pytest.mark.postgres
def test_one_run_at_a_time_across_processes(env, cleanup):
    with env.engine.begin() as other:
        other.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": mr._LOCK})
        assert cleanup() == (409, "running")
    assert cleanup() == (200, "finished")


@pytest.mark.postgres
def test_a_database_error_is_reported_and_releases_the_lock(env, cleanup, monkeypatch):
    with monkeypatch.context() as broken:
        broken.setattr(
            mr, "run_cleanup", lambda engine, *_, **__: engine.connect().execute(text("SELECT x"))
        )
        assert cleanup() == (503, "failed")
    cleanup.now[0] += 61
    assert cleanup() == (200, "finished")


@pytest.mark.postgres
def test_other_requests_go_on_while_it_runs(env, token_tools, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow(*_, **__):
        started.set()
        assert release.wait(20)
        raise AssertionError  # The outcome does not matter here.

    monkeypatch.setattr(mr, "run_cleanup", slow)
    app = create_workspace_app(engine=env.engine, verifier=token_tools[1], cleanup_key=KEY)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        statuses = []
        thread = threading.Thread(
            target=lambda: statuses.append(client.post(mr.PATH, headers=AUTH).status_code)
        )
        thread.start()
        try:
            assert started.wait(20)
            assert client.get("/healthz").status_code == 200
            assert statuses == []
        finally:
            release.set()
            thread.join(20)
        assert statuses == [500]


@pytest.mark.postgres
def test_connections_past_the_time_limit_are_not_checked(env, connected):
    env.fake.identity_error = SlackTokenDead("token")
    times = iter([0.0, 120.0])
    assert expire_removed(si.service(env), seconds=120, clock=lambda: next(times)) == (0, 1)
    assert expire_removed(si.service(env), seconds=120) == (1, 0)


@pytest.mark.postgres
def test_the_hosted_address_rules_come_first(pg, token_tools, monkeypatch):
    origin = "https://flowpilot-test.up.railway.app"
    monkeypatch.setenv("FLOWPILOT_RAILWAY_EDGE", "1")
    monkeypatch.setenv("FLOWPILOT_PROBE_HOST", "healthcheck.railway.app")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "")
    app = create_workspace_app(
        engine=pg[0], verifier=token_tools[1], hosted=True, browser_origin=origin, cleanup_key=KEY
    )
    https = {"X-Forwarded-Proto": "https"}
    with TestClient(app, base_url=origin.replace("https", "http")) as client:
        assert client.post(mr.PATH, headers=AUTH).status_code == 404
        wrong = {**AUTH, **https, "Host": "wrong.example"}
        assert client.post(mr.PATH, headers=wrong).status_code == 404
        assert client.post(mr.PATH, headers=https).status_code == 401
        answer = client.post(mr.PATH, headers={**AUTH, **https})
        assert (answer.status_code, answer.json()) == (200, {"result": "finished"})
