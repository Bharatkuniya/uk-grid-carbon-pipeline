from datetime import datetime, timedelta, timezone

import pytest
import requests

from conftest import FakeSession
from gridcarbon.extract import CarbonIntensityClient, date_chunks, save_raw, to_api_ts

UTC = timezone.utc


def test_to_api_ts_formats_utc_minutes():
    assert to_api_ts(datetime(2026, 12, 1, 0, 30, tzinfo=UTC)) == "2026-12-01T00:30Z"


def test_date_chunks_respects_14_day_limit():
    start = datetime(2026, 11, 1, tzinfo=UTC)
    chunks = date_chunks(start, start + timedelta(days=30))
    assert [(b - a).days for a, b in chunks] == [14, 14, 2]
    assert chunks[0][0] == start and chunks[-1][1] == start + timedelta(days=30)
    # Chunks are contiguous with no gaps or overlaps
    assert all(chunks[i][1] == chunks[i + 1][0] for i in range(len(chunks) - 1))


def test_date_chunks_rejects_bad_window():
    t = datetime(2026, 12, 1, tzinfo=UTC)
    with pytest.raises(ValueError):
        date_chunks(t, t)


def test_client_joins_chunks_and_builds_urls():
    session = FakeSession()
    client = CarbonIntensityClient(session=session, backoff_seconds=0)
    start = datetime(2026, 11, 1, tzinfo=UTC)
    records = client.fetch_intensity(start, start + timedelta(days=20))
    assert len(records) == 20 * 48
    assert session.calls[0].endswith("/intensity/2026-11-01T00:00Z/2026-11-15T00:00Z")
    assert len(session.calls) == 2


def test_client_retries_transient_errors():
    session = FakeSession(fail_first=2, status=503)
    client = CarbonIntensityClient(session=session, retries=3, backoff_seconds=0)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    assert len(client.fetch_generation(start, start + timedelta(hours=1))) == 2
    assert len(session.calls) == 3


def test_client_gives_up_after_retries():
    session = FakeSession(fail_first=5, status=500)
    client = CarbonIntensityClient(session=session, retries=3, backoff_seconds=0)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    with pytest.raises(RuntimeError):
        client.fetch_intensity(start, start + timedelta(hours=1))


def test_client_does_not_retry_bad_requests():
    session = FakeSession(fail_first=5, status=400)
    client = CarbonIntensityClient(session=session, retries=3, backoff_seconds=0)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    with pytest.raises(requests.HTTPError):
        client.fetch_intensity(start, start + timedelta(hours=1))
    assert len(session.calls) == 1


def test_save_raw_writes_json(tmp_path):
    path = save_raw([{"a": 1}], tmp_path, "intensity", "run1")
    assert path.exists() and '"run_id": "run1"' in path.read_text()
