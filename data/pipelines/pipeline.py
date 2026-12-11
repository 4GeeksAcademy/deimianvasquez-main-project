"""Prefect pipeline for monthly clinic supply performance reporting."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from prefect import flow, task
from prefect.tasks import task_input_hash

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

logger = logging.getLogger(__name__)

EVENT_TYPES = (
    "inbound_order_created",
    "outbound_order_created",
    "stock_threshold_triggered",
    "supply_expiry_flagged",
)
CLINIC_COUNTRY = {
    **{clinic_id: "US" for clinic_id in range(1, 10)},
    **{clinic_id: "UK" for clinic_id in range(10, 13)},
}
CURRENCY_BY_COUNTRY = {"US": "USD", "UK": "GBP"}


def previous_month_start(today: date | None = None) -> date:
    """Return the first day of the most recently completed UTC month."""
    current = today or datetime.now(timezone.utc).date()
    first_of_current_month = date(current.year, current.month, 1)
    previous_month = first_of_current_month - timedelta(days=1)
    return date(previous_month.year, previous_month.month, 1)


def normalize_month_start(value: date | str | None) -> date:
    if value is None:
        return previous_month_start()
    if isinstance(value, str):
        value = date.fromisoformat(value)
    if value.day != 1:
        raise ValueError("month_start must be the first day of a calendar month")
    return value


def _next_month_start(month_start: date) -> date:
    if month_start.month == 12:
        return date(month_start.year + 1, 1, 1)
    return date(month_start.year, month_start.month + 1, 1)


def _get_engine():
    from services.api.app.db.supa_conn import engine

    return engine


@task(retries=3, retry_delay_seconds=5)
def extract_monthly_telemetry(month_start: str) -> list[dict[str, Any]]:
    """Read the four business events from the requested UTC month."""
    from sqlalchemy import text

    start = normalize_month_start(month_start)
    end = _next_month_start(start)
    query = text(
        """
        SELECT timestamp, event_type, tags
        FROM telemetry_events
        WHERE timestamp >= :month_start
          AND timestamp < :next_month_start
          AND event_type IN :event_types
        """
    ).bindparams(
        __import__("sqlalchemy").bindparam("event_types", expanding=True)
    )

    with _get_engine().connect() as connection:
        rows = connection.execute(
            query,
            {
                "month_start": datetime.combine(start, datetime.min.time(), timezone.utc),
                "next_month_start": datetime.combine(end, datetime.min.time(), timezone.utc),
                "event_types": EVENT_TYPES,
            },
        ).mappings()
        return [dict(row) for row in rows]


@task(
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=1),
)
def transform_monthly_clinic_metrics(
    rows: list[dict[str, Any]], month_start: str
) -> dict[str, Any]:
    """Aggregate source events into clinic-month and department rows."""
    normalized_month = normalize_month_start(month_start)
    clinic_metrics: dict[int, dict[str, Any]] = {
        clinic_id: {
            "clinic_id": str(clinic_id),
            "country": country,
            "month_start": normalized_month.isoformat(),
            "total_supply_cost": Decimal("0"),
            "supply_consumption_count": 0,
            "critical_stockout_count": 0,
            "expiry_risk_count": 0,
            "currency": CURRENCY_BY_COUNTRY[country],
        }
        for clinic_id, country in CLINIC_COUNTRY.items()
    }
    department_counts: dict[tuple[int, str], int] = defaultdict(int)
    expiry_lots: set[tuple[int, int, str]] = set()

    for row in rows:
        event_type = row.get("event_type")
        tags = row.get("tags")
        if event_type not in EVENT_TYPES or not isinstance(tags, dict):
            raise ValueError("Source row has an unsupported event or invalid tags")

        clinic_id = tags.get("clinic_id")
        if isinstance(clinic_id, bool) or not isinstance(clinic_id, int):
            raise ValueError("clinic_id must be an integer from 1 to 12")
        if clinic_id not in CLINIC_COUNTRY:
            raise ValueError("clinic_id is outside the configured clinic range")
        country = tags.get("country")
        if country != CLINIC_COUNTRY[clinic_id]:
            raise ValueError("Event country does not match the clinic country mapping")

        metrics = clinic_metrics[clinic_id]
        if event_type == "inbound_order_created":
            try:
                total_cost = Decimal(str(tags["total_cost"]))
            except (KeyError, InvalidOperation, ValueError) as error:
                raise ValueError("Inbound event is missing a valid total_cost") from error
            if not total_cost.is_finite() or total_cost < 0:
                raise ValueError("total_cost must be a finite non-negative number")
            metrics["total_supply_cost"] += total_cost
        elif event_type == "outbound_order_created":
            department = tags.get("department")
            if not isinstance(department, str) or not department.strip():
                raise ValueError("Outbound event is missing a valid department")
            metrics["supply_consumption_count"] += 1
            department_counts[(clinic_id, department)] += 1
        elif event_type == "stock_threshold_triggered":
            metrics["critical_stockout_count"] += 1
        else:
            product_id = tags.get("product_id")
            batch_info = tags.get("batch_info")
            if isinstance(product_id, bool) or not isinstance(product_id, int):
                raise ValueError("Expiry event is missing a valid product_id")
            if not isinstance(batch_info, str) or not batch_info.strip():
                raise ValueError("Expiry event is missing a stable batch_info")
            expiry_lots.add((clinic_id, product_id, batch_info.strip()))

    for clinic_id, _, _ in expiry_lots:
        clinic_metrics[clinic_id]["expiry_risk_count"] += 1

    clinic_rows = []
    for metrics in clinic_metrics.values():
        metrics["total_supply_cost"] = str(metrics["total_supply_cost"])
        clinic_rows.append(metrics)

    department_rows = [
        {
            "clinic_id": str(clinic_id),
            "country": CLINIC_COUNTRY[clinic_id],
            "month_start": normalized_month.isoformat(),
            "department": department,
            "supply_consumption_count": count,
        }
        for (clinic_id, department), count in sorted(department_counts.items())
    ]

    return {
        "month_start": normalized_month.isoformat(),
        "source_event_count": len(rows),
        "clinic_rows": clinic_rows,
        "department_rows": department_rows,
    }


@task(retries=3, retry_delay_seconds=5)
def load_monthly_clinic_metrics(aggregates: dict[str, Any]) -> int:
    """Atomically replace a month's clinic and department aggregates."""
    from sqlalchemy import text

    clinic_upsert = text(
        """
        INSERT INTO reporting.monthly_clinic_supply_performance (
          clinic_id, country, month_start, total_supply_cost,
          supply_consumption_count, critical_stockout_count,
          expiry_risk_count, currency, computed_at
        ) VALUES (
          :clinic_id, :country, :month_start, :total_supply_cost,
          :supply_consumption_count, :critical_stockout_count,
          :expiry_risk_count, :currency, now()
        )
        ON CONFLICT (clinic_id, month_start) DO UPDATE SET
          country = EXCLUDED.country,
          total_supply_cost = EXCLUDED.total_supply_cost,
          supply_consumption_count = EXCLUDED.supply_consumption_count,
          critical_stockout_count = EXCLUDED.critical_stockout_count,
          expiry_risk_count = EXCLUDED.expiry_risk_count,
          currency = EXCLUDED.currency,
          computed_at = now()
        """
    )
    department_insert = text(
        """
        INSERT INTO reporting.monthly_clinic_department_supply_consumption (
          clinic_id, country, month_start, department,
          supply_consumption_count, computed_at
        ) VALUES (
          :clinic_id, :country, :month_start, :department,
          :supply_consumption_count, now()
        )
        ON CONFLICT (clinic_id, month_start, department) DO UPDATE SET
          country = EXCLUDED.country,
          supply_consumption_count = EXCLUDED.supply_consumption_count,
          computed_at = now()
        """
    )
    month_start = date.fromisoformat(aggregates["month_start"])

    with _get_engine().begin() as connection:
        connection.execute(
            clinic_upsert,
            [
                {**row, "month_start": month_start}
                for row in aggregates["clinic_rows"]
            ],
        )
        connection.execute(
            text(
                "DELETE FROM reporting.monthly_clinic_department_supply_consumption "
                "WHERE month_start = :month_start"
            ),
            {"month_start": month_start},
        )
        if aggregates["department_rows"]:
            connection.execute(
                department_insert,
                [
                    {**row, "month_start": month_start}
                    for row in aggregates["department_rows"]
                ],
            )

    return len(aggregates["clinic_rows"]) + len(aggregates["department_rows"])


