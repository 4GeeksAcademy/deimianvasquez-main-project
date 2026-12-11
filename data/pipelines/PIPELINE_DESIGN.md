# Pipeline de Desempeño Mensual de Insumos por Clínica

## Objetivo de negocio

Producir, el primer día hábil de cada mes, el **Reporte Mensual de Desempeño de Insumos por Clínica** para la Dra. Sandra Okonkwo (CEO) y Claire Whitfield (Chief Compliance Officer), con costo de insumos, actividad de consumo, quiebres críticos y riesgo de vencimiento por clínica, alimentado exclusivamente por las métricas obligatorias `inbound_order_created`, `outbound_order_created`, `stock_threshold_triggered` y `supply_expiry_flagged`.

El pipeline es una salida de reporting de negocio, independiente del análisis técnico existente en `GET /telemetry/report`. Lee `telemetry_events`; nunca escribe en esa tabla. No hace joins a nivel de paciente ni produce, almacena o registra identificadores de pacientes, diagnósticos o PHI.

## 1. Estado Actual

- La captura define un envelope común con `eventId`, `timestamp`, `sessionId`, `userId`, `event_type`, `schemaVersion`, `requestId`, `source` y `properties` en `docs/telemetry/event-schemas.json`.
- Los cuatro eventos de origen incluyen `clinic_id` (IDs enteros del 1 al 12) y `country` (`US` o `UK`). Sus propiedades se persisten en el JSONB `telemetry_events.tags`, junto con `event_type` y `timestamp`.
- `POST /telemetry/events` valida el envelope y las propiedades contra el catálogo, y guarda los eventos aceptados en Supabase. El catálogo se extendió para exigir `total_cost` numérico y no negativo en `inbound_order_created`; el importe representa el costo total de la recepción, en USD para `US` o GBP para `UK`.
- La persistencia actual no conserva `eventId`, `requestId` ni otros campos del envelope como columnas o tags. Por ello, aunque `eventId` llega a la API, todavía no permite deduplicar filas ya almacenadas ni reconstruir correlación evento-a-request desde `telemetry_events`.
- El reporte técnico existente (`services/api/app/telemetry/analysis.py` y `GET /telemetry/report`) responde preguntas de ingeniería sobre volumen diario, errores, latencia y fallos de autenticación. No calcula costo de insumos ni los cuatro KPIs de negocio de este documento.
- El repositorio tiene modelos operativos de inventario, pero no una dimensión canónica que enumere las 12 clínicas y su país. Los eventos aportan país para clínicas con actividad, pero no bastan para devolver clínicas sin eventos.

**Brecha:** liderazgo no tiene un consolidado mensual confiable, auditable y comparable por clínica para decidir sobre gasto y riesgo operativo. El reporte técnico no satisface esa necesidad; el nuevo resultado se publica en el esquema `reporting` y se consulta por un módulo separado `services/reporting/`.

## 2. Alcance y KPIs

### Grano y dimensiones

- Una fila por `clinic_id` y mes calendario UTC.
- `month_start` es el primer día del mes en UTC.
- Dimensiones de salida: `clinic_id`, `country` (`US`/`UK`), `month_start` y `currency` (`USD`/`GBP`). El `clinic_id` numérico de los eventos se normaliza a texto para la tabla de destino.
- Se devolverán las 12 clínicas, incluso si una clínica no tuvo eventos en el mes. La corrida depende de una fuente de verdad autorizada con los IDs de clínica y país; si no está disponible o contradice los eventos, la corrida falla con un error de calidad de datos en vez de adivinar el país.

### Fórmulas

| KPI | Evento | Cálculo mensual por clínica |
|---|---|---|
| `total_supply_cost` | `inbound_order_created` | Suma de `properties.total_cost`, interpretado como el costo total de cada recepción. No se multiplica por `quantity`. |
| `supply_consumption_count` | `outbound_order_created` | Conteo de eventos de consumo, no suma de unidades consumidas. |
| `critical_stockout_count` | `stock_threshold_triggered` | Conteo de eventos de cruce del umbral mínimo. |
| `expiry_risk_count` | `supply_expiry_flagged` | Conteo de eventos que marcan lotes próximos a vencer. |

