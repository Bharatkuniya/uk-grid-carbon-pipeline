"""Build a static HTML dashboard from the reporting views.

    python -m gridcarbon.report            # writes reports/index.html

The page is a single self-contained file (Chart.js from a CDN), so it can
be opened locally, attached to a CI run or published to GitHub Pages.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import load
from .config import Settings

log = logging.getLogger(__name__)
TEMPLATE_DIR = Path(__file__).parent / "templates"

QUERIES = {
    "daily": "SELECT day, avg_forecast, avg_actual, min_intensity, max_intensity, forecast_mae, periods "
             "FROM grid.v_daily_intensity ORDER BY day DESC LIMIT 60",
    "low_carbon": "SELECT day, renewable_perc, low_carbon_perc, fossil_perc "
                  "FROM grid.v_daily_low_carbon ORDER BY day DESC LIMIT 60",
    "hourly": "SELECT hour_of_day, avg_intensity FROM grid.v_hourly_profile ORDER BY hour_of_day",
    "fuel_mix": "SELECT fuel, ROUND(AVG(avg_perc), 2) AS avg_perc FROM grid.v_daily_fuel_mix "
                "WHERE day >= (SELECT MAX(day) FROM grid.v_daily_fuel_mix) - 29 "
                "GROUP BY fuel ORDER BY avg_perc DESC",
    "runs": "SELECT run_id, started_at, status, rows_extracted, rows_loaded, rows_rejected, "
            "duration_seconds FROM grid.v_recent_runs LIMIT 10",
}


def _plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def fetch_report_data(conn) -> dict[str, list[dict]]:
    data = {}
    with conn.cursor() as cur:
        for name, sql in QUERIES.items():
            cur.execute(sql)
            cols = [c.name for c in cur.description]
            data[name] = [{k: _plain(v) for k, v in zip(cols, row, strict=True)} for row in cur.fetchall()]
    # Charts read left to right in time order.
    data["daily"].reverse()
    data["low_carbon"].reverse()
    return data


def summarise(data: dict[str, list[dict]]) -> dict:
    daily = data.get("daily", [])
    hourly = data.get("hourly", [])
    low = data.get("low_carbon", [])
    if not daily:
        return {}
    latest = daily[-1]
    cleanest = min(hourly, key=lambda r: r["avg_intensity"]) if hourly else None
    dirtiest = max(hourly, key=lambda r: r["avg_intensity"]) if hourly else None
    maes = [r["forecast_mae"] for r in daily if r.get("forecast_mae") is not None]
    return {
        "latest_day": latest["day"],
        "latest_avg": latest["avg_actual"] or latest["avg_forecast"],
        "days_loaded": len(daily),
        "cleanest_hour": cleanest["hour_of_day"] if cleanest else None,
        "dirtiest_hour": dirtiest["hour_of_day"] if dirtiest else None,
        "avg_low_carbon": round(sum(r["low_carbon_perc"] or 0 for r in low) / len(low), 1) if low else None,
        "avg_forecast_mae": round(sum(maes) / len(maes), 1) if maes else None,
    }


def render(data: dict[str, list[dict]], out_path: Path) -> Path:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html"]))
    html = env.get_template("report.html.j2").render(
        generated_at=datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC"),
        summary=summarise(data),
        data=data,
        data_json=json.dumps(data),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)
    log.info("report written to %s", out_path)
    return out_path


def main() -> int:
    settings = Settings.from_env()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
    if not settings.database_url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 1
    conn = load.connect(settings.database_url)
    try:
        data = fetch_report_data(conn)
    finally:
        conn.close()
    render(data, settings.report_dir / "index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
