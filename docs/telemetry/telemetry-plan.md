# HealthCore — Plan de Telemetría

> **Proyecto:** Sistema de Telemetría (Plan · Captura · Almacenamiento · Reporte)
> **Unidad:** HealthCore Digital
> **Versión:** 1.0
> **Fecha:** 2026-12-11

---

## Índice

1. [Resumen ejecutivo](#1-resumen-ejecutivo)
2. [Fase 1 — Catálogo de oportunidades de datos](#2-fase-1--catálogo-de-oportunidades-de-datos)
   - 2.1 [Métricas obligatorias (del BRIEFING)](#21-métricas-obligatorias-del-briefing)
   - 2.2 [Flujo de gestión de inventario — puntos de instrumentación](#22-flujo-de-gestión-de-inventario--puntos-de-instrumentación)
   - 2.3 [Otras secciones del backoffice](#23-otras-secciones-del-backoffice)
   - 2.4 [Resumen del catálogo](#24-resumen-del-catálogo)
3. [Fase 2 — Diseño del Event Envelope](#3-fase-2--diseño-del-event-envelope)
   - 3.1 [Envelope estándar](#31-envelope-estándar)
   - 3.2 [Esquemas de eventos](#32-esquemas-de-eventos)
   - 3.3 [Datos sensibles y PII](#33-datos-sensibles-y-pii)
4. [Fase 3 — Estrategia de entrega](#4-fase-3--estrategia-de-entrega)
   - 4.1 [Stream vs. Batch](#41-stream-vs-batch)
   - 4.2 [Throttle / Debounce](#42-throttle--debounce)
   - 4.3 [Riesgos y exclusiones](#43-riesgos-y-exclusiones)
5. [Apéndice — Correspondencia BRIEFING vs. código actual](#5-apéndice--correspondencia-briefing-vs-código-actual)

---

## 1. Resumen ejecutivo

Este documento constituye la respuesta al **RFI** del equipo de gestión de HealthCore: *"¿El sistema de inventario puede generar información de negocio accionable?"*. El plan identifica **24 eventos de telemetría** que cubren tanto la operación del inventario como la salud técnica del backoffice y la experiencia de los operadores.

| Categoría              | Eventos | Obligatorios | Identificados |
|------------------------|---------|--------------|---------------|
| Inventario / Negocio   | 8       | 5            | 3             |
| Autenticación          | 4       | 0            | 4             |
| Navegación y UX        | 4       | 0            | 4             |
| Rendimiento            | 3       | 0            | 3             |
| Errores y validación   | 3       | 0            | 3             |
| Proveedores            | 2       | 0            | 2             |
| **Total**              | **24**  | **5**        | **19**        |

**Decisión de diseño más difícil:** determinar si `stock_threshold_triggered` debe calcularse en batch (consultando stock periódicamente) o en stream (evaluando tras cada orden). Se optó por stream porque la hipótesis de negocio (clínica sin insumo crítico) requiere detección inmediata para escalar a Operaciones.

---

## 2. Fase 1 — Catálogo de oportunidades de datos

### 2.1 Métricas obligatorias (del BRIEFING)

Las siguientes **5 métricas** son obligatorias según el BRIEFING de HealthCore. Constituyen el piso del plan.

| # | `event_type` | Se dispara cuando... | Hipótesis | Decisión que habilita |
|---|-------------|---------------------|-----------|----------------------|
| M1 | `inbound_order_created` | Una clínica registra la recepción de insumos de un proveedor | Necesitamos saber cuánto y qué insumo se compra, por clínica y proveedor | Consolidar compras entre clínicas y negociar mejores condiciones con proveedores |
| M2 | `outbound_order_created` | Una clínica registra el consumo de un insumo en un departamento | Necesitamos saber qué insumos se consumen más, y a qué ritmo, por clínica y departamento | Ajustar la reposición automática de insumos críticos por clínica |
| M3 | `stock_threshold_triggered` | El stock de un insumo cae por debajo del mínimo configurado para esa clínica | Necesitamos saber con qué frecuencia una clínica se queda corta de un insumo crítico | Priorizar el reabastecimiento urgente y escalar a Marcus (Operaciones Clínicas) |
| M4 | `direct_stock_edit_rejected` | Un usuario intenta modificar el stock directamente (fuera de una orden) y el sistema lo rechaza | Necesitamos saber si el personal intenta saltarse el control de trazabilidad | Reforzar capacitación o permisos en la clínica donde esto ocurra con más frecuencia |
| M5 | `supply_expiry_flagged` | Un lote de insumo se acerca a su fecha de vencimiento (ej. 30 días) | Necesitamos saber qué insumos están por vencer antes de que se conviertan en pérdida | Priorizar el uso o la baja controlada de ese lote antes del vencimiento |

**Nota:** Las métricas M3, M4 y M5 requieren cambios en el modelo de datos actual (ver [Apéndice](#5-apéndice--correspondencia-briefing-vs-código-actual)).

---

### 2.2 Flujo de gestión de inventario — puntos de instrumentación

El flujo completo de inventario, desde que un usuario autenticado accede hasta que completa una orden, tiene estos **puntos de instrumentación**:

```
Acceso al sistema → Autenticación → Navegación a inventario
  → Listar productos (consulta con stock calculado)
    → Ver detalle de producto
      → [Opción A] Crear orden de entrada (inbound)
        → Seleccionar producto, cantidad, proveedor, clínica
        → POST /inventory/orders/inbound → Éxito / Error
      → [Opción B] Crear orden de salida (outbound)
        → Seleccionar producto, cantidad, tipo, clínica
        → Validar stock disponible → POST /inventory/orders/outbound → Éxito / Error
      → [Opción C] Crear producto nuevo
        → POST /inventory/products → Éxito / Error
    → Ver historial de órdenes
```

**Puntos de instrumentación identificados (además de las obligatorias):**

| # | `event_type` | Punto en el flujo | Hipótesis | Decisión |
|---|-------------|-------------------|-----------|----------|
| I1 | `inventory_product_listed` | Usuario consulta la lista de productos | Necesitamos saber con qué frecuencia se consulta el catálogo y qué paginas se visitan | Optimizar la caché de productos y priorizar mejoras de UI en las secciones más visitadas |
| I2 | `inventory_product_created` | Usuario crea un nuevo producto en el catálogo | Necesitamos saber con qué frecuencia se amplía el catálogo y quién lo hace | Detectar duplicados o categorizaciones inconsistentes |
| I3 | `inventory_product_detail_viewed` | Usuario ve el detalle de un producto con su stock | Necesitamos saber qué productos generan más consultas de detalle | Identificar productos que requieren atención frecuente y podrían beneficiarse de alertas proactivas |
| I4 | `inventory_orders_listed` | Usuario consulta el historial de órdenes | Necesitamos saber si los operadores revisan el historial para tomar decisiones | Mejorar la visibilidad de la información en la lista de órdenes |

---

### 2.3 Otras secciones del backoffice

#### Autenticación

| # | `event_type` | Se dispara cuando... | Hipótesis | Decisión |
|---|-------------|---------------------|-----------|----------|
| A1 | `user_login_attempted` | Un usuario intenta autenticarse (éxito o fallo) | Necesitamos saber cuántos intentos de login ocurren por día y la tasa de fallo | Detectar ataques de fuerza bruta y umbrales de bloqueo |
| A2 | `user_login_failed` | Un intento de login falla por credenciales inválidas | Necesitamos saber qué cuentas concentran fallos y desde qué IP | Bloquear cuentas sospechosas y notificar a seguridad |
| A3 | `user_logout` | Un usuario cierra sesión explícitamente | Necesitamos saber la duración media de las sesiones activas | Identificar sesiones anómalamente largas (posible robo de token) |
| A4 | `password_reset_requested` | Un usuario solicita restablecimiento de contraseña | Necesitamos saber con qué frecuencia se pierden o bloquean credenciales | Mejorar el flujo de recuperación o detectar abuso del formulario |

#### Navegación y UX

| # | `event_type` | Se dispara cuando... | Hipótesis | Decisión |
|---|-------------|---------------------|-----------|----------|
| N1 | `page_viewed` | Un operador navega a una sección del backoffice | Necesitamos saber qué secciones son más visitadas y en qué orden | Priorizar mejoras de UI y optimizar los tiempos de carga de las secciones más usadas |
| N2 | `feature_abandoned` | Un usuario inicia un flujo (crear orden, crear producto) y lo abandona antes de completarlo | Necesitamos saber qué pasos del formulario provocan abandono | Rediseñar los pasos conflictivos o agregar validación temprana |
| N3 | `navigation_search_performed` | Un usuario usa el campo de búsqueda del backoffice | Necesitamos saber qué términos de búsqueda son más frecuentes y si encuentran resultados | Mejorar el índice de búsqueda o agregar atajos a las secciones más buscadas |
| N4 | `session_expired` | La sesión de un usuario expira mientras está activo en una página | Necesitamos saber con qué frecuencia los operadores pierden su sesión activa | Ajustar el TTL del token o implementar renovación silenciosa |

#### Rendimiento

| # | `event_type` | Se dispara cuando... | Hipótesis | Decisión |
|---|-------------|---------------------|-----------|----------|
| R1 | `api_latency_recorded` | Una petición a la API supera un umbral de latencia (ej. >500ms) | Necesitamos saber qué endpoints son lentos y en qué condiciones | Priorizar optimizaciones (caching, consultas N+1, índices) |
| R2 | `frontend_error_captured` | El frontend captura un error no controlado (JS exception) | Necesitamos saber qué errores de frontend están afectando a los operadores sin que el equipo lo sepa | Corregir bugs antes de que escalen |
| R3 | `api_error_recorded` | La API devuelve un error 5xx | Necesitamos saber la tasa de error del servidor y qué endpoints fallan más | Priorizar la corrección de errores y ajustar alertas de disponibilidad |

#### Errores y validación

| # | `event_type` | Se dispara cuando... | Hipótesis | Decisión |
|---|-------------|---------------------|-----------|----------|
| E1 | `validation_error_occurred` | El backend rechaza un payload por validación (422) | Necesitamos saber qué campos causan más errores de validación | Mejorar la UX de los formularios o la documentación de la API |
| E2 | `insufficient_stock_rejected` | Una orden de salida se rechaza por stock insuficiente | Necesitamos saber qué productos se intentan consumir sin stock suficiente | Ajustar umbrales de reorden o alertar antes de que el stock llegue a cero |
| E3 | `unauthorized_access_attempted` | Un usuario intenta acceder a un recurso sin permisos (403) | Necesitamos saber si hay patrones de acceso no autorizado | Revisar roles y permisos, o detectar actividad maliciosa |

#### Proveedores

| # | `event_type` | Se dispara cuando... | Hipótesis | Decisión |
|---|-------------|---------------------|-----------|----------|
| P1 | `supplier_registered` | Un nuevo proveedor es registrado en el directorio | Necesitamos saber con qué frecuencia se incorporan proveedores y de qué categorías | Evaluar la diversidad de la base de proveedores |
| P2 | `supplier_status_changed` | Un proveedor es activado o suspendido | Necesitamos saber si hay proveedores que se suspenden con frecuencia (problemas de cumplimiento) | Revisar relaciones con proveedores problemáticos |

---

### 2.4 Resumen del catálogo

| Grupo | Eventos | Obligatorios | Identificados |
|-------|---------|--------------|---------------|
| Inventario (obligatorias BRIEFING) | 5 | 5 | 0 |
| Inventario (oportunidades) | 3 | 0 | 3 |
| Autenticación | 4 | 0 | 4 |
| Navegación y UX | 4 | 0 | 4 |
| Rendimiento | 3 | 0 | 3 |
| Errores y validación | 3 | 0 | 3 |
| Proveedores | 2 | 0 | 2 |
| **Total** | **24** | **5** | **19** |

---

## 3. Fase 2 — Diseño del Event Envelope

### 3.1 Envelope estándar

Todo evento de telemetría en HealthCore debe incluir los siguientes campos. No se permite emitir un evento sin todos los campos marcados como **obligatorios**.

```json
{
  "eventId": "uuid-string",
  "timestamp": "2026-12-11T14:30:00.000Z",
  "sessionId": "uuid-string",
  "userId": "string",
  "event_type": "string (entidad_accion)",
  "schemaVersion": "1.0",
  "requestId": "uuid-string",
  "source": "backend | frontend",
  "properties": {}
}
```

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `eventId` | `string (UUIDv4)` | ✅ | Identificador único del evento. Generado en el origen. |
| `timestamp` | `string (ISO 8601)` | ✅ | Momento exacto en que ocurrió el evento, en UTC. |
| `sessionId` | `string (UUIDv4)` | ✅ | Identificador de la sesión del usuario. Se genera al iniciar sesión y dura hasta el logout o expiración. |
| `userId` | `string` | ✅ | Identificador del usuario que generó el evento (o `"system"` si es automático). |
| `event_type` | `string` | ✅ | Tipo de evento en formato `entidad_accion` con verbos en pasado. Ej: `inbound_order_created`. |
| `schemaVersion` | `string` | ✅ | Versión del esquema del evento (semver). Permite evolucionar los eventos sin romper consumidores. |
| `requestId` | `string (UUIDv4)` | ✅ | Identificador de correlación que une el frontend, backend y logs para una misma petición HTTP. |
| `source` | `string` | ✅ | Origen del evento: `"backend"` o `"frontend"`. |
| `properties` | `object` | ✅ | Payload específico del evento. Solo contiene las claves definidas en el allowlist de cada evento. |

### 3.2 Esquemas de eventos

#### Convenciones

- Los campos marcados con `🟢` son obligatorios en `properties`.
- Los campos marcados con `🟡` son opcionales.
- Ningún campo de `properties` contiene PHI (Protected Health Information).
- El campo `department` describe únicamente el área clínica (ej. `general_consultation`, `chronic_care`), nunca un identificador de paciente.

---

#### M1 — `inbound_order_created`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `clinic_id` | `integer` | 🟢 | ID de la clínica (1–12) |
| `country` | `string` | 🟢 | `US` o `UK` |
| `product_id` | `integer` | 🟢 | ID del producto recibido |
| `product_category` | `string` | 🟢 | Categoría del producto (`ppe`, `wound_care`, `diagnostics`, `medications`, `consumables`) |
| `product_name` | `string` | 🟢 | Nombre del producto (para legibilidad en dashboards) |
| `quantity` | `integer` | 🟢 | Cantidad recibida |
| `vendor_name` | `string` | 🟢 | Nombre del proveedor |
| `order_id` | `integer` | 🟢 | ID de la orden de entrada generada |

---

#### M2 — `outbound_order_created`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `clinic_id` | `integer` | 🟢 | ID de la clínica (1–12) |
| `country` | `string` | 🟢 | `US` o `UK` |
| `product_id` | `integer` | 🟢 | ID del producto consumido |
| `product_category` | `string` | 🟢 | Categoría del producto |
| `product_name` | `string` | 🟢 | Nombre del producto |
| `quantity` | `integer` | 🟢 | Cantidad consumida |
| `department` | `string` | 🟢 | Área clínica donde se consumió (ej. `general_consultation`, `chronic_care`). Nunca un identificador de paciente. |
| `consumption_type` | `string` | 🟢 | `clinical_use` o `expiry_waste` |
| `order_id` | `integer` | 🟢 | ID de la orden de salida generada |
| `stock_after` | `integer` | 🟡 | Stock restante después del consumo (para auditoría) |

---

#### M3 — `stock_threshold_triggered`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `clinic_id` | `integer` | 🟢 | ID de la clínica (1–12) |
| `country` | `string` | 🟢 | `US` o `UK` |
| `product_id` | `integer` | 🟢 | ID del producto que cruzó el umbral |
| `product_category` | `string` | 🟢 | Categoría del producto |
| `product_name` | `string` | 🟢 | Nombre del producto |
| `current_stock` | `integer` | 🟢 | Stock actual después de la operación |
| `threshold_minimum` | `integer` | 🟢 | Mínimo configurado para ese producto en esa clínica |
| `triggered_by_order_id` | `integer` | 🟡 | ID de la orden de salida que provocó el cruce de umbral (si aplica) |
| `triggered_by_order_type` | `string` | 🟡 | `inbound` o `outbound` |

---

#### M4 — `direct_stock_edit_rejected`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `clinic_id` | `integer` | 🟢 | ID de la clínica donde ocurrió el intento |
| `country` | `string` | 🟢 | `US` o `UK` |
| `product_id` | `integer` | 🟢 | ID del producto que se intentó modificar |
| `product_name` | `string` | 🟢 | Nombre del producto |
| `attempted_action` | `string` | 🟢 | Descripción de la acción rechazada (ej. `direct_stock_update`, `delete_order`) |
| `rejection_reason` | `string` | 🟢 | Motivo del rechazo (ej. `stock_not_editable_directly`) |
| `user_role` | `string` | 🟡 | Rol del usuario que intentó la acción (`admin`, `manager`, `user`) |

---

#### M5 — `supply_expiry_flagged`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `clinic_id` | `integer` | 🟢 | ID de la clínica donde está el lote |
| `country` | `string` | 🟢 | `US` o `UK` |
| `product_id` | `integer` | 🟢 | ID del producto próximo a vencer |
| `product_category` | `string` | 🟢 | Categoría del producto |
| `product_name` | `string` | 🟢 | Nombre del producto |
| `expiry_date` | `string (ISO 8601)` | 🟢 | Fecha de vencimiento del lote |
| `days_until_expiry` | `integer` | 🟢 | Días restantes hasta el vencimiento |
| `quantity_affected` | `integer` | 🟢 | Cantidad del lote próxima a vencer |
| `batch_info` | `string` | 🟡 | Identificador del lote (si está disponible) |

---

#### I1 — `inventory_product_listed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `filters_applied` | `object` | 🟡 | Filtros usados en la consulta (categoría, país, etc.) |
| `result_count` | `integer` | 🟢 | Número de productos devueltos |
| `page` | `integer` | 🟢 | Página solicitada |
| `response_time_ms` | `integer` | 🟡 | Tiempo de respuesta de la consulta (frontend感知) |

---

#### I2 — `inventory_product_created`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `product_id` | `integer` | 🟢 | ID del producto creado |
| `product_category` | `string` | 🟢 | Categoría asignada |
| `product_country` | `string` | 🟢 | País del producto (`US` o `UK`) |

---

#### I3 — `inventory_product_detail_viewed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `product_id` | `integer` | 🟢 | ID del producto consultado |
| `product_name` | `string` | 🟢 | Nombre del producto |
| `current_stock` | `integer` | 🟢 | Stock mostrado en el detalle |

---

#### I4 — `inventory_orders_listed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `result_count` | `integer` | 🟢 | Número de órdenes devueltas |
| `filter_type` | `string` | 🟡 | Tipo de filtro aplicado (`all`, `inbound`, `outbound`) |

---

#### A1 — `user_login_attempted`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `email` | `string` | 🟢 | Email del usuario (se almacena hasheado en el lake, no en claro en logs) |
| `success` | `boolean` | 🟢 | `true` si la autenticación fue exitosa |
| `ip_address` | `string` | 🟢 | Dirección IP del cliente (anonimizada: último octeto enmascarado) |
| `user_agent` | `string` | 🟡 | User-Agent del navegador |

---

#### A2 — `user_login_failed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `email` | `string` | 🟢 | Email intentado (hasheado) |
| `failure_reason` | `string` | 🟢 | `invalid_credentials`, `account_deactivated` |
| `ip_address` | `string` | 🟢 | IP anonimizada |
| `consecutive_failures` | `integer` | 🟡 | Número de fallos consecutivos detectados para esa cuenta |

---

#### A3 — `user_logout`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `session_duration_minutes` | `integer` | 🟢 | Duración de la sesión en minutos |

---

#### A4 — `password_reset_requested`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `email` | `string` | 🟢 | Email del solicitante (hasheado) |
| `ip_address` | `string` | 🟢 | IP anonimizada |

---

#### N1 — `page_viewed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `page_path` | `string` | 🟢 | Ruta de la página visitada (ej. `/inventory`, `/incidents`) |
| `page_title` | `string` | 🟡 | Título de la página |
| `referrer` | `string` | 🟡 | Página desde la que navegó el usuario |
| `load_time_ms` | `integer` | 🟡 | Tiempo de carga de la página desde la perspectiva del frontend |

---

#### N2 — `feature_abandoned`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `feature_name` | `string` | 🟢 | Nombre del flujo abandonado (`create_inbound_order`, `create_outbound_order`, `create_product`) |
| `current_step` | `string` | 🟢 | Paso del formulario en el que se produjo el abandono |
| `time_spent_seconds` | `integer` | 🟡 | Tiempo que el usuario estuvo en el formulario antes de abandonar |

---

#### N3 — `navigation_search_performed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `search_query` | `string` | 🟢 | Término de búsqueda (almacenado en minúsculas, sin tokens sensibles) |
| `result_count` | `integer` | 🟢 | Número de resultados devueltos |

---

#### N4 — `session_expired`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `current_page` | `string` | 🟢 | Página en la que el usuario perdió la sesión |
| `session_duration_minutes` | `integer` | 🟢 | Duración de la sesión hasta la expiración |

---

#### R1 — `api_latency_recorded`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `endpoint` | `string` | 🟢 | Ruta del endpoint (ej. `GET /inventory/products`) |
| `method` | `string` | 🟢 | Método HTTP |
| `duration_ms` | `integer` | 🟢 | Duración de la petición en milisegundos |
| `status_code` | `integer` | 🟢 | Código de respuesta HTTP |
| `threshold_ms` | `integer` | 🟢 | Umbral que se superó para registrar este evento |

---

#### R2 — `frontend_error_captured`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `error_message` | `string` | 🟢 | Mensaje del error (sanitizado, sin trazas de usuario) |
| `error_stack` | `string` | 🟡 | Stack trace (sin incluir valores de variables) |
| `page_path` | `string` | 🟢 | Página donde ocurrió el error |
| `component` | `string` | 🟡 | Componente React donde se capturó el error |

---

#### R3 — `api_error_recorded`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `endpoint` | `string` | 🟢 | Ruta del endpoint |
| `method` | `string` | 🟢 | Método HTTP |
| `status_code` | `integer` | 🟢 | Código 5xx |
| `error_type` | `string` | 🟢 | Clase de la excepción (ej. `IntegrityError`, `HTTPException`) |
| `error_detail` | `string` | 🟡 | Mensaje de error (sin PHI) |

---

#### E1 — `validation_error_occurred`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `endpoint` | `string` | 🟢 | Ruta del endpoint que rechazó la petición |
| `method` | `string` | 🟢 | Método HTTP |
| `errors` | `array` | 🟢 | Lista de errores de validación: `[{field, message}]` |

---

#### E2 — `insufficient_stock_rejected`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `clinic_id` | `integer` | 🟢 | ID de la clínica |
| `product_id` | `integer` | 🟢 | ID del producto |
| `product_name` | `string` | 🟢 | Nombre del producto |
| `requested_quantity` | `integer` | 🟢 | Cantidad solicitada |
| `available_stock` | `integer` | 🟢 | Stock disponible en el momento del rechazo |

---

#### E3 — `unauthorized_access_attempted`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `endpoint` | `string` | 🟢 | Ruta a la que se intentó acceder |
| `method` | `string` | 🟢 | Método HTTP |
| `user_role` | `string` | 🟢 | Rol del usuario (`admin`, `manager`, `user`) |
| `required_permission` | `string` | 🟡 | Permiso requerido (si se conoce) |

---

#### P1 — `supplier_registered`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `supplier_id` | `integer` | 🟢 | ID del proveedor registrado |
| `supplier_name` | `string` | 🟢 | Nombre del proveedor |
| `category` | `string` | 🟢 | Categoría del proveedor |
| `country` | `string` | 🟢 | País del proveedor (`USA` o `UK`) |

---

#### P2 — `supplier_status_changed`

| Campo | Tipo | Obligatorio | Descripción |
|-------|------|-------------|-------------|
| `supplier_id` | `integer` | 🟢 | ID del proveedor |
| `previous_status` | `string` | 🟢 | Estado anterior |
| `new_status` | `string` | 🟢 | Nuevo estado (`active` o `suspended`) |

---

### 3.3 Datos sensibles y PII

| Evento | Campo sensible | Estrategia |
|--------|---------------|------------|
| `user_login_attempted`, `user_login_failed`, `password_reset_requested` | `email` | Se almacena hasheado (SHA-256) en el almacenamiento de telemetría. Solo se usa para correlación temporal; no se puede recuperar el email original desde el lake. |
| `user_login_attempted`, `user_login_failed`, `password_reset_requested` | `ip_address` | Se anonimiza enmascarando el último octeto (ej. `192.168.1.xxx`). |
| Todos los eventos de inventario | `department` | Solo contiene nombres de área clínica. **Nunca** identificadores de pacientes, diagnósticos ni ningún dato PHI. |
| `frontend_error_captured` | `error_message`, `error_stack` | Se sanitiza para eliminar cualquier valor de variable que pudiera contener datos de pacientes. |

**Regla general:** ningún evento de este plan contiene PHI. Los únicos campos que podrían considerarse PII son `email` e `ip_address` en eventos de autenticación, y se anonimizan antes de persistir.

---

## 4. Fase 3 — Estrategia de entrega

### 4.1 Stream vs. Batch

| Evento | Entrega | Justificación |
|--------|---------|---------------|
| `inbound_order_created` | **Stream** | La decisión de consolidar compras necesita datos frescos. Una orden de entrada debe reflejarse en dashboards operativos en segundos. |
| `outbound_order_created` | **Stream** | El consumo de insumos críticos debe detectarse de inmediato para ajustar reposición. |
| `stock_threshold_triggered` | **Stream** | **Decisión crítica:** una clínica sin EPP o medicamento necesita reabastecimiento urgente. No puede esperar a un batch diario. |
| `direct_stock_edit_rejected` | **Batch** | La decisión de reforzar capacitación se toma en revisión semanal. No requiere reacción inmediata. |
| `supply_expiry_flagged` | **Batch (diario)** | El vencimiento es predecible; un batch diario que evalúe productos con vencimiento ≤30 días es suficiente para priorizar uso o baja. |
| `inventory_product_listed` | **Batch** | Datos de uso de UI, sin urgencia operativa. |
| `inventory_product_created` | **Stream** | La creación de un producto puede requerir revisión inmediata para evitar duplicados. |
| `inventory_product_detail_viewed` | **Batch** | Analítica de UI, sin urgencia. |
| `inventory_orders_listed` | **Batch** | Analítica de UI, sin urgencia. |
| `user_login_attempted` | **Stream** | La detección de fuerza bruta requiere análisis en tiempo real. |
| `user_login_failed` | **Stream** | Un patrón de fallos consecutivos debe disparar bloqueo inmediato. |
| `user_logout` | **Batch** | Métrica de duración de sesión, sin urgencia. |
| `password_reset_requested` | **Batch** | Bajo volumen, sin urgencia operativa. |
| `page_viewed` | **Batch** | Analytics de navegación, procesamiento por lotes estándar. |
| `feature_abandoned` | **Batch** | Análisis de UX, sin urgencia. |
| `navigation_search_performed` | **Batch** | Analytics de búsqueda. |
| `session_expired` | **Stream** | Si la tasa de expiración es alta, puede indicar un problema de configuración que requiere atención inmediata. |
| `api_latency_recorded` | **Stream** | Latencia alta puede indicar degradación del servicio; requiere alertas en tiempo real. |
| `frontend_error_captured` | **Stream** | Errores de frontend no capturados pueden estar bloqueando a operadores; detección temprana. |
| `api_error_recorded` | **Stream** | Errores 5xx requieren alertas inmediatas al equipo de tecnología. |
| `validation_error_occurred` | **Batch** | Análisis de tendencias, sin urgencia. |
| `insufficient_stock_rejected` | **Stream** | Un rechazo por stock insuficiente puede preceder a un `stock_threshold_triggered`. |
| `unauthorized_access_attempted` | **Stream** | Posible actividad maliciosa; requiere detección inmediata. |
| `supplier_registered` | **Batch** | Bajo volumen, sin urgencia. |
| `supplier_status_changed` | **Stream** | Un proveedor suspendido puede afectar órdenes de entrada en curso. |

**Resumen:** 13 eventos en stream, 12 en batch.

### 4.2 Throttle / Debounce

| Evento | Estrategia | Detalle |
|--------|-----------|---------|
| `page_viewed` | **Debounce (2s)** | Evitar múltiples eventos cuando un usuario navega rápidamente entre pestañas. Solo se emite el último después de 2s sin cambio de ruta. |
| `inventory_product_listed` | **Throttle (5s)** | Si un usuario cambia de página rápidamente en la paginación, solo registrar cada 5s como máximo. |
| `api_latency_recorded` | **Throttle (10s por endpoint)** | No registrar cada petición lenta individual; agregar por endpoint en ventanas de 10s y emitir la mediana. |
| `frontend_error_captured` | **Debounce (1s por tipo)** | Si un mismo error se repite en ráfaga (ej. bucle de render), solo registrar el primero. |

### 4.3 Riesgos y exclusiones

#### Eventos descartados

| Evento considerado | Motivo de exclusión |
|-------------------|---------------------|
| `product_expiry_date_updated` | El modelo actual no tiene fecha de vencimiento en `MedicalSupply`. Se incluirá cuando se agregue el campo. Por ahora, `supply_expiry_flagged` cubre la necesidad. |
| `user_registered` | El registro es un evento público. Podría ser explotado para enumerar usuarios. Se descarta por seguridad. |
| `password_changed` | No aporta valor de negocio significativo. El cambio de contraseña es un evento esperado. |
| `clinic_inventory_summary` | Sería un evento derivado (calculado), no primario. Se puede generar como dashboard materializado desde los eventos de orden. |
| `email_sent` (notificaciones, reset) | Bajo valor de negocio y alto volumen. Los logs del sistema de email ya cubren esta traza. |

#### Exclusiones por privacidad

- **No se capturan eventos de pacientes.** El sistema de inventario no gestiona pacientes, pero se refuerza que ningún evento debe contener identificadores de pacientes, diagnósticos ni ningún dato PHI.
- **No se capturan keystrokes ni eventos de formulario a nivel de campo individual.** Solo se registra el abandono del flujo completo (evento `feature_abandoned`), no cada interacción dentro del formulario.

#### Exclusiones por costo

- **No se registra `api_latency_recorded` para todas las peticiones.** Solo aquellas que superan un umbral configurable (default: 500ms). Esto evita un volumen masivo de eventos de baja cardinalidad.
- **Los eventos de navegación (`page_viewed`) no incluyen el contenido completo de la página ni metadatos extensos.** Solo ruta y título.

---

## 5. Apéndice — Correspondencia BRIEFING vs. código actual

El BRIEFING de HealthCore describe un modelo de datos conceptual que no coincide exactamente con la implementación actual. Esta sección documenta las diferencias y su impacto en la instrumentación.

| Concepto BRIEFING | Implementación actual | Impacto en telemetría |
|-------------------|---------------------|----------------------|
| `Product` con fecha de vencimiento (`expiry_date`) | `MedicalSupply` **sin** campo `expiry_date` | M5 (`supply_expiry_flagged`) requiere agregar `expiry_date` a `MedicalSupply` (o una tabla `SupplyBatch` separada) |
| `Product.category`: `medication`, `ppe`, `consumable`, `equipment` | `MedicalSupply.category`: `ppe`, `wound_care`, `diagnostics`, `medications`, `consumables` | Las categorías existentes se asignan a las del BRIEFING para efectos de reporting. `medications` → `medication`, `consumables` → `consumable`. `wound_care` y `diagnostics` no tienen equivalente directo; se documentan como categorías adicionales válidas. |
| Umbral mínimo de stock por clínica | No implementado | M3 (`stock_threshold_triggered`) requiere una nueva entidad `StockThreshold` o campo `min_stock` en `MedicalSupply` con configuración por clínica |
| `department` en órdenes de salida | `SupplyConsumption` no tiene `department` | M2 (`outbound_order_created`) requiere agregar `department` a `SupplyConsumption` |
| `InboundOrder` con datos de proveedor | `SupplyDelivery` con `vendor_name` | Equivalente directo. La instrumentación es inmediata. |
| `OutboundOrder` con tipo de consumo | `SupplyConsumption` con `consumption_type` | Equivalente directo. La instrumentación es inmediata. |
| Modificación directa de stock rechazada | No existe endpoint de modificación directa | M4 (`direct_stock_edit_rejected`) requiere agregar un endpoint o middleware que intercepte intentos y emita el evento antes de rechazar |

**Recomendación:** antes de instrumentar M3, M4 y M5, el equipo de tecnología debe implementar los cambios de modelo indicados arriba. Los eventos M1 y M2 pueden instrumentarse de inmediato sobre el código actual.
