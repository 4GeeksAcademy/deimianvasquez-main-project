"""Public response schemas for business performance reporting."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PipelineRunRequest(BaseModel):
    month_start: date | None = None

    @field_validator("month_start")
    @classmethod
    def require_first_of_month(cls, value: date | None) -> date | None:
        if value is not None and value.day != 1:
            raise ValueError("month_start must be the first day of a month")
        return value


class PipelineRunAccepted(BaseModel):
    run_id: UUID
    month_start: date
    status: Literal["Running"]


class PipelineRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: UUID
    flow_name: str
    trigger_source: str
    requested_month: date
    status: Literal["Running", "Completed", "Failed"]
    started_at: datetime
    finished_at: datetime | None
    source_event_count: int
    output_row_count: int
    checkpoint_phase: str | None
    heartbeat_at: datetime
    error_code: str | None


class DepartmentConsumption(BaseModel):
    department: str
    supply_consumption_count: int


class ClinicSupplyPerformance(BaseModel):
    clinic_id: str
    country: Literal["US", "UK"]
    total_supply_cost: Decimal
    supply_consumption_count: int
    critical_stockout_count: int
    expiry_risk_count: int
    currency: Literal["USD", "GBP"]
    department_consumption: list[DepartmentConsumption] = Field(default_factory=list)


class MonthlyClinicSupplyPerformanceResponse(BaseModel):
    month_start: date
    clinics: list[ClinicSupplyPerformance]