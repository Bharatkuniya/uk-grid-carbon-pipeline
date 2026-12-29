"""Command-line entry point that runs the whole pipeline.

    python -m gridcarbon.pipeline                 # yesterday (UTC), full run
    python -m gridcarbon.pipeline --days 7        # last 7 whole days
    python -m gridcarbon.pipeline --start 2026-12-01 --end 2026-12-08
    python -m gridcarbon.pipeline --days 2 --dry-run   # extract + validate only, no database

Exit codes: 0 success (warnings allowed), 1 failed.
"""

from __future__ import annotations

import argparse
import logging
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import load
from .alerts import send_alert
from .config import Settings
from .extract import CarbonIntensityClient, save_raw
from .reconcile import ReconCheck, reconcile
from .transform import transform_generation, transform_intensity
from .validate import validate_generation, validate_intensity

log = logging.getLogger("gridcarbon")


@dataclass
class RunResult:
    run_id: str
    status: str = "running"
    rows_extracted: int = 0
    rows_loaded: int = 0
    rows_rejected: int = 0
    messages: list[str] = field(default_factory=list)


def resolve_window(start: str | None, end: str | None, days: int | None,
                   now: datetime | None = None) -> tuple[datetime, datetime]:
    """Work out the UTC window to load. Defaults to the last whole day."""
    now = now or datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if start:
        win_start = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
        win_end = datetime.fromisoformat(end).replace(tzinfo=timezone.utc) if end else today
    else:
        win_end = today
        win_start = today - timedelta(days=days or 1)
    if win_end <= win_start:
        raise ValueError("window end must be after start")
    return win_start, win_end


def record_failed_run(settings: Settings, result: RunResult,
                      win_start: datetime, win_end: datetime) -> None:
    """Add a failed run to the audit table when it stopped before the load step."""
    try:
        conn = load.connect(settings.database_url)
        try:
            load.ensure_schema(conn)
            load.start_run(conn, result.run_id, win_start, win_end)
            load.finish_run(conn, result.run_id, result.status, result.rows_extracted,
                            result.rows_loaded, result.rows_rejected, " | ".join(result.messages))
        finally:
            conn.close()
    except Exception:
        # The alert must still go out, so a database problem is only logged here.
        log.exception("could not record failed run %s", result.run_id)


def run(settings: Settings, win_start: datetime, win_end: datetime,
        dry_run: bool = False, client: CarbonIntensityClient | None = None) -> RunResult:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = RunResult(run_id=run_id)
    log.info("run %s: window %s -> %s (dry_run=%s)", run_id, win_start, win_end, dry_run)

    client = client or CarbonIntensityClient(
        settings.api_base_url, timeout=settings.http_timeout, retries=settings.http_retries
    )

    # 1. Extract and land raw data
    try:
        raw_intensity = client.fetch_intensity(win_start, win_end)
        raw_generation = client.fetch_generation(win_start, win_end)
        save_raw(raw_intensity, settings.raw_dir, "intensity", run_id, settings.raw_s3_bucket)
        save_raw(raw_generation, settings.raw_dir, "generation", run_id, settings.raw_s3_bucket)
    except Exception as exc:
        log.exception("run %s failed during extract", run_id)
        result.status = "failed"
        result.messages.append(f"extract failed: {exc}")
        if settings.database_url and not dry_run:
            record_failed_run(settings, result, win_start, win_end)
        return result
    result.rows_extracted = len(raw_intensity) + len(raw_generation)

    # 2. Transform and validate
    intensity = validate_intensity(transform_intensity(raw_intensity), win_start, win_end)
    generation = validate_generation(transform_generation(raw_generation), win_start, win_end)
    rejected = intensity.rejected + generation.rejected
    result.rows_rejected = len(rejected)
    result.messages += intensity.warnings + generation.warnings
    for r in rejected:
        log.warning("rejected %s %s: %s", r.dataset, r.key, r.reason)

    has_issues = bool(rejected or intensity.missing_slots or generation.missing_slots)
    too_many_missing = [
        rep.dataset for rep in (intensity, generation)
        if rep.missing_ratio > settings.max_missing_ratio
    ]
    if too_many_missing:
        result.status = "failed"
        result.messages.append(
            f"too many missing half-hours in {too_many_missing} "
            f"(limit {settings.max_missing_ratio:.0%})"
        )

    if dry_run:
        if result.status != "failed":
            result.status = "warning" if has_issues else "success"
        log.info("dry run: %d valid intensity rows, %d valid generation rows, %d rejected",
                 len(intensity.valid_rows), len(generation.valid_rows), len(rejected))
        return result

    if not settings.database_url:
        raise SystemExit("DATABASE_URL is not set (use --dry-run to skip the database)")

    # 3. Load (one transaction for data, so a failure leaves nothing half-written)
    conn = load.connect(settings.database_url)
    try:
        load.ensure_schema(conn)
        load.start_run(conn, run_id, win_start, win_end)
        if result.status != "failed":
            try:
                loaded = load.load_intensity(conn, intensity.valid_rows, run_id)
                loaded += load.load_generation(conn, generation.valid_rows, run_id)
                load.save_rejected(conn, rejected, run_id)
                conn.commit()
                result.rows_loaded = loaded
            except Exception:
                conn.rollback()
                raise

            # 4. Reconcile what is in the database against what we validated
            checks = [
                ReconCheck("intensity rows",
                           len(intensity.valid_rows),
                           load.count_in_window(conn, "grid.carbon_intensity", win_start, win_end)),
                ReconCheck("generation rows",
                           len(generation.valid_rows),
                           load.count_in_window(conn, "grid.generation_mix", win_start, win_end)),
                ReconCheck("sum of forecast",
                           sum(r.forecast for r in intensity.valid_rows),
                           load.sum_forecast_in_window(conn, win_start, win_end)),
            ]
            ok, lines = reconcile(checks)
            for line in lines:
                log.info("reconcile %s", line)
            if not ok:
                result.status = "failed"
                result.messages.append("reconciliation failed: " + "; ".join(lines))
            else:
                result.status = "warning" if has_issues else "success"
    except Exception as exc:
        result.status = "failed"
        result.messages.append(f"{type(exc).__name__}: {exc}")
        log.exception("run %s failed", run_id)
    finally:
        try:
            load.finish_run(conn, run_id, result.status, result.rows_extracted,
                            result.rows_loaded, result.rows_rejected, " | ".join(result.messages))
        finally:
            conn.close()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UK grid carbon intensity pipeline")
    parser.add_argument("--start", help="UTC start date, e.g. 2026-12-01")
    parser.add_argument("--end", help="UTC end date (exclusive), defaults to today")
    parser.add_argument("--days", type=int, help="load the last N whole days (default 1)")
    parser.add_argument("--dry-run", action="store_true", help="extract and validate only")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    win_start, win_end = resolve_window(args.start, args.end, args.days)
    try:
        result = run(settings, win_start, win_end, dry_run=args.dry_run)
    except Exception as exc:  # e.g. the database is down: still alert before exiting
        log.exception("run crashed")
        send_alert(f"run crashed: {type(exc).__name__}: {exc}", settings.alert_webhook_url, "ERROR")
        return 1

    summary = (f"run {result.run_id} {result.status.upper()}: extracted {result.rows_extracted}, "
               f"loaded {result.rows_loaded}, rejected {result.rows_rejected}")
    log.info(summary)
    if result.status in {"failed", "warning"}:
        level = "ERROR" if result.status == "failed" else "WARNING"
        send_alert(summary + ". " + " | ".join(result.messages), settings.alert_webhook_url, level)
    return 1 if result.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
