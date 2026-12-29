"""Load step: write validated rows to PostgreSQL with idempotent upserts.

Re-running the pipeline for the same window never creates duplicates:
each table has a natural primary key and loads use ON CONFLICT DO UPDATE.
'actual' intensity values arrive later than forecasts, so an upsert keeps
an existing actual if the new record does not have one yet.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

from .transform import GenerationRow, IntensityRow
from .validate import Rejected

log = logging.getLogger(__name__)

SQL_DIR = Path(os.getenv("SQL_DIR", Path(__file__).resolve().parents[2] / "sql"))

UPSERT_INTENSITY = """
INSERT INTO grid.carbon_intensity
    (period_start, period_end, forecast, actual, intensity_index, loaded_run_id, updated_at)
VALUES (%s, %s, %s, %s, %s, %s, now())
ON CONFLICT (period_start) DO UPDATE SET
    period_end      = EXCLUDED.period_end,
    forecast        = EXCLUDED.forecast,
    actual          = COALESCE(EXCLUDED.actual, grid.carbon_intensity.actual),
    intensity_index = EXCLUDED.intensity_index,
    loaded_run_id   = EXCLUDED.loaded_run_id,
    updated_at      = now()
"""

UPSERT_GENERATION = """
INSERT INTO grid.generation_mix
    (period_start, period_end, fuel, perc, loaded_run_id, updated_at)
VALUES (%s, %s, %s, %s, %s, now())
ON CONFLICT (period_start, fuel) DO UPDATE SET
    period_end    = EXCLUDED.period_end,
    perc          = EXCLUDED.perc,
    loaded_run_id = EXCLUDED.loaded_run_id,
    updated_at    = now()
"""


def connect(database_url: str):
    import psycopg  # imported here so unit tests and --dry-run work without it

    return psycopg.connect(database_url)


def apply_sql_file(conn, path: Path) -> None:
    with conn.cursor() as cur:
        cur.execute(path.read_text())
    conn.commit()


def ensure_schema(conn) -> None:
    apply_sql_file(conn, SQL_DIR / "schema.sql")
    apply_sql_file(conn, SQL_DIR / "views.sql")


def start_run(conn, run_id: str, window_start: datetime, window_end: datetime) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO grid.etl_runs (run_id, window_start, window_end) VALUES (%s, %s, %s)",
            (run_id, window_start, window_end),
        )
    conn.commit()


def finish_run(conn, run_id: str, status: str, rows_extracted: int, rows_loaded: int,
               rows_rejected: int, message: str = "") -> None:
    with conn.cursor() as cur:
        cur.execute(
            """UPDATE grid.etl_runs
               SET finished_at = now(), status = %s, rows_extracted = %s,
                   rows_loaded = %s, rows_rejected = %s, message = %s
               WHERE run_id = %s""",
            (status, rows_extracted, rows_loaded, rows_rejected, message[:2000], run_id),
        )
    conn.commit()


def load_intensity(conn, rows: list[IntensityRow], run_id: str) -> int:
    params = [(r.period_start, r.period_end, r.forecast, r.actual, r.intensity_index, run_id)
              for r in rows]
    with conn.cursor() as cur:
        cur.executemany(UPSERT_INTENSITY, params)
    log.info("upserted %d intensity rows", len(params))
    return len(params)


def load_generation(conn, rows: list[GenerationRow], run_id: str) -> int:
    params = [(r.period_start, r.period_end, r.fuel, r.perc, run_id) for r in rows]
    with conn.cursor() as cur:
        cur.executemany(UPSERT_GENERATION, params)
    log.info("upserted %d generation rows", len(params))
    return len(params)


def save_rejected(conn, rejected: list[Rejected], run_id: str) -> int:
    if not rejected:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO grid.rejected_records (run_id, dataset, record_key, reason) "
            "VALUES (%s, %s, %s, %s)",
            [(run_id, r.dataset, r.key, r.reason) for r in rejected],
        )
    return len(rejected)


def count_in_window(conn, table: str, window_start: datetime, window_end: datetime) -> int:
    if table not in {"grid.carbon_intensity", "grid.generation_mix"}:
        raise ValueError(f"unexpected table {table}")
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT COUNT(*) FROM {table} WHERE period_start >= %s AND period_start < %s",
            (window_start, window_end),
        )
        return int(cur.fetchone()[0])


def sum_forecast_in_window(conn, window_start: datetime, window_end: datetime) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(SUM(forecast), 0) FROM grid.carbon_intensity "
            "WHERE period_start >= %s AND period_start < %s",
            (window_start, window_end),
        )
        return int(cur.fetchone()[0])
