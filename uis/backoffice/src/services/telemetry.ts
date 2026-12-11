/**
 * HealthCore — Telemetry Service
 * ================================
 * Sistema de captura de eventos de telemetría del lado del frontend.
 *
 * Características:
 * - Cola local con batch + debounce (10s / 20 eventos)
 * - Flush confiable con navigator.sendBeacon en visibilitychange
 * - Reintentos con backoff exponencial (hasta 3 intentos)
 * - Generación automática de eventId, sessionId, userId, timestamp,
 *   schemaVersion y requestId
 * - Única función pública: `track()`
 *
 * Uso:
 *   import { track } from "@/services/telemetry";
 *   track("inbound_order_created", { clinic_id: 3, ... });
 *
 * La URL del endpoint se lee de NEXT_PUBLIC_TELEMETRY_ENDPOINT.
 */

import { getCachedUser } from "@/services/api";

/* ── Constantes ─────────────────────────────────────────────────── */

const TELEMETRY_ENDPOINT =
  process.env.NEXT_PUBLIC_TELEMETRY_ENDPOINT ||
  "http://127.0.0.1:8000/telemetry/events";

/** Versión del esquema de eventos (semver) — debe coincidir con event-schemas.json */
const SCHEMA_VERSION = "1.0.0";

/** Intervalo de envío por batch en milisegundos */
const BATCH_INTERVAL_MS = 10_000;

/** Tamaño máximo de la cola antes de forzar envío */
const BATCH_MAX_SIZE = 20;

/** Número máximo de reintentos por lote */
const MAX_RETRIES = 3;

/** Origen fijo para eventos del frontend */
const SOURCE = "frontend" as const;

/* ── Estado interno ─────────────────────────────────────────────── */

interface QueuedEvent {
  eventId: string;
  timestamp: string;
  sessionId: string;
  userId: string;
  event_type: string;
  schemaVersion: string;
  requestId: string;
  source: typeof SOURCE;
  properties: Record<string, unknown>;
}

let queue: QueuedEvent[] = [];
let timerId: ReturnType<typeof setTimeout> | null = null;
let _sessionId: string | null = null;

/* ── Helpers ────────────────────────────────────────────────────── */

/**
 * Genera un UUIDv4 compatible con el formato del backend.
 */
