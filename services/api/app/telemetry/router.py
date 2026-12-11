"""
HealthCore — Telemetry Router (Stub)
======================================
Endpoint temporal de verificación de telemetría.

Propósito
---------
Este endpoint es **temporal y solo para verificación**.
Su único propósito es permitir comprobar que el payload
de eventos llega con el formato correcto.

En la Fase 3 se reemplazará por la implementación real
con validación completa contra allowlists y persistencia
en Supabase.

Comportamiento actual
---------------------
- Acepta ``POST /telemetry/events`` con body ``{ "events": [...] }``
- Valida que cada evento cumpla el modelo ``TelemetryEvent``
- Registra en log la cantidad de eventos recibidos y sus ``event_type``
- Responde ``200 OK`` con ``{ "received": N }``
- **No persiste nada**
"""

import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlmodel import Session

from app.db.supa_conn import get_session
from app.telemetry.models import TelemetryEventRecord
from app.telemetry.schemas import (
    TelemetryBatchRequest,
    TelemetryBatchResponse,
    TelemetryEvent,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/telemetry", tags=["telemetry"])

_CATALOG_PATH = Path(__file__).resolve().parents[4] / "docs" / "telemetry" / "event-schemas.json"
_CATALOG = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
_EVENT_SCHEMAS: dict[str, Any] = _CATALOG.get("events", {})


def _property_matches_type(value: Any, schema: dict[str, Any]) -> bool:
    expected = schema.get("type")
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    return True


def _validate_allowlist(event_type: str, properties: dict[str, Any]) -> dict[str, Any]:
    event_schema = _EVENT_SCHEMAS.get(event_type)
    if event_schema is None:
        raise ValueError("Unknown event_type")

    allowlist = event_schema.get("allowlist", {})
    filtered: dict[str, Any] = {}

    for key, property_schema in allowlist.items():
        if key not in properties:
            if property_schema.get("required"):
                raise ValueError(f"Missing required property: {key}")
            continue

        value = properties[key]
        if not _property_matches_type(value, property_schema):
            raise ValueError(f"Invalid property type: {key}")

        enum_values = property_schema.get("enum")
        if enum_values is not None and value not in enum_values:
            raise ValueError(f"Invalid property value: {key}")

        minimum = property_schema.get("minimum")
        maximum = property_schema.get("maximum")
        if isinstance(minimum, (int, float)) and isinstance(value, (int, float)):
            if value < minimum:
                raise ValueError(f"Property below minimum: {key}")
        if isinstance(maximum, (int, float)) and isinstance(value, (int, float)):
            if value > maximum:
                raise ValueError(f"Property above maximum: {key}")

        filtered[key] = value

    if set(properties) - set(allowlist):
        raise ValueError("Properties contain keys outside the allowlist")

    return filtered


def _derive_level(event_type: str) -> str:
    if event_type in {"api_error_recorded", "frontend_error_captured"}:
        return "error"
    if any(token in event_type for token in ("failed", "rejected", "unauthorized", "insufficient", "expired")):
        return "warn"
    return "info"


def _derive_value(properties: dict[str, Any]) -> float | None:
    for key in (
        "duration_ms",
        "value",
        "quantity",
        "stock_after",
        "load_time_ms",
        "dom_interactive_ms",
        "dom_complete_ms",
        "response_time_ms",
        "days_until_expiry",
    ):
        value = properties.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _parse_timestamp(raw_timestamp: str) -> datetime:
    if raw_timestamp.endswith("Z"):
        raw_timestamp = raw_timestamp[:-1] + "+00:00"
    return datetime.fromisoformat(raw_timestamp)


def _get_client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()
    if request.client:
        return request.client.host
    return "127.0.0.1"


def _anonymize_ip(ip_address: str) -> str:
    if ":" in ip_address:
        parts = ip_address.split(":")
        return ":".join(parts[:-1] + ["xxxx"])
    parts = ip_address.split(".")
    if len(parts) == 4:
        return ".".join(parts[:3] + ["xxx"])
    return "unknown"


def _sanitize_login_properties(
    event_type: str,
    properties: dict[str, Any],
    request: Request,
) -> dict[str, Any]:
    if event_type not in {"user_login_attempted", "user_login_failed"}:
        return properties

    sanitized = dict(properties)
    email = sanitized.get("email")
    if isinstance(email, str):
        sanitized["email"] = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()

    provided_ip = sanitized.get("ip_address")
    ip_address = provided_ip if isinstance(provided_ip, str) else _get_client_ip(request)
    sanitized["ip_address"] = _anonymize_ip(ip_address)
    return sanitized


@router.post("/events", response_model=TelemetryBatchResponse)
def receive_events(
    request: Request,
    body: TelemetryBatchRequest,
    session: Session = Depends(get_session),
):
    """Validate events individually and bulk-persist only the valid rows."""
    records: list[TelemetryEventRecord] = []
    rejected = 0

    for raw_event in body.events:
        try:
            raw_event = dict(raw_event)
            properties = raw_event.get("properties")
            event_type = raw_event.get("event_type")
            if isinstance(properties, dict) and isinstance(event_type, str):
                raw_event["properties"] = _sanitize_login_properties(
                    event_type,
                    properties,
                    request,
                )

            event = TelemetryEvent.model_validate(raw_event)
            filtered_tags = _validate_allowlist(event.event_type, event.properties)
            timestamp = _parse_timestamp(event.timestamp)

            records.append(
                TelemetryEventRecord(
                    timestamp=timestamp,
                    service="backoffice" if event.source == "frontend" else "api",
                    event_type=event.event_type,
                    level=_derive_level(event.event_type),
                    value=_derive_value(filtered_tags),
                    message=None,
                    tags=filtered_tags,
                )
            )
        except (ValidationError, ValueError, TypeError, OverflowError):
            rejected += 1

    if records:
        try:
            session.add_all(records)
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Failed to bulk insert telemetry events")
            raise HTTPException(status_code=500, detail="Could not persist telemetry events")

    received = len(body.events)
    stored = len(records)

    logger.info(
        "Telemetry batch processed: received=%d stored=%d rejected=%d",
        received,
        stored,
        rejected,
    )

    return TelemetryBatchResponse(received=received, stored=stored, rejected=rejected)
