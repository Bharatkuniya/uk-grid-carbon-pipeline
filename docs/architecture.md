# Architecture and design decisions

## Data model

```
grid.etl_runs          one row per run: window, status, counts, messages (audit trail)
grid.carbon_intensity  PK period_start          forecast, actual, index
grid.generation_mix    PK (period_start, fuel)  perc
grid.rejected_records  rows that failed validation, with the reason and run_id
```

Views: `v_daily_intensity`, `v_daily_fuel_mix`, `v_daily_low_carbon`, `v_hourly_profile`, `v_recent_runs`.

All timestamps are stored as `TIMESTAMPTZ` in UTC. Views convert to `Europe/London` for reporting, so "day" and "hour" match what a UK reader expects, including across clock changes.

## Design decisions

**Idempotent loads.** Each table has a natural primary key and loads use `INSERT ... ON CONFLICT DO UPDATE`. The pipeline can be re-run for any window (after a failure, or to backfill) without creating duplicates. The integration test runs the same day twice and checks the row count doesn't change.

**Late-arriving data.** The API publishes a forecast first and the actual later. The upsert uses `COALESCE(EXCLUDED.actual, existing.actual)`, so a feed that doesn't yet have an actual never overwrites one already stored.

**Quarantine, don't drop.** Rows that fail validation go to `grid.rejected_records` with a reason. Silently dropping bad rows hides upstream problems. Quarantining keeps the main tables clean and the problem visible.

**Completeness check.** Every window should have 48 half-hours per day. Missing slots are counted. Above 5% missing (`MAX_MISSING_RATIO`), the run fails and alerts, rather than loading a partial day that would skew averages.

**Reconciliation after load.** After committing, the pipeline re-reads the window from the database and compares row counts and a checksum (sum of forecast values) with the validated source. This catches loader bugs, constraint conflicts or a partial commit.

**Raw landing.** The untouched API response is saved before any transformation, locally or in S3. If a bug is found in the transform, the raw files can be reprocessed without calling the API again.

**Retries with backoff.** Timeouts, HTTP 429 and 5xx responses are retried three times with exponential backoff. Anything else (such as a 400 from a bad date) fails at once, because retrying won't help.

**One transaction per load.** Both tables and the rejected rows are written in one transaction. If anything fails, nothing from that run is half-written.

**Configuration through environment variables.** No secrets in code. Locally they come from `.env`. In GitHub Actions they come from repository secrets, and in AWS from Secrets Manager.

## Running environments

| Environment | Database | Scheduler | Raw data |
|---|---|---|---|
| Local | Postgres in Docker Compose | manual / `make run` | `data/raw/` |
| GitHub Actions | Postgres service container (rebuilt each run from 30 days of history) | cron in `daily-pipeline.yml` | workflow artifact |
| AWS | RDS PostgreSQL | EventBridge Scheduler → ECS Fargate | S3 |
