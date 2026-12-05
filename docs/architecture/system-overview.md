# NEXUS System Overview

## 1. Purpose

NEXUS is a production-oriented **Developer Reliability and Observability Platform**. It provides engineering teams with unified visibility into service health, distributed traces, structured logs, deployment events, dependency topologies, automated alerting, incident lifecycles, and root-cause diagnosis.

## 2. Architectural Style: Modular Monolith

NEXUS is built initially as a **Modular Monolith** rather than a fleet of independent microservices:

- **Web Application (`apps/web`)**: Next.js + TypeScript UI for dashboards, service graphs, trace/log exploration, alert configuration, and incident response.
- **API & Orchestration (`services/api`)**: FastAPI backend exposing versioned HTTP/REST endpoints, auth middleware, dependency injection, and module wiring.
- **Domain Modules (`modules/*`)**: Cohesive, loosely coupled domain packages with explicit public interfaces:
  - `identity`: Users, workspaces, RBAC, API keys, authentication.
  - `projects`: Registered services, environments, ingestion tokens, retention settings.
  - `telemetry`: OTLP/API ingestion contracts, validation, normalization, routing.
  - `observability`: Query facades across ClickHouse and Prometheus for traces, logs, and metrics.
  - `service_graph`: Dependency edge extraction, latency/error rollups, topology views.
  - `deployments`: Release markers, commit/version metadata, change correlation.
  - `alerting`: Rule definitions, evaluation schedules, threshold/anomaly checks, notifications.
  - `incidents`: Incident creation, state transitions, timelines, responder assignment.
  - `diagnosis`: Automated correlation of deployments, error spikes, and upstream/downstream anomalies.

Modules do **not** run as separate network services in Stage 1+. This avoids premature distributed-systems overhead while keeping module boundaries clean enough to extract a hot path (such as `telemetry` ingestion) later if scale demands it.

## 3. Data Plane vs. Control Plane Separation

A foundational principle of NEXUS is the strict separation of **transactional application metadata** from **high-volume telemetry data**:

| Concern | Store | Workload Characteristics | Examples |
| :--- | :--- | :--- | :--- |
| **Control Plane / Metadata** | **PostgreSQL** | Low-to-moderate volume, ACID transactions, relational integrity, frequent updates | Users, workspaces, projects, API keys, alert rules, incident records, deployment markers |
| **Telemetry Analytics** | **ClickHouse** | Append-heavy, high cardinality, columnar compression, analytical scans | Distributed traces, spans, structured logs, raw event payloads |
| **Time-Series Metrics** | **Prometheus** | Numeric counters/gauges/histograms, scrape & remote-write, PromQL aggregation | Request rates, error ratios, latency percentiles, collector/API health |
| **Ingestion Pipeline** | **OpenTelemetry Collector** | Protocol translation, batching, filtering, fan-out | OTLP gRPC (`4317`) / HTTP (`4318`) -> ClickHouse & Prometheus |
| **Async / Caching (Deferred)** | **Redis** | *Introduced only when required* | Background job queues, rate-limiting counters, short-lived query cache |

## 4. High-Level Data Flow

```text
Instrumented Services
   │  (OTLP gRPC / HTTP)
   ▼
OpenTelemetry Collector (infrastructure/otel)
   ├──► ClickHouse (traces, spans, logs)
   └──► Prometheus (metrics)

User / Browser
   │
   ▼
Next.js Frontend (apps/web)
   │  (HTTPS / JSON)
   ▼
FastAPI Modular Monolith (services/api -> modules/*)
   ├──► PostgreSQL (metadata, auth, rules, incidents, deployments)
   ├──► ClickHouse (observability queries, service_graph, diagnosis)
   └──► Prometheus (metric queries, alerting evaluation)
```

## 5. Local Development Infrastructure

Local development is orchestrated via **Docker Compose** (`infrastructure/docker/`), running lightweight containers for PostgreSQL, ClickHouse, Prometheus, and the OpenTelemetry Collector. Kubernetes and Kafka are explicitly excluded to keep local resource consumption predictable and minimal.

