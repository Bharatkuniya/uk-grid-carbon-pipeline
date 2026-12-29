-- Schema for the UK grid carbon pipeline. Safe to run repeatedly.

CREATE SCHEMA IF NOT EXISTS grid;

-- One row per pipeline run: the audit trail.
CREATE TABLE IF NOT EXISTS grid.etl_runs (
    run_id            TEXT PRIMARY KEY,
    started_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at       TIMESTAMPTZ,
    window_start      TIMESTAMPTZ NOT NULL,
    window_end        TIMESTAMPTZ NOT NULL,
    status            TEXT NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'success', 'warning', 'failed')),
    rows_extracted    INTEGER,
    rows_loaded       INTEGER,
    rows_rejected     INTEGER,
    message           TEXT
);

-- Half-hourly national carbon intensity (gCO2/kWh).
CREATE TABLE IF NOT EXISTS grid.carbon_intensity (
    period_start      TIMESTAMPTZ PRIMARY KEY,
    period_end        TIMESTAMPTZ NOT NULL,
    forecast          INTEGER NOT NULL CHECK (forecast BETWEEN 0 AND 1000),
    actual            INTEGER CHECK (actual BETWEEN 0 AND 1000),
    intensity_index   TEXT NOT NULL,
    loaded_run_id     TEXT REFERENCES grid.etl_runs (run_id),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (period_end = period_start + INTERVAL '30 minutes')
);

-- Half-hourly generation mix, one row per fuel per period.
CREATE TABLE IF NOT EXISTS grid.generation_mix (
    period_start      TIMESTAMPTZ NOT NULL,
    period_end        TIMESTAMPTZ NOT NULL,
    fuel              TEXT NOT NULL,
    perc              NUMERIC(5, 2) NOT NULL CHECK (perc BETWEEN 0 AND 100),
    loaded_run_id     TEXT REFERENCES grid.etl_runs (run_id),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (period_start, fuel)
);

-- Rows that failed validation, kept for investigation rather than dropped.
CREATE TABLE IF NOT EXISTS grid.rejected_records (
    id                BIGSERIAL PRIMARY KEY,
    run_id            TEXT REFERENCES grid.etl_runs (run_id),
    dataset           TEXT NOT NULL,
    record_key        TEXT NOT NULL,
    reason            TEXT NOT NULL,
    rejected_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_generation_mix_fuel ON grid.generation_mix (fuel, period_start);
CREATE INDEX IF NOT EXISTS ix_rejected_run ON grid.rejected_records (run_id);
