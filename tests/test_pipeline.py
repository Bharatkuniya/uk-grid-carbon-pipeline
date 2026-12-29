from datetime import datetime, timezone
from pathlib import Path

from conftest import FakeSession
from gridcarbon import pipeline
from gridcarbon.config import Settings
from gridcarbon.extract import CarbonIntensityClient
from gridcarbon.pipeline import resolve_window, run
from gridcarbon.reconcile import ReconCheck, reconcile
from gridcarbon.report import render, summarise

UTC = timezone.utc


def settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(api_base_url="https://example.test", database_url=None,
                raw_dir=tmp_path / "raw", raw_s3_bucket=None, report_dir=tmp_path / "reports",
                alert_webhook_url=None, log_level="INFO", http_timeout=5,
                http_retries=1, max_missing_ratio=0.05)
    base.update(overrides)
    return Settings(**base)


def test_default_window_is_yesterday():
    now = datetime(2026, 12, 13, 9, 15, tzinfo=UTC)
    start, end = resolve_window(None, None, None, now=now)
    assert start == datetime(2026, 12, 12, tzinfo=UTC)
    assert end == datetime(2026, 12, 13, tzinfo=UTC)


def test_explicit_window():
    start, end = resolve_window("2026-12-01", "2026-12-08", None)
    assert (end - start).days == 7


def test_dry_run_succeeds_and_lands_raw_files(tmp_path, day):
    start, end = day
    client = CarbonIntensityClient(session=FakeSession(), backoff_seconds=0)
    result = run(settings(tmp_path), start, end, dry_run=True, client=client)
    assert result.status == "success"
    assert result.rows_extracted == 96
    assert len(list((tmp_path / "raw").rglob("*.json"))) == 2


class GappySession(FakeSession):
    """Drops a third of the intensity records to simulate an incomplete feed."""

    def get(self, url, timeout=None, headers=None):
        resp = super().get(url, timeout, headers)
        if "/intensity/" in url:
            resp._payload["data"] = resp._payload["data"][::3]
        return resp


def test_run_fails_when_too_much_data_missing(tmp_path, day):
    start, end = day
    client = CarbonIntensityClient(session=GappySession(), backoff_seconds=0)
    result = run(settings(tmp_path), start, end, dry_run=True, client=client)
    assert result.status == "failed"
    assert any("missing" in m for m in result.messages)


def test_run_reports_failure_when_api_is_down(tmp_path, day):
    start, end = day
    client = CarbonIntensityClient(session=FakeSession(fail_first=99), retries=2, backoff_seconds=0)
    result = run(settings(tmp_path), start, end, client=client)
    assert result.status == "failed"
    assert "extract failed" in result.messages[0]


def test_main_alerts_and_exits_1_when_run_fails_or_crashes(monkeypatch):
    alerts = []
    monkeypatch.setattr(pipeline, "send_alert", lambda msg, url, level: alerts.append((level, msg)))

    failed = pipeline.RunResult(run_id="r1", status="failed", messages=["extract failed: API down"])
    monkeypatch.setattr(pipeline, "run", lambda *a, **k: failed)
    assert pipeline.main(["--days", "1"]) == 1

    def crash(*a, **k):
        raise ConnectionError("database down")

    monkeypatch.setattr(pipeline, "run", crash)
    assert pipeline.main(["--days", "1"]) == 1
    assert [level for level, _ in alerts] == ["ERROR", "ERROR"]
    assert "API down" in alerts[0][1] and "database down" in alerts[1][1]


def test_reconcile_flags_mismatch():
    ok, lines = reconcile([ReconCheck("rows", 48, 48), ReconCheck("sum", 100, 99)])
    assert not ok and "MISMATCH" in lines[1]


def test_report_renders(tmp_path):
    data = {
        "daily": [{"day": "2026-12-01", "avg_forecast": 150.0, "avg_actual": 140.0,
                   "min_intensity": 90, "max_intensity": 210, "forecast_mae": 8.5, "periods": 48}],
        "low_carbon": [{"day": "2026-12-01", "renewable_perc": 40.0,
                        "low_carbon_perc": 60.0, "fossil_perc": 28.0}],
        "hourly": [{"hour_of_day": h, "avg_intensity": 100 + h} for h in range(24)],
        "fuel_mix": [{"fuel": "wind", "avg_perc": 35.0}],
        "runs": [{"run_id": "r1", "started_at": "2026-12-02T06:00:00+00:00", "status": "success",
                  "rows_extracted": 96, "rows_loaded": 480, "rows_rejected": 0,
                  "duration_seconds": 3.2}],
    }
    s = summarise(data)
    assert s["cleanest_hour"] == 0 and s["dirtiest_hour"] == 23
    html = render(data, tmp_path / "index.html").read_text()
    assert 'id="daily"' in html and "Recent pipeline runs" in html
