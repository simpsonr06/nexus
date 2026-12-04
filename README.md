# NEXUS

**Developer Reliability and Observability Platform**

NEXUS is a production-oriented developer reliability and observability platform designed to unify telemetry ingestion, service dependency mapping, deployment correlation, alerting, incident management, and root-cause diagnosis in a single cohesive system.

---

## Architecture at a Glance

NEXUS follows a **Modular Monolith** architecture backed by purpose-built data stores that cleanly separate **transactional application metadata** from **high-volume telemetry data**:

- **Frontend (`apps/web`)**: Next.js + TypeScript
- **Backend API (`services/api`)**: FastAPI (Python) orchestrating domain modules under `modules/`
- **Transactional Metadata Store**: PostgreSQL (users, projects, API keys, alert rules, incidents, deployments)
- **Telemetry Analytics Store**: ClickHouse (traces, spans, structured logs, high-cardinality events)
- **Metrics Store**: Prometheus (time-series operational and application metrics)
- **Telemetry Ingestion**: OpenTelemetry Collector (OTLP ingestion, batching, routing)
- **Async / Caching (Deferred)**: Redis, introduced only when background queues or caching workloads justify it
- **Local Orchestration**: Docker Compose (lightweight, reproducible development)

See [docs/architecture/system-overview.md](docs/architecture/system-overview.md) and the [Architecture Decision Records](docs/decisions/) for full details.

---

## Repository Structure

```text
nexus/
├── apps/
│   └── web/                  # Next.js + TypeScript web application
├── services/
│   └── api/                  # FastAPI application entrypoint and API wiring
├── modules/                  # Domain modules (strict internal boundaries)
│   ├── identity/             # Auth, RBAC, API keys, workspaces
│   ├── projects/             # Project registry, environments, service catalog
│   ├── telemetry/            # Ingestion contracts, normalization, routing
│   ├── observability/        # Trace, log, and metric query facades
│   ├── service_graph/        # Dependency topology and health aggregation
│   ├── deployments/          # Release markers and deployment correlation
│   ├── alerting/             # Rule evaluation, thresholds, notification routing
│   ├── incidents/            # Incident lifecycle, timelines, ownership
│   └── diagnosis/            # Automated correlation and root-cause heuristics
├── infrastructure/
│   ├── docker/               # Dockerfiles and Compose definitions
│   ├── otel/                 # OpenTelemetry Collector configs
│   ├── prometheus/           # Prometheus scrape and recording rules
│   └── clickhouse/           # ClickHouse schemas and migrations
├── tests/
│   ├── unit/                 # Fast, isolated unit tests
│   ├── integration/          # Module and datastore integration tests
│   ├── e2e/                  # End-to-end user and ingestion flows
│   └── load/                 # Ingestion and query load tests
├── docs/
│   ├── architecture/         # System overview and engineering standards
│   ├── decisions/            # Architecture Decision Records (ADRs)
│   ├── api/                  # OpenAPI / endpoint contracts
│   └── runbooks/             # Operational and incident runbooks
├── scripts/                  # Developer utility and verification scripts
└── .github/
    └── workflows/            # CI/CD pipelines
```

---

## Engineering Standards & Docs

- [System Overview](docs/architecture/system-overview.md)
- [Engineering Standards](docs/architecture/engineering-standards.md)
- [ADR-001: Modular Monolith Architecture](docs/decisions/ADR-001-modular-monolith.md)
- [ADR-002: Telemetry & Data Separation Architecture](docs/decisions/ADR-002-telemetry-architecture.md)
- [Contributing Guide](CONTRIBUTING.md)

---

## Local Environment Notes

- Copy `.env.example` to `.env` before running local services (`.env` is gitignored; never commit secrets).
- **Python**: Python 3.13 is recommended for local backend virtual environments when prebuilt Windows binary wheels are not yet available for Python 3.14.
- **Node.js**: Node.js 24 LTS+ and npm 11+ for `apps/web`.
- **Docker**: Docker Compose is used for local infrastructure dependencies.
