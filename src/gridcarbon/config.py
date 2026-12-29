"""Settings read from environment variables, with safe defaults for local runs."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    api_base_url: str
    database_url: str | None
    raw_dir: Path
    raw_s3_bucket: str | None
    report_dir: Path
    alert_webhook_url: str | None
    log_level: str
    http_timeout: int
    http_retries: int
    # If more than this share of expected half-hour slots is missing, fail the run.
    max_missing_ratio: float

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            api_base_url=os.getenv("API_BASE_URL", "https://api.carbonintensity.org.uk"),
            database_url=os.getenv("DATABASE_URL"),
            raw_dir=Path(os.getenv("RAW_DIR", "data/raw")),
            raw_s3_bucket=os.getenv("RAW_S3_BUCKET") or None,
            report_dir=Path(os.getenv("REPORT_DIR", "reports")),
            alert_webhook_url=os.getenv("ALERT_WEBHOOK_URL") or None,
            log_level=os.getenv("LOG_LEVEL", "INFO"),
            http_timeout=int(os.getenv("HTTP_TIMEOUT", "30")),
            http_retries=int(os.getenv("HTTP_RETRIES", "3")),
            max_missing_ratio=float(os.getenv("MAX_MISSING_RATIO", "0.05")),
        )
