CREATE SCHEMA IF NOT EXISTS reporting;

CREATE TABLE IF NOT EXISTS reporting.monthly_clinic_supply_performance (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    clinic_id text NOT NULL,
    country text NOT NULL,
    month_start date NOT NULL,
    total_supply_cost numeric NOT NULL DEFAULT 0,
    supply_consumption_count integer NOT NULL DEFAULT 0,
    critical_stockout_count integer NOT NULL DEFAULT 0,
    expiry_risk_count integer NOT NULL DEFAULT 0,
    currency text NOT NULL,
    computed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (clinic_id, month_start)
);

CREATE TABLE IF NOT EXISTS reporting.monthly_clinic_department_supply_consumption (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    clinic_id text NOT NULL,
    country text NOT NULL,
    month_start date NOT NULL,
    department text NOT NULL,
    supply_consumption_count integer NOT NULL DEFAULT 0,
    computed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (clinic_id, month_start, department)
);

CREATE TABLE IF NOT EXISTS reporting.pipeline_runs (
    run_id uuid PRIMARY KEY,
    flow_name text NOT NULL,
    trigger_source text NOT NULL,
    requested_month date NOT NULL,
    status text NOT NULL CHECK (status IN ('Running', 'Completed', 'Failed')),
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    source_event_count integer NOT NULL DEFAULT 0,
    output_row_count integer NOT NULL DEFAULT 0,
    checkpoint_phase text,
    heartbeat_at timestamptz NOT NULL DEFAULT now(),
    error_code text
);

CREATE INDEX IF NOT EXISTS idx_reporting_pipeline_runs_started_at
    ON reporting.pipeline_runs (started_at DESC);

CREATE INDEX IF NOT EXISTS idx_reporting_pipeline_runs_month_status
    ON reporting.pipeline_runs (requested_month, status);

CREATE UNIQUE INDEX IF NOT EXISTS uq_reporting_pipeline_runs_active_month
    ON reporting.pipeline_runs (requested_month)
    WHERE status = 'Running';