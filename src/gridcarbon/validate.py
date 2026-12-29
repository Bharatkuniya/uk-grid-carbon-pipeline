"""Validation step: data-quality rules applied before anything is loaded.

Rows that break a rule are quarantined (kept with the reason) rather than
silently dropped, so they can be inspected later.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .transform import GenerationRow, IntensityRow

HALF_HOUR = timedelta(minutes=30)
VALID_INDEX = {"very low", "low", "moderate", "high", "very high"}
KNOWN_FUELS = {"biomass", "coal", "imports", "gas", "nuclear", "other", "hydro", "solar", "wind"}
# gCO2/kWh. GB has never come close to 1000; anything outside this is bad data.
INTENSITY_MIN, INTENSITY_MAX = 0, 1000
# Generation mix percentages are rounded by the API, so allow a little slack.
MIX_TOTAL_TOLERANCE = 1.5


@dataclass
class Rejected:
    dataset: str
    key: str
    reason: str


@dataclass
class ValidationReport:
    dataset: str
    valid_rows: list = field(default_factory=list)
    rejected: list[Rejected] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_slots: list[datetime] = field(default_factory=list)
    expected_slots: int = 0
    # Boundary periods the API returns just outside the requested window.
    # They are expected, so they are skipped rather than treated as bad data.
    trimmed: int = 0

    @property
    def missing_ratio(self) -> float:
        if self.expected_slots == 0:
            return 0.0
        return len(self.missing_slots) / self.expected_slots


def expected_slots(start: datetime, end: datetime) -> list[datetime]:
    """Every half-hour period start between start (inclusive) and end (exclusive)."""
    slots, cursor = [], start
    while cursor < end:
        slots.append(cursor)
        cursor += HALF_HOUR
    return slots


def _check_completeness(report: ValidationReport, present: set[datetime],
                        start: datetime, end: datetime) -> None:
    slots = expected_slots(start, end)
    report.expected_slots = len(slots)
    report.missing_slots = [s for s in slots if s not in present]
    if report.missing_slots:
        report.warnings.append(
            f"{report.dataset}: {len(report.missing_slots)} of {len(slots)} half-hour slots missing"
        )


def validate_intensity(rows: list[IntensityRow], start: datetime, end: datetime) -> ValidationReport:
    report = ValidationReport(dataset="intensity")
    seen: set[datetime] = set()
    for row in rows:
        if not (start <= row.period_start < end):
            report.trimmed += 1
            continue
        key = row.period_start.isoformat()
        reason = None
        if row.period_end - row.period_start != HALF_HOUR:
            reason = "period is not 30 minutes"
        elif row.forecast is None:
            reason = "forecast is null"
        elif not INTENSITY_MIN <= row.forecast <= INTENSITY_MAX:
            reason = f"forecast {row.forecast} out of range"
        elif row.actual is not None and not INTENSITY_MIN <= row.actual <= INTENSITY_MAX:
            reason = f"actual {row.actual} out of range"
        elif row.intensity_index not in VALID_INDEX:
            reason = f"unknown index '{row.intensity_index}'"
        elif row.period_start in seen:
            reason = "duplicate period"

        if reason:
            report.rejected.append(Rejected("intensity", key, reason))
        else:
            seen.add(row.period_start)
            report.valid_rows.append(row)

    # 'actual' is published after the fact, so nulls for recent periods are normal.
    nulls = sum(1 for r in report.valid_rows if r.actual is None)
    if nulls:
        report.warnings.append(f"intensity: {nulls} periods have no actual value yet")

    _check_completeness(report, seen, start, end)
    return report


def validate_generation(rows: list[GenerationRow], start: datetime, end: datetime) -> ValidationReport:
    report = ValidationReport(dataset="generation")
    by_period: dict[datetime, list[GenerationRow]] = {}
    for row in rows:
        by_period.setdefault(row.period_start, []).append(row)

    for period_start, period_rows in by_period.items():
        if not (start <= period_start < end):
            report.trimmed += 1
            continue
        key = period_start.isoformat()
        reason = None
        if any(r.period_end - r.period_start != HALF_HOUR for r in period_rows):
            reason = "period is not 30 minutes"
        elif any(r.fuel not in KNOWN_FUELS for r in period_rows):
            unknown = sorted({r.fuel for r in period_rows} - KNOWN_FUELS)
            reason = f"unknown fuel(s) {unknown}"
        elif any(r.perc is None or not 0 <= r.perc <= 100 for r in period_rows):
            reason = "percentage missing or outside 0-100"
        else:
            total = sum(r.perc for r in period_rows)
            if abs(total - 100) > MIX_TOTAL_TOLERANCE:
                reason = f"mix totals {total:.1f}%, expected about 100%"

        if reason:
            report.rejected.append(Rejected("generation", key, reason))
        else:
            report.valid_rows.extend(period_rows)

    present = {r.period_start for r in report.valid_rows}
    _check_completeness(report, present, start, end)
    return report
