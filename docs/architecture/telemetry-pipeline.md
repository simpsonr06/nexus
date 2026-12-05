# NEXUS Telemetry Pipeline Architecture

## 1. End-to-End Data Flow

```text
Instrumented Python Application (services/sample_app — nexus-demo-store)
   │  OpenTelemetry SDK (OTLP HTTP :4318)
   ▼
OpenTelemetry Collector (otel/opentelemetry-collector-contrib:0.111.0)
   ├──► ClickHouse (nexus_telemetry.otel_traces — 72h TTL)
   └──► Prometheus (scrape :8889 application metrics + :8888 collector telemetry)
   │
   ▼
NEXUS FastAPI Query API (services/api — /api/v1/telemetry/*)
```

## 2. Separation of Concerns

Per [ADR-002](../decisions/ADR-002-telemetry-architecture.md):
- **PostgreSQL (`nexus`)** stores transactional control-plane metadata (`projects`, future `identity`, `alerting`, `incidents`).
- **ClickHouse (`nexus_telemetry`)** stores high-volume distributed traces and spans (`otel_traces`) with columnar compression and automatic 72-hour TTL retention.
- **Prometheus** scrapes OTLP-exported application metrics (`:8889`) and Collector internal pipeline metrics (`:8888`) with 7-day TSDB retention.

## 3. Security & Query Guardrails

- **No PII or Secrets in Spans**: Instrumented endpoints attach only non-sensitive operational attributes (`http.request.method`, `http.route`, `http.response.status_code`, `db.system.name`, `db.operation.name`, `order.id`, `order.product_id`).
- **Parameterized ClickHouse Queries**: All `services/api` queries use ClickHouse HTTP bound parameters (`{trace_id:String}`, `{window_minutes:UInt32}`, `{limit:UInt32}`).
- **Bounded Queries**: `window_minutes` is capped at `10080` (7 days), `limit` at `100`, `offset` at `5000`, and trace span retrieval at `500` spans per trace.
- **Explicit Unavailability**: If ClickHouse or Prometheus is unconfigured or unreachable, NEXUS returns `503 Service Unavailable` (`telemetry_storage_unavailable`) rather than fabricated statistics.

