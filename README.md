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
- [Backend Architecture](docs/architecture/backend-architecture.md)
- [Frontend Architecture](docs/architecture/frontend-architecture.md)
- [Database Design](docs/architecture/database-design.md)
- [Telemetry Pipeline Architecture](docs/architecture/telemetry-pipeline.md)
- [Distributed Services Architecture](docs/architecture/distributed-services.md)
- [Service Discovery Architecture](docs/architecture/service-discovery.md)
- [OpenTelemetry Collector Architecture](docs/architecture/otel-collector.md)
- [Engineering Standards](docs/architecture/engineering-standards.md)
- [ADR-001: Modular Monolith Architecture](docs/decisions/ADR-001-modular-monolith.md)
- [ADR-002: Telemetry & Data Separation Architecture](docs/decisions/ADR-002-telemetry-architecture.md)
- [Local Development Runbook](docs/runbooks/local-development.md)
- [Frontend Development Runbook](docs/runbooks/frontend-development.md)
- [Telemetry Development Runbook](docs/runbooks/telemetry-development.md)
- [Distributed Tracing Runbook](docs/runbooks/distributed-tracing.md)
- [Failure Injection Runbook](docs/runbooks/failure-injection.md)
- [Troubleshooting Runbook](docs/runbooks/troubleshooting.md)
- [Telemetry Troubleshooting Runbook](docs/runbooks/telemetry-troubleshooting.md)
- [Contributing Guide](CONTRIBUTING.md)

---

## Backend Setup & Verification

1. **Create the Python 3.13 virtual environment and install dependencies**:
   ```powershell
   & "C:\Users\mhdab\AppData\Local\Programs\Python\Python313\python.exe" -m venv services/api/.venv
   services/api/.venv/Scripts/python.exe -m pip install --no-cache-dir -r services/api/requirements.txt
   ```
2. **Configure environment variables**:
   ```powershell
   Copy-Item .env.example .env
   ```
   (`.env` is gitignored; never commit secrets.)
3. **Run isolated backend tests (SQLite)**:
   ```powershell
   Set-Location services/api
   .\.venv\Scripts\python.exe -m pytest -v
   ```
4. **Run the API server locally**:
   ```powershell
   Set-Location services/api
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
   - Liveness: `GET /health`
   - Readiness: `GET /ready`
   - API v1 info: `GET /api/v1`
   - OpenAPI docs: `GET /docs`

See [docs/runbooks/local-development.md](docs/runbooks/local-development.md) for Docker Compose profiles and Alembic migrations.

---

## Frontend Setup & Running Locally

1. **Install dependencies and run the Next.js dashboard on port `3001`**:
   ```powershell
   Set-Location apps/web
   npm install
   npm run dev
   ```
   Open `http://127.0.0.1:3001` in your browser (with the backend running on `http://127.0.0.1:8000`).
2. **Run frontend checks**:
   ```powershell
   Set-Location apps/web
   npm run typecheck
   npm run test
   npm run build
   ```