function uuidv4(): string {
  // Usamos crypto.randomUUID() si está disponible (modern browsers, HTTPS)
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  // Fallback para entornos sin crypto.randomUUID
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

/**
 * Genera o recupera el sessionId almacenado en sessionStorage.
 */
function getOrCreateSessionId(): string {
  if (_sessionId) return _sessionId;

  try {
    _sessionId = sessionStorage.getItem("healthcore_session_id");
    if (!_sessionId) {
      _sessionId = uuidv4();
      sessionStorage.setItem("healthcore_session_id", _sessionId);
    }
  } catch {
    // sessionStorage no disponible (SSR), crear en memoria
    if (!_sessionId) _sessionId = uuidv4();
  }

  return _sessionId;
}

/**
 * Obtiene el userId del usuario autenticado actual.
 */
function getUserId(): string {
  try {
    const user = getCachedUser();
    if (user) {
      // Extraemos el email como identificador — en Fase 3 se usará el ID real
      return user.email;
    }
  } catch {
    // ignore
  }
  return "anonymous";
}

/**
 * Genera un requestId para correlación.
 */
function getRequestId(): string {
  return uuidv4();
}

/* ── Envío de lote ──────────────────────────────────────────────── */

/**
 * Envía un lote de eventos al endpoint de telemetría.
 * Implementa reintentos con backoff exponencial.
 */
async function flushBatch(events: QueuedEvent[]): Promise<boolean> {
  const payload = { events };

  for (let attempt = 0; attempt < MAX_RETRIES; attempt++) {
    try {
      const response = await fetch(TELEMETRY_ENDPOINT, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (response.ok) {
        return true;
      }

      // Error del servidor — reintentar
      if (response.status >= 500) {
        const delay = Math.pow(2, attempt) * 200; // 200ms, 400ms, 800ms
        await new Promise((resolve) => setTimeout(resolve, delay));
        continue;
      }

      // Error de validación (4xx) — no reintentar, descartar
      return false;
    } catch {
      // Error de red — reintentar con backoff
      if (attempt < MAX_RETRIES - 1) {
        const delay = Math.pow(2, attempt) * 500; // 500ms, 1000ms, 2000ms
        await new Promise((resolve) => setTimeout(resolve, delay));
      }
    }
  }

  return false; // Todos los reintentos fallaron
}

/**
 * Envía el lote actual de forma confiable usando sendBeacon.
 * Útil para el flush en visibilitychange, cuando la página se está cerrando.
 */
function flushBeacon(events: QueuedEvent[]): boolean {
  const payload = JSON.stringify({ events });
  const blob = new Blob([payload], { type: "application/json" });
  return navigator.sendBeacon(TELEMETRY_ENDPOINT, blob);
}

/**
 * Procesa la cola: envía los eventos pendientes.
 */
function processQueue(useBeacon = false): void {
  if (queue.length === 0) return;

  const batch = queue.splice(0);
  queue = [];

  if (useBeacon) {
    flushBeacon(batch);
  } else {
    // Disparo asíncrono — no await para no bloquear
    flushBatch(batch).then((success) => {
      if (!success) {
        // Lote descartado después de reintentos — los datos de telemetría
        // no son críticos y no deben bloquear la aplicación
        if (process.env.NODE_ENV === "development") {
          console.warn(
            `[Telemetry] Batch descartado tras ${MAX_RETRIES} intentos (${batch.length} eventos)`
          );
        }
      }
    });
  }
}

/* ── Inicialización ─────────────────────────────────────────────── */

/**
 * Inicializa el servicio de telemetría.
 * Debe llamarse una vez al iniciar la aplicación (en el layout raíz).
 *
 * Configura:
 * - El intervalo de batch periódico
 * - El listener de visibilitychange para sendBeacon
 */
export function initTelemetry(): void {
  // Inicializar sessionId
  getOrCreateSessionId();

  // Listener para visibilitychange — flush con sendBeacon
  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden" && queue.length > 0) {
        processQueue(true);
      }
    });
  }

  // Iniciar timer de batch periódico
  if (timerId === null) {
    timerId = setInterval(() => processQueue(false), BATCH_INTERVAL_MS);
  }
}

/**
 * Reinicia el sessionId (útil al hacer login/logout).
 */
export function resetSessionId(): void {
  _sessionId = null;
  try {
    sessionStorage.removeItem("healthcore_session_id");
  } catch {
    // ignore
  }
}

/* ── API pública ────────────────────────────────────────────────── */

/**
 * Registra un evento de telemetría.
 *
 * Es la ÚNICA función pública para enviar eventos. Todos los componentes
 * del backoffice deben usar esta función — nunca fetch/axios directos.
 *
 * @param eventType - Tipo de evento (formato: entidad_accion, ej. "inbound_order_created")
 * @param properties - Payload específico del evento (solo claves del allowlist)
 */
export function track(
  eventType: string,
  properties: Record<string, unknown> = {}
): void {
  const event: QueuedEvent = {
    eventId: uuidv4(),
    timestamp: new Date().toISOString(),
    sessionId: getOrCreateSessionId(),
    userId: getUserId(),
    event_type: eventType,
    schemaVersion: SCHEMA_VERSION,
    requestId: getRequestId(),
    source: SOURCE,
    properties,
  };

  queue.push(event);

  // Forzar envío si la cola alcanzó el tamaño máximo
  if (queue.length >= BATCH_MAX_SIZE) {
    processQueue(false);
  }
}
