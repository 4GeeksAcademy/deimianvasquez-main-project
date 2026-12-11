"""Database operations for reporting endpoints."""

from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session


def get_latest_pipeline_run(session: Session) -> dict[str, Any] | None:
    result = session.exec(
        text(
            """
            SELECT run_id, flow_name, trigger_source, requested_month, status,
                   started_at, finished_at, source_event_count, output_row_count,
                   checkpoint_phase, heartbeat_at, error_code
            FROM reporting.pipeline_runs
            ORDER BY started_at DESC
            LIMIT 1
            """
        )
    ).mappings().first()
    return dict(result) if result else None


def create_or_get_active_run(
    session: Session,
    run_id: UUID,
    month_start: date,
) -> tuple[UUID, bool]:
    session.exec(
        text(
            """
            UPDATE reporting.pipeline_runs
            SET status = 'Failed',
                finished_at = now(),
                error_code = 'stale_run_timeout',
                checkpoint_phase = COALESCE(checkpoint_phase, 'unknown')
            WHERE status = 'Running'
              AND heartbeat_at < now() - interval '30 minutes'
            """
        )
    )
    active = session.exec(
        text(
            """
            SELECT run_id
            FROM reporting.pipeline_runs
            WHERE requested_month = :month_start AND status = 'Running'
            ORDER BY started_at DESC
            LIMIT 1
            """
        ),
        params={"month_start": month_start},
    ).first()
    if active:
        session.commit()
        return active[0], False

    try:
        session.exec(
            text(
                """
                INSERT INTO reporting.pipeline_runs (
                    run_id, flow_name, trigger_source, requested_month, status,
                    started_at, source_event_count, output_row_count,
                    checkpoint_phase, heartbeat_at
                ) VALUES (
                    :run_id, 'monthly_clinic_supply_performance_flow',
                    'manual', :month_start, 'Running', now(), 0, 0,
                    'queued', now()
                )
                """
            ),
            params={"run_id": run_id, "month_start": month_start},
        )
        session.commit()
        return run_id, True
    except IntegrityError:
        session.rollback()
        active = session.exec(
            text(
                """
                SELECT run_id
                FROM reporting.pipeline_runs
                WHERE requested_month = :month_start AND status = 'Running'
                ORDER BY started_at DESC
                LIMIT 1
                """
            ),
            params={"month_start": month_start},
        ).first()
        if active:
            return active[0], False
        raise


def get_monthly_clinic_supply_performance(
    session: Session,
    month_start: date | None,
) -> tuple[date | None, list[dict[str, Any]], list[dict[str, Any]]]:
    if month_start is None:
        latest = session.exec(
            text(
                "SELECT max(month_start) FROM reporting.monthly_clinic_supply_performance"
            )
        ).first()
        month_start = latest[0] if latest else None
    if month_start is None:
        return None, [], []

    clinic_result = session.exec(
        text(
            """
            SELECT clinic_id, country, month_start, total_supply_cost,
                   supply_consumption_count, critical_stockout_count,
                   expiry_risk_count, currency
            FROM reporting.monthly_clinic_supply_performance
            WHERE month_start = :month_start
            ORDER BY clinic_id
            """
        ),
        params={"month_start": month_start},
    ).mappings().all()
    department_result = session.exec(
        text(
            """
            SELECT clinic_id, department, supply_consumption_count
            FROM reporting.monthly_clinic_department_supply_consumption
            WHERE month_start = :month_start
            ORDER BY clinic_id, department
            """
        ),
        params={"month_start": month_start},
    ).mappings().all()
    return (
        month_start,
        [dict(row) for row in clinic_result],
        [dict(row) for row in department_result],
    )