Los eventos con `country = US` producen filas en `USD`; los de `UK`, en `GBP`. No se agregan monedas distintas en una misma fila ni se convierte moneda. Se valida que una clínica tenga un país consistente dentro de la dimensión y los eventos.

**Desajuste explícito de alcance:** la descripción de volumen de consumo menciona un desglose por departamento, pero la granularidad y la tabla exigidas son una fila por clínica y mes con un único `supply_consumption_count`. La v1 conserva el contrato exacto de tabla y reporta el total por clínica; el desglose por `department` queda pendiente de una decisión de negocio y de un cambio de contrato aprobado. No se presentará el total como si fuera un desglose departamental.

## 3. Fuente y extracción

La fuente de hechos es `telemetry_events`, consultada en modo de solo lectura. Se seleccionan únicamente `timestamp`, `event_type` y las propiedades necesarias de `tags`; no se extraen `userId`, `sessionId`, texto libre de logs ni datos ajenos a los cuatro eventos definidos.

Para un mes solicitado, la ventana temporal es semiabierta: desde `month_start 00:00:00 UTC` inclusive hasta el primer día del mes siguiente exclusivo. Esto asigna correctamente eventos de medianoche a un solo mes. La ejecución programada del primer día hábil procesa el mes calendario anterior. El backfill/reproceso manual recibe un `month_start` explícito.

Filtro de extracción:

```sql
SELECT timestamp, event_type, tags
FROM telemetry_events
WHERE timestamp >= :month_start_utc
  AND timestamp < :next_month_start_utc
  AND event_type IN (
    'inbound_order_created',
    'outbound_order_created',
    'stock_threshold_triggered',
    'supply_expiry_flagged'
  );
```

`total_cost` se valida como número no negativo y es obligatorio para nuevas recepciones. Un evento histórico sin costo no se interpreta como cero: se registra como problema de calidad y no se publica una cifra de costo que parezca completa. Una corrida solo puede marcarse `Completed` cuando la fuente pasó las validaciones del período y todas las filas destino se cargaron.

La tabla actual no conserva `eventId`; por lo tanto, el pipeline no puede deduplicar eventos repetidos leyendo únicamente el estado actual. **Prerrequisito de ingesta:** persistir `eventId` con una restricción única/upsert antes de insertar en `telemetry_events`, y tratar una repetición del mismo ID como ya aceptada. El pipeline no intentará deduplicar por `order_id`, porque no es una clave única de evento y no cubre los otros tres tipos.

## 4. Transformación, carga y flujo

La orquestación vive en `data/pipelines/`; las transformaciones reutilizables se ubican en `data/process/`, de acuerdo con el flujo del monorepo. La carga escribe solo en tablas del esquema `reporting`.

```mermaid
flowchart LR
    A[(telemetry_events<br/>solo lectura)] -->|ventana UTC + 4 event_type| B[ExtractTelemetryEvents]
    C[(Registro autorizado<br/>12 clínicas + país)] --> D[ValidateAndCompleteClinics]
    B --> E[TransformMonthlyClinicMetrics<br/>aggregate por clinic_id + month_start]
    D --> E
    E --> F[LoadMonthlyClinicMetrics<br/>upsert por clinic_id + month_start]
    F --> G[(reporting.monthly_clinic_supply_performance)]
    H[Prefect flow/tasks<br/>run_id + checkpoint + heartbeat] --> B
    H --> E
    H --> F
    H --> I[(reporting.pipeline_runs)]
```

Las transformaciones validan allowlists, tipos y rangos; convierten `clinic_id` a la representación textual canónica; asignan `currency`; agrupan por clínica y mes; y completan con ceros las clínicas sin eventos. La unidad de precio es el costo total del evento de recepción, no un costo unitario.

