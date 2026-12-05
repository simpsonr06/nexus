# NEXUS Service Discovery & Dependency Graph

## 1. Derivation from Actual Telemetry

NEXUS never fabricates service relationships. Service topology is derived strictly from OpenTelemetry spans persisted in ClickHouse (`nexus_telemetry.otel_traces`) via `GET /api/v1/telemetry/service-map`.

- **Nodes**: Aggregated per `ServiceName` (`span_count`, `error_count`, `avg_duration_ms`, `last_seen`, `telemetry_source`).
- **Directed Edges**: Self-join `otel_traces AS c INNER JOIN otel_traces AS p ON c.TraceId = p.TraceId AND c.ParentSpanId = p.SpanId` where `c.ParentSpanId != ''` and `c.ServiceName != p.ServiceName`.
- **Edge Metrics**: `call_count`, `error_count`, `error_ratio` (`error_count / call_count`), `avg_duration_ms`, and `last_seen`.

## 2. Deployment Correlation

`GET /api/v1/deployments/{deployment_id}/telemetry?window_minutes=30` compares `span_count`, `error_count`, and `avg_duration_ms` for the target `service_name` in `[deployed_at - window, deployed_at)` vs `[deployed_at, deployed_at + window]`. Temporal correlation is explicitly documented as observational and does not establish causation.

