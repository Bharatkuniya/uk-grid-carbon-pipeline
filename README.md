# UK Grid Carbon Pipeline

An end-to-end data pipeline that tracks how clean Great Britain's electricity is, every half hour.

It pulls carbon intensity and generation-mix data from the [NESO Carbon Intensity API](https://carbonintensity.org.uk), checks it against data-quality rules, loads it into PostgreSQL with idempotent upserts, reconciles what was loaded against the source, and publishes a dashboard. It runs daily in GitHub Actions and can also be deployed to AWS (ECS Fargate + RDS) with Terraform.

**Live dashboard:** `https://bharatkuniya.github.io/uk-grid-carbon-pipeline/` (published by the daily workflow)

![CI](https://github.com/Bharatkuniya/uk-grid-carbon-pipeline/actions/workflows/ci.yml/badge.svg)

---

## What it answers

- How carbon-intensive was the grid each day, and how accurate was the forecast once actuals came in?
- What share of generation came from low-carbon sources (wind, solar, hydro, nuclear, biomass) versus gas and coal?
- What time of day is cleanest to use electricity?

## Architecture

```mermaid
flowchart LR
    API[NESO Carbon Intensity API<br/>REST, half-hourly] -->|extract<br/>14-day chunks, retries| RAW[(Raw JSON<br/>local disk / S3)]
    RAW --> T[Transform<br/>typed rows]
    T --> V{Validate<br/>quality rules}
    V -->|bad rows| Q[(rejected_records)]
    V -->|good rows| L[Load<br/>upsert to PostgreSQL]
    L --> R{Reconcile<br/>counts + checksum}
    R -->|mismatch / gaps| A[Alert<br/>Slack/Teams webhook]
    L --> DB[(PostgreSQL<br/>grid schema)]
    DB --> VW[SQL views]
    VW --> D[HTML dashboard<br/>GitHub Pages]
    L --> RUNS[(etl_runs<br/>audit trail)]
```

More detail in [docs/architecture.md](docs/architecture.md).

## Pipeline steps

| Step | What happens | Code |
|---|---|---|
| Extract | Calls `/intensity` and `/generation` for the window. Splits ranges into 14-day chunks (the API limit). Retries timeouts, 429s and 5xx responses with exponential backoff. | `extract.py` |
| Land | Saves the untouched API response as JSON (and to S3 in AWS) so any run can be replayed or audited. | `extract.py` |
| Transform | Flattens nested JSON into typed rows, parses timestamps to UTC and removes duplicate periods at chunk boundaries. | `transform.py` |
| Validate | Checks for 30-minute periods, values in range, known index labels and fuels, a generation mix that totals about 100%, duplicates, and missing half-hours. Bad rows are quarantined with a reason instead of being dropped. | `validate.py` |
| Load | Upserts into PostgreSQL (`ON CONFLICT DO UPDATE`), so re-running a day never creates duplicates. A late-arriving `actual` value is kept even if a later feed omits it. | `load.py` |
| Reconcile | Re-reads the window from the database and compares row counts and a checksum (sum of forecasts) with what was validated. | `reconcile.py` |
| Alert | Posts to a Slack/Teams webhook when a run fails, data is missing or rows are rejected. | `alerts.py` |
| Report | SQL views feed a static HTML dashboard (Chart.js). | `report.py`, `sql/views.sql` |

Every run is recorded in `grid.etl_runs` with its status, row counts and messages.

## Run it locally

You need Docker, or Python 3.11+ and a PostgreSQL database.

```bash
# With Docker
make up          # start PostgreSQL
make run         # load the last 7 days
make report      # build reports/index.html, then open it in a browser

# Without Docker
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
export DATABASE_URL=postgresql://grid:grid_local_only@localhost:5432/grid
PYTHONPATH=src .venv/bin/python -m gridcarbon.pipeline --days 7
PYTHONPATH=src .venv/bin/python -m gridcarbon.report

# Check the API and validation without a database
PYTHONPATH=src python -m gridcarbon.pipeline --days 2 --dry-run
```

Options: `--days N`, `--start 2026-12-01 --end 2026-12-08`, `--dry-run`. Settings come from environment variables (see `.env.example`).

## Tests

```bash
make test
```

- **Unit tests** use a fake HTTP session that answers like the real API, so they run offline in under a second. They cover chunking, retries, parsing, every validation rule, window handling and report rendering.
- **Integration tests** run the full pipeline against a real PostgreSQL. They check loading, reconciliation, idempotent re-runs and the views. In CI they run against a Postgres service container.

## CI/CD

| Workflow | Trigger | What it does |
|---|---|---|
| `ci.yml` | every push / PR | Lint (ruff), unit and integration tests against Postgres, Docker build, `terraform fmt` and `validate` |
| `daily-pipeline.yml` | 06:17 UTC daily, or manual | Runs the real pipeline for the last 30 days, builds the dashboard, keeps raw data as an artifact and publishes to GitHub Pages |

To enable the dashboard, go to repo **Settings → Pages → Source** and choose **GitHub Actions**. To get failure alerts, add an `ALERT_WEBHOOK_URL` repository secret.

## Deploy to AWS (optional)

`infra/terraform` provisions:

- an S3 raw bucket (encrypted, versioned, public access blocked, moves to Glacier after 90 days);
- an ECR repository with image scanning;
- RDS PostgreSQL 16, private, encrypted, with its connection string held in Secrets Manager;
- an ECS Fargate task with least-privilege IAM roles;
- CloudWatch logs;
- an EventBridge Scheduler that runs the task daily.

See [infra/terraform/README.md](infra/terraform/README.md). It uses the default VPC to keep costs and setup small. That trade-off is explained there.

## Project layout

```
src/gridcarbon/     pipeline code (extract, transform, validate, load, reconcile, alerts, report)
sql/                schema and reporting views
tests/              unit + integration tests
infra/terraform/    AWS infrastructure
.github/workflows/  CI and the scheduled pipeline
docs/               architecture notes
```

## What I'd add next

- Regional data (14 DNO regions) to compare Scotland and the South East
- dbt for the reporting layer, with schema tests
- Table partitioning by month once the history grows
- Data freshness SLO with an alert if no successful run in 26 hours

## Data source and licence

Carbon intensity data © National Energy System Operator (NESO), from the Carbon Intensity API, used under its terms. Code released under the MIT licence.