El contrato de destino para agregados es exactamente:

```sql
create table reporting.monthly_clinic_supply_performance (
  id uuid primary key default gen_random_uuid(),
  clinic_id text not null,
  country text not null,
  month_start date not null,
  total_supply_cost numeric not null default 0,
  supply_consumption_count integer not null default 0,
  critical_stockout_count integer not null default 0,
  expiry_risk_count integer not null default 0,
  currency text not null,
  computed_at timestamptz not null default now(),
  unique (clinic_id, month_start)
);
```

La salida contiene agregados exclusivamente por clínica/mes: no copia eventos, `eventId`, IDs de usuario/sesión, nombres de pacientes ni diagnósticos. El costo se acumula con precisión decimal y se persiste en `numeric`.

## 5. Idempotencia y recuperación

Hay dos límites de idempotencia diferentes:

1. **Ingesta de origen:** `eventId` es la clave idempotente del envelope. El servicio de telemetría debe imponer unicidad/upsert por ese ID y devolver una respuesta exitosa cuando recibe de nuevo un evento ya almacenado. Es un cambio upstream pendiente; hoy el modelo `TelemetryEventRecord` descarta ese campo.
2. **Agregado mensual:** el upsert de `reporting.monthly_clinic_supply_performance` usa la restricción única `(clinic_id, month_start)`. Cada ejecución recalcula el mes completo desde la fuente y reemplaza los valores de las 12 clínicas. Repetir la carga no crea filas adicionales y converge al mismo resultado para la misma fuente y dimensión de clínicas.

Si una carga por lotes falla después de insertar algunas clínicas, el run queda `Failed` con `checkpoint_phase = 'load'` y los contadores de filas intentadas/cargadas. El reintento vuelve a extraer y transformar el mes completo, y repite todos los upserts; las filas insertadas parcialmente se actualizan por su clave única. No se avanza a `Completed` hasta terminar la carga. Si se publica un evento tardío, se vuelve a ejecutar el mes afectado: el agregado se reemplaza y `computed_at` refleja la nueva publicación; el registro del nuevo run conserva el rastro de la corrida anterior que recalcula.

La ventana de trabajo y el mes solicitado quedan guardados en el run log. Los checkpoints `extract`, `transform` y `load` permiten identificar la última etapa completada. Si el proceso cae antes de persistir un resultado intermedio, se repite esa etapa; si cae durante una carga parcial, se reinicia la carga mensual idempotente desde el comienzo.

## 6. Observabilidad y auditoría

Se propone `reporting.pipeline_runs` como registro operativo separado de los agregados de negocio y del origen. Prefect conserva los estados y resultados de flow/tasks; este registro permite exponer estado y auditoría desde `services/reporting/` sin depender de logs efímeros.

| Campo | Tipo | Motivo de auditoría |
|---|---|---|
| `run_id` | UUID, PK | Identifica de forma única la ejecución y permite correlacionarla con Prefect y la solicitud manual. |
| `flow_name` | text | Identifica la versión lógica del pipeline que produjo el resultado. |
| `trigger_source` | text (`schedule`/`manual`) | Distingue ejecuciones programadas de las iniciadas por una persona/servicio. |
| `requested_month` | date | Identifica la partición mensual procesada, incluidos backfills. |
| `status` | text (`Running`/`Completed`/`Failed`) | Informa el resultado terminal o el trabajo en curso. |
| `started_at` | timestamptz | Mide inicio, duración y retraso respecto de la cadencia esperada. |
| `finished_at` | timestamptz nullable | Permite calcular duración y verificar que una corrida terminó. |
| `source_event_count` | integer | Explica el volumen leído y ayuda a detectar silencio o cambios abruptos. |
| `output_row_count` | integer | Confirma las filas agregadas/cargadas; en una publicación completa se esperan 12. |
| `checkpoint_phase` | text nullable | Permite localizar la etapa a reintentar después de una caída. |
| `heartbeat_at` | timestamptz | Distingue un proceso vivo de una ejecución abandonada. |
| `request_id` | UUID nullable | Correlaciona el disparo manual con trazas de la API; no es un ID de paciente. |
| `error_code` | text nullable | Clasifica fallos sin almacenar payloads ni datos sensibles. |
| `error_message` | text nullable, sanitizado | Da contexto operativo; se excluyen payloads, texto de paciente y secretos. |
| `supersedes_run_id` | UUID nullable | Mantiene trazabilidad cuando un evento tardío obliga a recalcular un mes ya publicado. |

