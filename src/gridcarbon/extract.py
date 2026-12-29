"""Extract step: call the Carbon Intensity REST API and land the raw JSON.

The API limits date-range queries to 14 days, so longer ranges are split
into chunks. Transient failures (timeouts, 429s, 5xx) are retried with
exponential backoff.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

log = logging.getLogger(__name__)

MAX_RANGE_DAYS = 14
RETRY_STATUS = {429, 500, 502, 503, 504}


class RetryableStatus(Exception):
    """The API answered with a status that is worth trying again."""


def to_api_ts(dt: datetime) -> str:
    """Format a UTC datetime the way the API expects: 2026-12-01T00:00Z."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def date_chunks(
    start: datetime, end: datetime, max_days: int = MAX_RANGE_DAYS
) -> list[tuple[datetime, datetime]]:
    """Split [start, end) into consecutive windows no longer than max_days."""
    if end <= start:
        raise ValueError(f"end ({end}) must be after start ({start})")
    chunks = []
    cursor = start
    step = timedelta(days=max_days)
    while cursor < end:
        chunk_end = min(cursor + step, end)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end
    return chunks


class CarbonIntensityClient:
    def __init__(
        self,
        base_url: str = "https://api.carbonintensity.org.uk",
        session: requests.Session | None = None,
        timeout: int = 30,
        retries: int = 3,
        backoff_seconds: float = 2.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout = timeout
        self.retries = retries
        self.backoff_seconds = backoff_seconds

    def _get_json(self, path: str) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.session.get(
                    url, timeout=self.timeout, headers={"Accept": "application/json"}
                )
                if resp.status_code in RETRY_STATUS:
                    raise RetryableStatus(f"status {resp.status_code}")
                resp.raise_for_status()  # any other error, such as a 400, fails at once
                return resp.json()
            except (requests.ConnectionError, requests.Timeout, RetryableStatus) as exc:
                last_error = exc
                if attempt == self.retries:
                    break
                wait = self.backoff_seconds * 2 ** (attempt - 1)
                log.warning("GET %s failed (%s), retry %d/%d in %.1fs",
                            url, exc, attempt, self.retries, wait)
                time.sleep(wait)
        raise RuntimeError(f"GET {url} failed after {self.retries} attempts") from last_error

    def _fetch_range(self, endpoint: str, start: datetime, end: datetime) -> list[dict]:
        records: list[dict] = []
        for chunk_start, chunk_end in date_chunks(start, end):
            path = f"/{endpoint}/{to_api_ts(chunk_start)}/{to_api_ts(chunk_end)}"
            payload = self._get_json(path)
            data = payload.get("data", [])
            if not isinstance(data, list):
                raise ValueError(f"unexpected payload shape from {path}: 'data' is not a list")
            log.info("fetched %d records from %s", len(data), path)
            records.extend(data)
        return records

    def fetch_intensity(self, start: datetime, end: datetime) -> list[dict]:
        """National half-hourly carbon intensity (forecast, actual, index)."""
        return self._fetch_range("intensity", start, end)

    def fetch_generation(self, start: datetime, end: datetime) -> list[dict]:
        """National half-hourly generation mix (% by fuel)."""
        return self._fetch_range("generation", start, end)


def save_raw(records: list[dict], raw_dir: Path, dataset: str, run_id: str,
             s3_bucket: str | None = None) -> Path:
    """Write the untouched API records to disk (and S3 if configured) so a run
    can be replayed or audited."""
    out_dir = raw_dir / dataset
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{run_id}.json"
    path.write_text(json.dumps({"dataset": dataset, "run_id": run_id, "data": records}, indent=1))
    log.info("landed %d raw %s records at %s", len(records), dataset, path)
    if s3_bucket:
        import boto3  # only needed when running in AWS

        key = f"raw/{dataset}/{run_id}.json"
        boto3.client("s3").upload_file(str(path), s3_bucket, key)
        log.info("uploaded raw %s to s3://%s/%s", dataset, s3_bucket, key)
    return path
