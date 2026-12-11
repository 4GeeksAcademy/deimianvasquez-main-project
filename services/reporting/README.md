# HealthCore Reporting API

This module exposes the monthly clinic supply performance pipeline through the central FastAPI application in `services/api/`. It does not create a second API server and contains no ETL implementation; flows are imported from `data/pipelines/`.

## Routes

- `GET /reporting/pipeline-runs/latest` returns the latest run metadata.
- `POST /reporting/pipeline-runs` schedules a manual run and returns its `run_id`. Admin role required.
- `GET /reporting/monthly-clinic-supply-performance?month_start=YYYY-MM-01` returns the selected/latest completed month, including clinic totals and department consumption.

All routes require an authenticated user. Responses contain aggregate supply metrics only; source events and patient data are never returned.

## Database setup

Apply `services/api/migrations/20261211_create_reporting_pipeline.sql` to the configured PostgreSQL/Supabase database before running the API pipeline. The migration creates the exact required primary KPI table, a department-grain companion table, and `reporting.pipeline_runs`.

## Pipeline execution

The reporting cycle is monthly, targeting the first business day of the month. Run the previous completed UTC month with:

```bash
uv run --project services/api python data/pipelines/pipeline.py
```

To backfill a specific month, pass its first UTC day, for example `--month-start 2026-11-01`. A production scheduler/deployment is not configured in this milestone; the command and API trigger run the flow on demand.

Database tasks use three retries with a five-second delay to absorb short transient connection failures; loads are transactionally idempotent. The transform task caches results for one hour, keyed by its month and extracted input. The optional evaluation snapshot can fail without changing a successfully loaded report. Manual API triggers use FastAPI `BackgroundTasks`, which runs in the API process and is not a durable distributed worker.