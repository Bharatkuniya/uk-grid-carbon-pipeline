from dataclasses import replace
from datetime import datetime, timedelta, timezone

from conftest import make_generation, make_intensity
from gridcarbon.transform import parse_ts, transform_generation, transform_intensity
from gridcarbon.validate import validate_generation, validate_intensity

UTC = timezone.utc


def test_parse_ts_handles_z_suffix():
    assert parse_ts("2026-12-01T00:30Z") == datetime(2026, 12, 1, 0, 30, tzinfo=UTC)


def test_transform_intensity_dedupes_and_sorts(day):
    start, end = day
    raw = make_intensity(start, end)
    rows = transform_intensity(raw + raw[:5])  # duplicated chunk boundary
    assert len(rows) == 48
    assert rows == sorted(rows, key=lambda r: r.period_start)


def test_transform_keeps_null_actual(day):
    start, end = day
    rows = transform_intensity(make_intensity(start, end, actual=False))
    assert all(r.actual is None for r in rows)


def test_transform_generation_normalises_fuel_names(day):
    start, end = day
    raw = make_generation(start, start + timedelta(minutes=30))
    raw[0]["generationmix"][0]["fuel"] = " Biomass "
    rows = transform_generation(raw)
    assert {r.fuel for r in rows} >= {"biomass", "wind"}


def test_clean_day_passes_validation(day):
    start, end = day
    report = validate_intensity(transform_intensity(make_intensity(start, end)), start, end)
    assert len(report.valid_rows) == 48
    assert report.rejected == [] and report.missing_slots == []


def test_bad_rows_are_quarantined_not_dropped(day):
    start, end = day
    rows = transform_intensity(make_intensity(start, end))
    rows[3] = replace(rows[3], forecast=5000)
    rows[7] = replace(rows[7], intensity_index="sky high")
    report = validate_intensity(rows, start, end)
    reasons = {r.reason for r in report.rejected}
    assert len(report.valid_rows) == 46
    assert any("out of range" in r for r in reasons)
    assert any("unknown index" in r for r in reasons)
    assert len(report.missing_slots) == 2  # rejected slots now count as missing


def test_missing_slots_are_detected(day):
    start, end = day
    rows = transform_intensity(make_intensity(start, end))[:40]
    report = validate_intensity(rows, start, end)
    assert len(report.missing_slots) == 8
    assert round(report.missing_ratio, 3) == round(8 / 48, 3)


def test_boundary_rows_outside_window_are_trimmed_not_rejected(day):
    start, end = day
    rows = transform_intensity(make_intensity(start - timedelta(minutes=30), end + timedelta(hours=1)))
    report = validate_intensity(rows, start, end)
    assert report.trimmed == 3 and report.rejected == []
    assert len(report.valid_rows) == 48


def test_generation_mix_must_total_about_100(day):
    start, end = day
    raw = make_generation(start, end)
    raw[0]["generationmix"][0]["perc"] = 60.0  # pushes the total well over 100
    report = validate_generation(transform_generation(raw), start, end)
    assert len(report.rejected) == 1 and "totals" in report.rejected[0].reason
    assert len({r.period_start for r in report.valid_rows}) == 47


def test_generation_unknown_fuel_rejected(day):
    start, end = day
    raw = make_generation(start, start + timedelta(minutes=30))
    raw[0]["generationmix"].append({"fuel": "fusion", "perc": 0.0})
    report = validate_generation(transform_generation(raw), start, start + timedelta(minutes=30))
    assert "unknown fuel" in report.rejected[0].reason
