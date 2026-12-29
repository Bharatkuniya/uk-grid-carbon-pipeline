"""Reconciliation: prove that what was loaded matches what was validated.

After loading, the database is queried for the same window and compared
with the source: row counts per table and a checksum (sum of forecast
values). A mismatch fails the run and raises an alert.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReconCheck:
    name: str
    expected: int
    actual: int

    @property
    def passed(self) -> bool:
        return self.expected == self.actual

    def describe(self) -> str:
        status = "OK" if self.passed else "MISMATCH"
        return f"{self.name}: expected {self.expected}, found {self.actual} [{status}]"


def reconcile(checks: list[ReconCheck]) -> tuple[bool, list[str]]:
    lines = [c.describe() for c in checks]
    return all(c.passed for c in checks), lines