Los logs incluyen `run_id`, `requested_month`, etapa, estado y conteos; nunca incluyen payloads completos ni datos de pacientes. `eventId` sirve para deduplicación upstream, no se copia al agregado. Actualmente el envelope `requestId` tampoco se persiste en `telemetry_events`, así que no puede usarse aún para unir un evento fuente con un run; el `request_id` del log cubre el disparo HTTP del pipeline y el run_id cubre la ejecución.

**Silencio vs. actividad cero:** doce filas con KPIs cero significan que la extracción se completó sin eventos de esos tipos; por sí solas no prueban que la captura funcionó. Un heartbeat independiente de la ingesta y los conteos `received/stored/rejected` de `POST /telemetry/events` deben monitorizarse junto con el heartbeat del pipeline. Una alerta se activa si no hay heartbeat de ingesta dentro de la ventana operativa esperada, aunque el pipeline haya publicado ceros. Esos indicadores no se derivan de la ausencia de eventos de negocio.

**Trazabilidad y tendencias:** cada ejecución registra su `run_id`, intervalo UTC, etapa, conteos por tipo y referencia al estado de Prefect; el `request_id` se conserva para el disparo HTTP. La ingesta debe mantener su correlación técnica `requestId` en logs y persistirla si se necesita consultar el vínculo evento-request. Para separar caída de captura de una caída real de actividad, comparar conteos por tipo y clínica con los heartbeats de ingesta y el registro autorizado de clínicas. No se usarán sesiones ni entidades a nivel de paciente.

## 7. Prefect y endpoints planeados

### Flows, tasks y estados

- Flow principal: `monthly_clinic_supply_performance_flow(month_start)`, programado para el primer día hábil del mes y ejecutable manualmente para un mes concreto.
- Task `extract_telemetry_events`: consulta de solo lectura en la ventana UTC y selección de los cuatro eventos autorizados.
- Task `transform_monthly_clinic_metrics`: validación, agregación por clínica/mes, moneda, ceros y comprobaciones de calidad.
- Task `load_monthly_clinic_metrics`: upsert idempotente del lote a la tabla de destino y actualización del checkpoint.
- Task de soporte `record_pipeline_run`: crea/actualiza metadatos de run, heartbeat, conteos y estado, sin payloads de eventos.
- Estados relevantes: `Running` durante ejecución, `Completed` solo tras validaciones y carga completa, `Failed` con etapa y error saneado. Las tasks reintentables usan retry con límite y backoff; el flujo se serializa por `month_start` para evitar dos publicaciones simultáneas de la misma partición.

Configuración y secretos se gestionan con Prefect Blocks: un bloque de conexión Supabase con credenciales de solo lectura para consultar `telemetry_events`, y credenciales con permisos de escritura limitados al esquema `reporting` para publicar agregados y runs. Ninguna clave se guarda en el documento, el código, logs o respuestas HTTP.

### API de reporting

El módulo nuevo `services/reporting/` solo valida solicitudes, invoca funciones/flows de `data/pipelines/` y serializa respuestas agregadas. Ninguna lógica ETL vive en la API.

