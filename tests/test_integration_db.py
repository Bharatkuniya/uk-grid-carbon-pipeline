"""End-to-end test against a real PostgreSQL database.

Runs only when DATABASE_URL is set and psycopg is installed (it is in CI,
where GitHub Actions starts a Postgres service container).
"""

import os

import pytest

psycopg = pytest.importorskip("psycopg")
if not os.getenv("DATABASE_URL"):
    pytest.skip("DATABASE_URL not set", allow_module_level=True)

from conftest import FakeSession  # noqa: E402
from gridcarbon.extract import CarbonIntensityClient  # noqa: E402
from gridcarbon.pipeline import run  # noqa: E402
from test_pipeline import settings  # noqa: E402


@pytest.fixture
def db_settings(tmp_path):
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url) as conn:
        conn.execute("DROP SCHEMA IF EXISTS grid CASCADE")
    return settings(tmp_path, database_url=url)


def _count(url, sql):
    with psycopg.connect(url) as conn:
        return conn.execute(sql).fetchone()[0]


def test_full_run_loads_and_reconciles(db_settings, day):
    start, end = day
    client = CarbonIntensityClient(session=FakeSession(), backoff_seconds=0)
    result = run(db_settings, start, end, client=client)
    assert result.status == "success", result.messages
    url = db_settings.database_url
    assert _count(url, "SELECT COUNT(*) FROM grid.carbon_intensity") == 48
    assert _count(url, "SELECT COUNT(*) FROM grid.generation_mix") == 48 * 9
    assert _count(url, "SELECT status FROM grid.etl_runs") == "success"


def test_rerun_is_idempotent(db_settings, day):
    start, end = day
    for _ in range(2):
        client = CarbonIntensityClient(session=FakeSession(), backoff_seconds=0)
        assert run(db_settings, start, end, client=client).status == "success"
    url = db_settings.database_url
    assert _count(url, "SELECT COUNT(*) FROM grid.carbon_intensity") == 48
    assert _count(url, "SELECT COUNT(*) FROM grid.etl_runs") == 2


def test_api_outage_is_recorded_as_failed_run(db_settings, day):
    start, end = day
    client = CarbonIntensityClient(session=FakeSession(fail_first=99), retries=1, backoff_seconds=0)
    assert run(db_settings, start, end, client=client).status == "failed"
    assert _count(db_settings.database_url, "SELECT status FROM grid.etl_runs") == "failed"


def test_views_return_rows(db_settings, day):
    start, end = day
    client = CarbonIntensityClient(session=FakeSession(), backoff_seconds=0)
    run(db_settings, start, end, client=client)
    url = db_settings.database_url
    assert _count(url, "SELECT COUNT(*) FROM grid.v_hourly_profile") == 24
    assert _count(url, "SELECT COUNT(*) FROM grid.v_daily_low_carbon") >= 1