@task
def write_eval_snapshot(aggregates: dict[str, Any]) -> str:
    """Write aggregate-only validation output; never include source rows."""
    output_dir = REPOSITORY_ROOT / "data" / "eval"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / (
        f"monthly-clinic-supply-performance-{aggregates['month_start']}.json"
    )
    snapshot = {
        "month_start": aggregates["month_start"],
        "source_event_count": aggregates["source_event_count"],
        "clinic_rows": aggregates["clinic_rows"],
        "department_rows": aggregates["department_rows"],
    }
    output_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return str(output_path)


@task(retries=3, retry_delay_seconds=5)
def persist_pipeline_run(
    run_id: str,
    month_start: str,
    trigger_source: str,
    started_at: datetime,
    status: str,
    source_event_count: int = 0,
    output_row_count: int = 0,
    finished_at: datetime | None = None,
    checkpoint_phase: str | None = None,
    error_code: str | None = None,
) -> None:
    """Insert or update run metadata without storing event payloads."""
    from sqlalchemy import text

    statement = text(
        """
        INSERT INTO reporting.pipeline_runs (
          run_id, flow_name, trigger_source, requested_month, status,
          started_at, finished_at, source_event_count, output_row_count,
          checkpoint_phase, heartbeat_at, error_code
        ) VALUES (
          :run_id, 'monthly_clinic_supply_performance_flow', :trigger_source,
          :requested_month, :status, :started_at, :finished_at,
          :source_event_count, :output_row_count, :checkpoint_phase, now(), :error_code
        )
        ON CONFLICT (run_id) DO UPDATE SET
          status = EXCLUDED.status,
          finished_at = EXCLUDED.finished_at,
          source_event_count = EXCLUDED.source_event_count,
          output_row_count = EXCLUDED.output_row_count,
          checkpoint_phase = EXCLUDED.checkpoint_phase,
          heartbeat_at = now(),
          error_code = EXCLUDED.error_code
        """
    )
    with _get_engine().begin() as connection:
        connection.execute(
            statement,
            {
                "run_id": run_id,
                "trigger_source": trigger_source,
                "requested_month": date.fromisoformat(month_start),
                "status": status,
                "started_at": started_at,
                "finished_at": finished_at,
                "source_event_count": source_event_count,
                "output_row_count": output_row_count,
                "checkpoint_phase": checkpoint_phase,
                "error_code": error_code,
            },
        )


