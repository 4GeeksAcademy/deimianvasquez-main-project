"""SQLModel for immutable telemetry event storage in Supabase."""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class TelemetryEventRecord(SQLModel, table=True):
    """A persisted telemetry event. Rows are append-only facts."""

    __tablename__ = "telemetry_events"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    timestamp: datetime = Field(index=True, nullable=False)
    service: str = Field(nullable=False)
    event_type: str = Field(index=True, nullable=False)
    level: str = Field(default="info", nullable=False)
    value: Optional[float] = Field(default=None)
    message: Optional[str] = Field(default=None)
    tags: dict[str, Any] = Field(default_factory=dict, sa_type=JSONB)
