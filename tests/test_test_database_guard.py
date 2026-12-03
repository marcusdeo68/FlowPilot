"""The shared PostgreSQL fixture refuses a non-test database chosen by connection options (0078)."""

import os

import pytest
from conftest import require_test_database
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.postgres


def configured_url():
    url = os.environ.get("FLOWPILOT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set FLOWPILOT_TEST_DATABASE_URL for real PostgreSQL checks")
    return make_url(url)


def test_guard_accepts_the_configured_test_database():
    engine = create_engine(configured_url(), hide_parameters=True)
    try:
        with engine.connect() as connection:
            require_test_database(connection)
    finally:
        engine.dispose()


def test_guard_rejects_a_database_name_overridden_by_query_options():
    # The URL still names a *_test database, but psycopg's dbname option makes
    # PostgreSQL connect to the maintenance database instead. This test only
    # reads current_database(); it connects to the `postgres` maintenance
    # database of the disposable local or CI test server and writes nothing.
    url = configured_url().update_query_dict({"dbname": "postgres"})
    assert (url.database or "").endswith("_test")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as connection, pytest.raises(pytest.fail.Exception, match="_test"):
            require_test_database(connection)
    finally:
        engine.dispose()
