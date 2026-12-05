# ADR-002: Telemetry Architecture & Metadata/Telemetry Data Separation

- **Status**: Accepted
- **Date**: 2026-12-05
- **Decision Makers**: NEXUS Engineering Architecture

## Context

An observability platform handles two fundamentally different data workloads:
1. **Control-plane / application metadata**: Users, organizations, projects, API keys, alert rules, incident states, and deployment records. This data requires ACID transactions, relational foreign keys, and low-latency point reads/writes.
2. **Telemetry data**: Distributed traces, spans, structured logs, and high-cardinality metrics. This data is append-only, arrives in bursts at high volume, and requires columnar compression and fast time-range/aggregation scans.

Storing high-volume telemetry inside PostgreSQL causes table bloat, vacuum contention, and poor analytical query performance. Conversely, storing mutable relational metadata in ClickHouse sacrifices ACID guarantees and relational integrity.

Additionally, introducing Kafka or Kubernetes in Stage 1 would violate local resource constraints and add unnecessary operational complexity before ingestion volume requires a distributed log.

## Decision

We will strictly separate **transactional metadata** from **high-volume telemetry** and standardize ingestion on OpenTelemetry:

1. **PostgreSQL** stores all transactional application metadata (`identity`, `projects`, `deployments`, `alerting` rules, `incidents`).
2. **ClickHouse** stores high-volume analytical telemetry (traces, spans, structured logs, diagnostic event streams).
3. **Prometheus** stores time-series operational and application metrics (counters, gauges, histograms) and serves PromQL queries.
4. **OpenTelemetry Collector** (`infrastructure/otel/`) acts as the unified telemetry ingestion gateway (OTLP gRPC/HTTP), handling batching, attribute normalization, and routing to ClickHouse and Prometheus.
5. **Redis** is **deferred**: it will only be introduced when concrete background job queuing, rate limiting, or caching requirements justify an additional stateful dependency.
6. **Kafka and Kubernetes** are explicitly **excluded** from the initial architecture; Docker Compose (`infrastructure/docker/`) provides reproducible local orchestration.

## Consequences

### Positive
- **Workload-optimized storage**: PostgreSQL remains fast and small for transactional state; ClickHouse handles high-volume analytical scans efficiently; Prometheus provides native PromQL metrics.
- **Vendor-neutral ingestion**: Standardizing on OTLP via the OpenTelemetry Collector decouples instrumented services from storage backends.
- **Lean footprint**: Minimal container count for local development while remaining production-aligned.

### Negative / Mitigations
- **Multiple datastores to operate**: Developers and CI must manage PostgreSQL, ClickHouse, Prometheus, and the OTel Collector. Mitigated by a unified Docker Compose setup and clear `.env.example` defaults.
- **Cross-store correlation**: Joining incident metadata (PostgreSQL) with trace/log evidence (ClickHouse) happens in the application layer (`modules/diagnosis`, `modules/observability`) using indexed `project_id`, `service_name`, `deployment_id`, and `trace_id` keys.

