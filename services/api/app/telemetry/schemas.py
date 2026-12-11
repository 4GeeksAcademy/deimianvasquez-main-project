"""
HealthCore — Telemetry Schemas (Pydantic)
===========================================
Modelo del envelope estándar de telemetría.

Refleja exactamente el envelope definido en
``docs/telemetry/event-schemas.json``.

Este modelo se reutilizará sin cambios en la Fase 3
cuando se implemente la persistencia en Supabase.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class TelemetryEvent(BaseModel):
    """
    Envelope estándar de un evento de telemetría.

    Todos los campos son obligatorios. El campo ``properties``
    es un dict genérico cuyo contenido se validará contra el
    allowlist de cada ``event_type`` en la Fase 3.
    """

    eventId: str = Field(
        ...,
        description="Identificador único del evento (UUIDv4). Generado en el origen.",
    )
    timestamp: str = Field(
        ...,
        description="Momento exacto en que ocurrió el evento, en UTC (ISO 8601).",
    )
    sessionId: str = Field(
        ...,
        description="Identificador de la sesión del usuario.",
    )
    userId: str = Field(
        ...,
        description="Identificador del usuario que generó el evento. Usar 'system' si es automático.",
    )
    event_type: str = Field(
        ...,
        pattern=r"^[a-z]+(_[a-z]+)+$",
        description="Tipo de evento en formato entidad_accion con verbos en pasado.",
    )
    schemaVersion: str = Field(
        ...,
        pattern=r"^\d+\.\d+\.\d+$",
        description="Versión del esquema del evento (semver).",
    )
    requestId: str = Field(
        ...,
        description="Identificador de correlación frontend-backend-logs.",
    )
    source: str = Field(
        ...,
        pattern=r"^(backend|frontend)$",
        description="Origen del evento.",
    )
    properties: dict[str, Any] = Field(
        ...,
        description="Payload específico del evento. Solo contiene claves definidas en el allowlist.",
    )


class TelemetryBatchRequest(BaseModel):
    """
    Cuerpo laxo del endpoint POST /telemetry/events.

    Los elementos se validan individualmente dentro del handler para
    permitir aceptación parcial de lotes mixtos.
    """

    events: list[dict[str, Any]]


class TelemetryBatchResponse(BaseModel):
    """
    Respuesta del endpoint POST /telemetry/events.

    Reporta el total recibido, persistido y rechazado.
    """

    received: int
    stored: int
    rejected: int