| Endpoint | Comportamiento | Función/flow de `data/pipelines/` |
|---|---|---|
| `GET /reporting/pipeline-runs/latest` | Devuelve estado y metadata de la corrida más reciente; no incluye payloads ni datos sensibles. | `get_latest_pipeline_run()` |
| `POST /reporting/pipeline-runs` | Dispara una ejecución manual asíncrona; devuelve `202 Accepted` con `run_id` y mes solicitado. Una solicitud repetida para un mes que ya está corriendo devuelve el `run_id` activo en lugar de lanzar una corrida concurrente. | `start_monthly_clinic_supply_performance_run(month_start)` que inicia el flow de Prefect. |
| `GET /reporting/monthly-clinic-supply-performance?month_start=YYYY-MM-01` | Devuelve `month_start` y las 12 clínicas del mes. `month_start` es opcional; sin él se consulta el mes calculado más reciente. Si aún no hay un mes publicado, responde `404`. | `get_monthly_clinic_supply_performance(month_start)` |

Ejemplo de respuesta:

```json
{
  "month_start": "2026-07-01",
  "clinics": [
    {
      "clinic_id": "1",
      "country": "US",
      "total_supply_cost": 18420.50,
      "supply_consumption_count": 340,
      "critical_stockout_count": 1,
      "expiry_risk_count": 4,
      "currency": "USD"
    }
  ]
}
```

La respuesta ejemplifica la forma del contrato; no representa datos verificados de una clínica real. El endpoint de negocio no devuelve eventos crudos, IDs de evento, ni campos fuera del contrato de agregación.

### Controles de reintento y concurrencia

- Para retransmitir eventos de telemetría, el cliente backend conserva el mismo `eventId` en cada intento; la ingesta reconoce duplicados como ya almacenados y no vuelve a contarlos. Errores transitorios (timeout/5xx) son reintentables; errores de validación (4xx) requieren corregir el payload. El `POST /telemetry/events` actual aún necesita la unicidad/upsert upstream descrita anteriormente.
- Los eventos obligatorios de inventario tienen `source = backend`; no se depende de un buffer del navegador para capturarlos. Si en el futuro un cliente offline los envía en lote, debe mantener un `eventId` estable por evento y la deduplicación sigue siendo responsabilidad del servidor, no de `localStorage` ni del pipeline.
- Prefect aplica exclusión mutua por mes solicitado. El `run_id` identifica cada intento; la restricción única del agregado protege también contra repeticiones de carga. Para una petición manual duplicada mientras el mismo mes está activo, se devuelve el run activo.

## 8. Dependencias, límites y criterios de aceptación

Antes de una implementación productiva deben resolverse estas dependencias:

1. Hacer idempotente la ingesta por `eventId` y conservar la clave única en `telemetry_events`; la tabla actual no lo hace.
2. Proveer el registro autoritativo de las 12 clínicas y su país para completar ceros y validar consistencia. No inferir mappings desde formularios o datos semilla parciales.
3. Garantizar que `total_cost` se captura en cada nuevo `inbound_order_created` y definir cómo tratar meses históricos que no tienen este valor. No imputar costo cero.
4. Confirmar con negocio si la v1 requiere consumo por departamento. El esquema exacto recibido no permite ese desglose; esta propuesta no altera el nombre ni la granularidad de la tabla.
5. Aprovisionar Prefect, Blocks, ejecución programada el primer día hábil, permisos de base de datos, heartbeat de ingesta, alertas y autenticación/autorización para los endpoints nuevos.

La v1 se considera lista cuando produce las cuatro métricas para las 12 clínicas del mes, respeta UTC y USD/GBP por separado, puede repetirse sin duplicar ni inflar resultados, registra estado/checkpoint/errores sin PHI, y permite consultar, revisar y disparar runs mediante `services/reporting/`.

Quedan explícitamente fuera de este pipeline: modificar `services/telemetry/analysis.py` o `GET /telemetry/report`; escribir agregados en `telemetry_events`; incorporar eventos fuera de los cuatro indicados; convertir monedas; unir datos de pacientes; y construir un desglose por departamento antes de aprobar el cambio de granularidad.