"""Authenticated API routes for monthly business performance reporting."""

import logging
from datetime import date
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlmodel import Session

from services.api.app.auth.deps import get_current_user
from services.api.app.db.supa_conn import get_session
from services.api.app.users.schemas import UserInDB, UserRole
from data.pipelines.pipeline import monthly_clinic_supply_performance_flow

from .repository import (
    create_or_get_active_run,
    get_latest_pipeline_run,
    get_monthly_clinic_supply_performance as query_monthly_performance,
)
from .schemas import (
    ClinicSupplyPerformance,
    DepartmentConsumption,
    MonthlyClinicSupplyPerformanceResponse,
    PipelineRunAccepted,
    PipelineRunRequest,
    PipelineRunResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/reporting", tags=["reporting"])


@router.get("/pipeline-runs/latest", response_model=PipelineRunResponse)
def latest_pipeline_run(
    session: Session = Depends(get_session),
    _: UserInDB = Depends(get_current_user),
) -> PipelineRunResponse:
    run = get_latest_pipeline_run(session)
    if run is None:
        raise HTTPException(status_code=404, detail="No pipeline runs found")
    return PipelineRunResponse.model_validate(run)


@router.post(
    "/pipeline-runs",
    response_model=PipelineRunAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_pipeline_run(
    background_tasks: BackgroundTasks,
    payload: PipelineRunRequest | None = None,
    session: Session = Depends(get_session),
    current_user: UserInDB = Depends(get_current_user),
) -> PipelineRunAccepted:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin role required")

    from data.pipelines.pipeline import normalize_month_start

    month_start = normalize_month_start(payload.month_start if payload else None)
    try:
        run_id, should_start = create_or_get_active_run(
            session,
            uuid4(),
            month_start,
        )
    except Exception as error:
        logger.exception("Could not create reporting pipeline run")
        raise HTTPException(
            status_code=503,
            detail="Could not schedule the reporting pipeline",
        ) from error

    if should_start:
        background_tasks.add_task(
            monthly_clinic_supply_performance_flow,
            month_start.isoformat(),
            str(run_id),
            "manual",
        )
    return PipelineRunAccepted(run_id=run_id, month_start=month_start, status="Running")


@router.get(
    "/monthly-clinic-supply-performance",
    response_model=MonthlyClinicSupplyPerformanceResponse,
)
def monthly_clinic_supply_performance(
    month_start: date | None = Query(default=None),
    session: Session = Depends(get_session),
    _: UserInDB = Depends(get_current_user),
) -> MonthlyClinicSupplyPerformanceResponse:
    if month_start is not None and month_start.day != 1:
        raise HTTPException(status_code=422, detail="month_start must be the first day of a month")

    resolved_month, clinic_rows, department_rows = query_monthly_performance(
        session,
        month_start,
    )
    if resolved_month is None or not clinic_rows:
        raise HTTPException(status_code=404, detail="No monthly clinic report found")
    if len(clinic_rows) != 12:
        raise HTTPException(status_code=503, detail="Monthly clinic report is incomplete")

    departments_by_clinic: dict[str, list[DepartmentConsumption]] = {}
    for row in department_rows:
        departments_by_clinic.setdefault(row["clinic_id"], []).append(
            DepartmentConsumption(
                department=row["department"],
                supply_consumption_count=row["supply_consumption_count"],
            )
        )

    clinics = [
        ClinicSupplyPerformance(
            **row,
            department_consumption=departments_by_clinic.get(row["clinic_id"], []),
        )
        for row in clinic_rows
    ]
    return MonthlyClinicSupplyPerformanceResponse(
        month_start=resolved_month,
        clinics=clinics,
    )