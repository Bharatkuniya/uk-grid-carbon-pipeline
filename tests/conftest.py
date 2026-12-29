"""Shared test helpers: API-shaped fake data and a fake HTTP session."""

from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gridcarbon.extract import CarbonIntensityClient  # noqa: E402

FUELS = {"biomass": 6.0, "coal": 0.0, "imports": 12.0, "gas": 28.0, "nuclear": 14.0,
         "other": 0.0, "hydro": 2.0, "solar": 3.0, "wind": 35.0}
TS = "%Y-%m-%dT%H:%MZ"


def half_hours(start: datetime, end: datetime):
    cursor = start
    while cursor < end:
        yield cursor, cursor + timedelta(minutes=30)
        cursor += timedelta(minutes=30)


def make_intensity(start: datetime, end: datetime, actual: bool = True) -> list[dict]:
    out = []
    for i, (a, b) in enumerate(half_hours(start, end)):
        forecast = 120 + (i % 48) * 2
        out.append({
            "from": a.strftime(TS), "to": b.strftime(TS),
            "intensity": {"forecast": forecast, "actual": forecast - 3 if actual else None,
                          "index": "low" if forecast < 160 else "moderate"},
        })
    return out


def make_generation(start: datetime, end: datetime) -> list[dict]:
    return [{"from": a.strftime(TS), "to": b.strftime(TS),
             "generationmix": [{"fuel": f, "perc": p} for f, p in FUELS.items()]}
            for a, b in half_hours(start, end)]


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"status {self.status_code}")


class FakeSession:
    """Answers /intensity/{from}/{to} and /generation/{from}/{to} like the real API."""

    pattern = re.compile(r"/(intensity|generation)/([^/]+)/([^/]+)$")

    def __init__(self, fail_first: int = 0, status: int = 503):
        self.calls: list[str] = []
        self.fail_first = fail_first
        self.status = status

    def get(self, url, timeout=None, headers=None):
        self.calls.append(url)
        if self.fail_first > 0:
            self.fail_first -= 1
            return FakeResponse(self.status)
        m = self.pattern.search(url)
        endpoint = m.group(1)
        start = datetime.strptime(m.group(2), TS).replace(tzinfo=timezone.utc)
        end = datetime.strptime(m.group(3), TS).replace(tzinfo=timezone.utc)
        data = make_intensity(start, end) if endpoint == "intensity" else make_generation(start, end)
        return FakeResponse(200, {"data": data})


@pytest.fixture
def day():
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


@pytest.fixture
def fake_client():
    return CarbonIntensityClient(session=FakeSession(), backoff_seconds=0)