@flow(name="monthly-clinic-supply-performance")
def monthly_clinic_supply_performance_flow(
    month_start: date | str | None = None,
    run_id: str | None = None,
    trigger_source: str = "cli",
) -> dict[str, Any]:
    """Extract, aggregate and load the most recently completed month by default."""
    normalized_month = normalize_month_start(month_start).isoformat()
    actual_run_id = run_id or str(uuid4())
    started_at = datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    aggregates: dict[str, Any] | None = None
    checkpoint = "run_started"

    try:
        persist_pipeline_run(
            actual_run_id,
            normalized_month,
            trigger_source,
            started_at,
            "Running",
            checkpoint_phase=checkpoint,
        )
        checkpoint = "extract"
        rows = extract_monthly_telemetry(normalized_month)
        checkpoint = "transform"
        aggregates = transform_monthly_clinic_metrics(rows, normalized_month)
        checkpoint = "load"
        output_count = load_monthly_clinic_metrics(aggregates)
        checkpoint = "eval_snapshot"
        snapshot_state = write_eval_snapshot(aggregates, return_state=True)
        optional_error = None if snapshot_state.is_completed() else "eval_snapshot_failed"
        finished_at = datetime.now(timezone.utc)
        persist_pipeline_run(
            actual_run_id,
            normalized_month,
            trigger_source,
            started_at,
            "Completed",
            source_event_count=len(rows),
            output_row_count=output_count,
            finished_at=finished_at,
            checkpoint_phase=checkpoint,
            error_code=optional_error,
        )
        return {
            "run_id": actual_run_id,
            "month_start": normalized_month,
            "status": "Completed",
            "source_event_count": len(rows),
            "output_row_count": output_count,
            "optional_task_error": optional_error,
        }
    except Exception as error:
        logger.exception("Monthly clinic supply pipeline failed at %s", checkpoint)
        try:
            persist_pipeline_run(
                actual_run_id,
                normalized_month,
                trigger_source,
                started_at,
                "Failed",
                source_event_count=len(rows),
                output_row_count=0,
                finished_at=datetime.now(timezone.utc),
                checkpoint_phase=checkpoint,
                error_code=type(error).__name__,
            )
        except Exception:
            logger.exception("Could not persist failed pipeline run metadata")
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--month-start",
        help="UTC calendar month to process (YYYY-MM-01); defaults to previous month",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    result = monthly_clinic_supply_performance_flow(
        month_start=args.month_start,
        trigger_source="cli",
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()