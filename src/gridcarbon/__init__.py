"""UK grid carbon intensity pipeline.

Pulls half-hourly carbon intensity and generation mix data from the
National Grid ESO Carbon Intensity API, validates it, loads it into
PostgreSQL and produces a small HTML report.
"""

__version__ = "1.0.0"
