-- Reporting views used by the dashboard. Safe to run repeatedly.

-- Daily carbon intensity, plus how accurate the forecast was once actuals arrived.
CREATE OR REPLACE VIEW grid.v_daily_intensity AS
SELECT
    (period_start AT TIME ZONE 'Europe/London')::date              AS day,
    ROUND(AVG(forecast), 1)                                        AS avg_forecast,
    ROUND(AVG(actual), 1)                                          AS avg_actual,
    MIN(COALESCE(actual, forecast))                                AS min_intensity,
    MAX(COALESCE(actual, forecast))                                AS max_intensity,
    ROUND(AVG(ABS(forecast - actual)) FILTER (WHERE actual IS NOT NULL), 1)
                                                                   AS forecast_mae,
    COUNT(*)                                                       AS periods
FROM grid.carbon_intensity
GROUP BY 1;

-- Daily share of generation by fuel (average of half-hourly percentages).
CREATE OR REPLACE VIEW grid.v_daily_fuel_mix AS
SELECT
    (period_start AT TIME ZONE 'Europe/London')::date AS day,
    fuel,
    ROUND(AVG(perc), 2)                               AS avg_perc
FROM grid.generation_mix
GROUP BY 1, 2;

-- Daily low-carbon share. Wind, solar and hydro are renewable; nuclear and
-- biomass are counted as low-carbon in line with how NESO reports them.
CREATE OR REPLACE VIEW grid.v_daily_low_carbon AS
SELECT
    day,
    ROUND(SUM(avg_perc) FILTER (WHERE fuel IN ('wind', 'solar', 'hydro')), 2)                       AS renewable_perc,
    ROUND(SUM(avg_perc) FILTER (WHERE fuel IN ('wind', 'solar', 'hydro', 'nuclear', 'biomass')), 2) AS low_carbon_perc,
    ROUND(SUM(avg_perc) FILTER (WHERE fuel IN ('gas', 'coal')), 2)                                   AS fossil_perc
FROM grid.v_daily_fuel_mix
GROUP BY day;

-- Average intensity by local hour of day: when is the cleanest time to use power?
CREATE OR REPLACE VIEW grid.v_hourly_profile AS
SELECT
    EXTRACT(HOUR FROM period_start AT TIME ZONE 'Europe/London')::int AS hour_of_day,
    ROUND(AVG(COALESCE(actual, forecast)), 1)                          AS avg_intensity,
    COUNT(*)                                                           AS periods
FROM grid.carbon_intensity
GROUP BY 1;

-- Pipeline health: last 30 runs.
CREATE OR REPLACE VIEW grid.v_recent_runs AS
SELECT run_id, started_at, finished_at, status, rows_extracted, rows_loaded,
       rows_rejected, message,
       ROUND(EXTRACT(EPOCH FROM (finished_at - started_at))::numeric, 1) AS duration_seconds
FROM grid.etl_runs
ORDER BY started_at DESC
LIMIT 30;
