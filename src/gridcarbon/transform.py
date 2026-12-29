"""Transform step: flatten API records into typed rows ready for loading."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class IntensityRow:
    period_start: datetime
    period_end: datetime
    forecast: int | None
    actual: int | None
    intensity_index: str | None


@dataclass(frozen=True)
class GenerationRow:
    period_start: datetime
    period_end: datetime
    fuel: str
    perc: float | None


def parse_ts(value: str) -> datetime:
    """Parse API timestamps such as '2026-12-01T00:30Z' into aware UTC datetimes."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _to_int(value) -> int | None:
    return None if value is None else int(value)


def _to_float(value) -> float | None:
    return None if value is None else float(value)


def transform_intensity(records: list[dict]) -> list[IntensityRow]:
    rows: dict[datetime, IntensityRow] = {}
    for rec in records:
        intensity = rec.get("intensity") or {}
        row = IntensityRow(
            period_start=parse_ts(rec["from"]),
            period_end=parse_ts(rec["to"]),
            forecast=_to_int(intensity.get("forecast")),
            actual=_to_int(intensity.get("actual")),
            intensity_index=intensity.get("index"),
        )
        # Chunk boundaries can repeat a period; keep the last one seen.
        rows[row.period_start] = row
    return sorted(rows.values(), key=lambda r: r.period_start)


def transform_generation(records: list[dict]) -> list[GenerationRow]:
    rows: dict[tuple[datetime, str], GenerationRow] = {}
    for rec in records:
        start = parse_ts(rec["from"])
        end = parse_ts(rec["to"])
        for item in rec.get("generationmix") or []:
            row = GenerationRow(
                period_start=start,
                period_end=end,
                fuel=str(item.get("fuel", "")).strip().lower(),
                perc=_to_float(item.get("perc")),
            )
            rows[(row.period_start, row.fuel)] = row
    return sorted(rows.values(), key=lambda r: (r.period_start, r.fuel))
