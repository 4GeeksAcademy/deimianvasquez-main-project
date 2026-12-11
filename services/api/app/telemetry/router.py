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

import logging

from fastapi import APIRouter

from app.telemetry.schemas import TelemetryBatchRequest, TelemetryBatchResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.post(
    "/events",
    response_model=TelemetryBatchResponse,
)
def receive_events(body: TelemetryBatchRequest):
    """
    Recibe un lote de eventos de telemetría.

    Por ahora solo valida el formato, registra en log y responde 200.
    En la Fase 3 persistirá los eventos en Supabase.

    El modelo ``TelemetryEvent`` valida automáticamente:
    - ``eventId``: string (UUID)
    - ``timestamp``: string ISO 8601
    - ``event_type``: formato ``entidad_accion``
    - ``schemaVersion``: semver
    - ``source``: ``backend`` o ``frontend``
    - ``properties``: objeto JSON
    """
    count = len(body.events)
    event_types = [e.event_type for e in body.events]

    logger.info(
        "Telemetry batch received: %d events | types: %s",
        count,
        event_types,
    )

    # Log individual de cada evento para depuración
    for event in body.events:
        logger.debug(
            "Event %s | type=%s | userId=%s | source=%s",
            event.eventId,
            event.event_type,
            event.userId,
            event.source,
        )

    return TelemetryBatchResponse(received=count)
