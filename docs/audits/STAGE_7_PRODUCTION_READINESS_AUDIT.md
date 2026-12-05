# NEXUS — Stage 7.0: Production Readiness & Reliability Audit

- **Repository**: `D:\Simpson\Antigravity\Nexus` (`simpsonr06/nexus`)
- **Branch**: `main`
- **Audited Commit**: `7b0e6b25cfada53cf71d8106e6bb6b1047a07239`
- **Audit Mode**: Read-only inspection (no source code, migrations, configs, or dependencies modified)

---

## 1. Executive Assessment

NEXUS has achieved a **functional, end-to-end verified engineering prototype** across telemetry ingestion (OpenTelemetry Collector -> ClickHouse & Prometheus), multi-service distributed tracing (`services/distributed/`), a Next.js observability UI (`apps/web/`), and automated alerting, incident lifecycle, SLO error-budget calculation, and evidence-backed investigation (`services/api/`).

However, **NEXUS is NOT ready for production-oriented deployment** in its current state. The platform lacks authentication/authorization, tenant isolation, rate limiting, multi-worker alert evaluation coordination, HTTP client connection pooling/circuit breaking, internal API self-instrumentation, CI/CD pipelines, and containerization for the API and web tiers.

---

## 2. Existing Architecture and Verified Capabilities

- **Modular Monolith Backend (`services/api/`)**: FastAPI (`0.165.2`) + SQLAlchemy 2.x + Alembic (`20261205_0001`–`0003`) backed by PostgreSQL 16 (`postgres:16-alpine`).
- **Telemetry Pipeline (`infrastructure/`)**: `otel/opentelemetry-collector-contrib:0.111.0` receiving OTLP HTTP/gRPC (`4318`/`4317`), exporting traces to ClickHouse (`24.8-alpine`, `72h` TTL) and metrics to Prometheus (`v2.54.1`, `7d` retention).
- **Frontend (`apps/web/`)**: Next.js 15 App Router + TypeScript + Tailwind + TanStack Query + Apache ECharts + React Flow (`@xyflow/react`), verified via Vitest and live Playwright E2E tests.
- **Verified Capabilities**:
  - Real OTLP trace ingestion, W3C `traceparent` propagation across 4 independent services, and ClickHouse persistence.
  - Bounded, parameterized ClickHouse queries (`{param:Type}`) and PromQL windowing (`last_over_time`).
  - Transactional PostgreSQL persistence for `projects`, `deployments`, `incidents`, `incident_events`, `alert_rules`, `alert_events`, and `slo_definitions`.

---

## 3. Security Findings

### SEC-01 — No Authentication, Authorization, or Tenant Isolation
- **Severity**: **Critical**
- **Status**: Confirmed defect
- **Evidence**: All routes in `services/api/app/api/routes/{projects,telemetry,operations,intelligence}.py` lack `Depends(...)` auth guards; `Project.organisation_id` (`services/api/app/database/models/project.py`) is nullable and un-enforced; `modules/identity/` contains only `.gitkeep`.
- **Impact**: Any caller with network reachability can read all telemetry, create/resolve incidents, modify alert rules, and register deployments across all projects.
- **Verification**: Inspect `services/api/app/api/routes/intelligence.py` and `projects.py`; unauthenticated `POST /api/v1/alerts/rules` and `PATCH /api/v1/incidents/{id}` succeed with `201`/`200`.
- **Remediation**: Implement JWT/API-key authentication in `modules/identity`, enforce RBAC dependencies on mutating and read routes, and require `organisation_id` query scoping (or PostgreSQL RLS).

### SEC-02 — No API Rate Limiting or Request-Size Guards
- **Severity**: **High**
- **Status**: Confirmed defect
- **Evidence**: `services/api/app/main.py` registers only `CORSMiddleware` (no rate-limit middleware or per-IP/token throttling).
- **Impact**: Repeated calls to `POST /api/v1/alerts/evaluate` or `GET /api/v1/telemetry/service-map` (which performs a ClickHouse self-join) can exhaust database connections and ClickHouse CPU.
- **Verification**: Inspect `services/api/app/main.py` (`create_app`).
- **Remediation**: Add an in-process token-bucket/sliding-window rate limiter middleware (or reverse-proxy rate limiting) on `/api/v1/alerts/evaluate` and `/api/v1/telemetry/*`.

### SEC-03 — Missing HTTP Security Headers & Broad Local CORS Defaults
- **Severity**: **Medium**
- **Status**: Confirmed defect
- **Evidence**: `apps/web/next.config.ts` defines no `headers()` (`X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`, `Referrer-Policy`); `services/api/app/main.py` does not emit security headers. `services/api/app/core/config.py` defaults `CORS_ORIGINS` to `http://localhost:3001,http://127.0.0.1:3001`.
- **Impact**: Susceptibility to clickjacking or MIME-sniffing if deployed behind a permissive proxy without header injection.
- **Verification**: Inspect `apps/web/next.config.ts` and `services/api/app/main.py`.
- **Remediation**: Configure strict security headers in `next.config.ts` and FastAPI middleware; require explicit `CORS_ORIGINS` in non-development environments.

### SEC-04 — Self-Reported Actor Strings & Unauthenticated Audit Trail
- **Severity**: **Medium**
- **Status**: Confirmed defect
- **Evidence**: `IncidentUpdate.actor` and `IncidentNoteCreate.actor` in `services/api/app/schemas/intelligence.py` accept arbitrary client-supplied strings (default `"engineer"`).
- **Impact**: Audit trail (`incident_events.actor`) can be spoofed by any caller.
- **Verification**: `PATCH /api/v1/incidents/{id}` accepts `{"actor": "any-string", "status": "investigating"}`.
- **Remediation**: Derive `actor` exclusively from the authenticated principal once `modules/identity` is active.

### SEC-05 — Unpinned Dependency Ranges & Missing Vulnerability Scanning
- **Severity**: **Medium**
- **Status**: Architectural risk
- **Evidence**: `services/api/requirements.txt` uses open upper bounds (`fastapi>=0.115.0,<1.0.0`, `sqlalchemy>=2.0.35,<3.0.0`); `apps/web/package.json` uses caret ranges (`^`); `.github/workflows/` has no `pip-audit` or `npm audit` job.
- **Impact**: Non-deterministic builds across environments and undetected CVEs in transitive dependencies.
- **Verification**: Inspect `services/api/requirements.txt` and `.github/workflows/.gitkeep`.
- **Remediation**: Generate exact pinned `requirements.lock` (via `pip freeze` / `uv`) and add CI dependency audit checks.

---

## 4. Reliability Findings

### REL-01 — Process-Local `_EVAL_LOCK` Fails Across Multiple API Workers or Replicas
- **Severity**: **High**
- **Status**: Confirmed architectural defect
- **Evidence**: `services/api/app/services/alert_evaluator.py` (`_EVAL_LOCK = threading.Lock()`) and `services/api/app/main.py` (`_alert_evaluation_loop`).
- **Impact**: Under `uvicorn --workers > 1` or horizontal replicas, each worker runs its own `_alert_evaluation_loop` and holds an independent in-memory `threading.Lock()`. Two workers can evaluate the same breaching `AlertRule` concurrently, observe no active `Incident` yet, and create **duplicate `Incident` and `AlertEvent` rows** for the same breach.
- **Verification**: Code inspection of `alert_evaluator.py` lines 20–45 (`with _EVAL_LOCK:`) and `main.py` lines 55–75.
- **Remediation**: Acquire a PostgreSQL transaction-scoped advisory lock (`SELECT pg_advisory_xact_lock(hashtext(:rule_id))`) or `SELECT ... FOR UPDATE SKIP LOCKED` on `alert_rules` when running on PostgreSQL, and run the evaluator as a single elected leader or dedicated worker process.

### REL-02 — Unpooled Synchronous `httpx.get`/`httpx.post` Inside Sync FastAPI Endpoints
- **Severity**: **High**
- **Status**: Confirmed defect
- **Evidence**: `ClickHouseTelemetryClient._query` and `PrometheusClient._instant_query` in `services/api/app/services/telemetry_client.py` call module-level `httpx.post(...)` / `httpx.get(...)` per query without a persistent `httpx.Client` connection pool, retries, or circuit breaker.
- **Impact**: Every API request opens and tears down new TCP sockets (e.g., `get_pipeline_metrics` performs 7 sequential TCP connections per request), increasing latency and risking ephemeral port exhaustion under load.
- **Verification**: Inspect `telemetry_client.py` lines 55–66 and 355–405.
- **Remediation**: Instantiate shared `httpx.Client` instances with connection pooling (`limits=httpx.Limits(...)`) inside `TelemetryManager` (closed in `lifespan`), add bounded retries on transient connect errors, and add a lightweight circuit breaker when ClickHouse/Prometheus repeatedly fail.

### REL-03 — No Graceful Drain / Timeout on Background Evaluator Shutdown
- **Severity**: **Low**
- **Status**: Architectural risk
- **Evidence**: `services/api/app/main.py` cancels `eval_task` on shutdown; if `asyncio.to_thread(_run_sync_evaluation, ...)` is mid-execution, `asyncio.CancelledError` cancels the awaiter while the worker thread continues until its `httpx` timeout (`5s`) expires.
- **Impact**: Minor delay or DB connection warning during rapid restarts.
- **Verification**: Inspect `services/api/app/main.py` lines 77–86.
- **Remediation**: Pass a `threading.Event` stop signal checked between rule iterations in `_evaluate_all_rules_locked`.

---

## 5. Alerting and SLO Correctness Findings

### ALT-01 — Alert Evaluation Uses `avg`/`quantile(0.95)` Over `otel_traces` Spans Rather Than Root Spans
- **Severity**: **Medium**
- **Status**: Confirmed architectural risk
- **Evidence**: `ClickHouseTelemetryClient.get_service_sli_metrics` (`services/api/app/services/telemetry_client.py`) aggregates across **all spans** for `ServiceName` (`count()`, `countIf(StatusCode IN ...)`), not just `SpanKind = 'SPAN_KIND_SERVER'` / root service entry spans.
- **Impact**: A single failing HTTP request that generates 3 child spans (`fastapi.endpoint`, `db.query`, `HTTP POST`) can inflate or dilute `error_rate` and `sli_percentage` depending on how many internal spans exist per request.
- **Verification**: Inspect `get_service_sli_metrics` SQL in `telemetry_client.py` lines 405–430.
- **Remediation**: Filter SLI/SLO denominators to service-entry spans (`ParentSpanId = '' OR SpanKind IN ('SPAN_KIND_SERVER', 'Server')`) or make span-scope configurable per rule/SLO.

### ALT-02 — Minimum Sample Size Threshold Missing for Alert Rules & SLOs
- **Severity**: **Medium**
- **Status**: Confirmed defect
- **Evidence**: `evaluate_all_rules` (`alert_evaluator.py`) only checks `if total_spans == 0: return "insufficient_data"`. A single failing span (`total_spans == 1, error_spans == 1`) yields `error_rate = 1.0` (`100%`) and triggers a `sev1`/`sev2` incident.
- **Impact**: Alert flapping and false-positive incidents during low-traffic periods.
- **Verification**: Inspect `alert_evaluator.py` lines 75–95.
- **Remediation**: Add `min_samples` (e.g., default `5` or `10`) to `AlertRule` and `SloDefinition` before firing or marking `breached`.

### ALT-03 — Incident Auto-Resolution Does Not Re-Open or Auto-Resolve Incidents on Recovery
- **Severity**: **Low**
- **Status**: Informational / design gap
- **Evidence**: When a breaching rule recovers (`observed < rule.threshold`), `alert_evaluator.py` marks `AlertEvent.status = "resolved"`, but leaves the linked `Incident` in `open` / `investigating` state.
- **Impact**: Intentional for human-owned incident closure, but operators cannot tell from the `Incident` list alone whether the underlying alert is still firing without opening `/incidents/{id}`.
- **Verification**: Inspect `alert_evaluator.py` lines 97–120.
- **Remediation**: Append an `"alert_recovered"` `IncidentEvent` to the timeline when the firing `AlertEvent` auto-resolves, and surface `firing_alerts_count` on `IncidentRead`.

### ALT-04 — ClickHouse `otel_traces` 72h TTL Limits 7-Day / 30-Day SLO Windows
- **Severity**: **Medium**
- **Status**: Confirmed defect
- **Evidence**: `infrastructure/otel/otel-collector-config.yaml` configures `ttl: 72h` on ClickHouse `otel_traces`, while `SloCreate.window_days` (`schemas/intelligence.py`) allows `1–90` days (default `7` days).
- **Impact**: Any SLO with `window_days > 3` silently computes SLIs over only the last 72 hours of retained spans.
- **Verification**: Compare `otel-collector-config.yaml` (`ttl: 72h`) with `SloCreate.window_days` (`default=7, le=90`).
- **Remediation**: Either align `SloCreate.window_days` max to retained data, document the `72h` raw-trace retention limit, or introduce ClickHouse materialized rollups for 30-day SLI counters.

---

## 6. Performance Bottlenecks & Observability Gaps

### PERF-01 — ClickHouse `ServiceName` Self-Join in `get_service_map` and Subquery in `get_incident_evidence`
- **Severity**: **Medium**
- **Status**: Architectural risk
- **Evidence**: `get_service_map` (`telemetry_client.py`) executes an `INNER JOIN` on `otel_traces` (`TraceId` + `ParentSpanId = SpanId`), and `get_incident_evidence` executes a `TraceId IN (SELECT DISTINCT TraceId ...)` subquery.
- **Impact**: At high trace volumes (millions of spans), un-indexed or wide-window self-joins increase ClickHouse memory usage and query latency.
- **Verification**: Inspect `telemetry_client.py` lines 273–315 and 455–485.
- **Remediation**: Keep strict `window_minutes` bounds (already `<= 10080` / `1440`), add `SETTINGS max_execution_time = 5, max_memory_usage = 536870912` on ClickHouse queries, and consider a pre-aggregated materialized view for service edges if volume scales.

### OBS-01 — NEXUS API (`services/api`) Is Not Self-Instrumented with OpenTelemetry or `/metrics`
- **Severity**: **High**
- **Status**: Confirmed defect
- **Evidence**: `services/api/app/main.py` does not configure `TracerProvider`, `FastAPIInstrumentor`, or a `/metrics` endpoint (even though `infrastructure/prometheus/prometheus.yml` originally referenced `nexus-api` in Stage 2, and `opentelemetry-api` is installed). Additionally, logs in `services/api/app/core/logging.py` use plain text format without `trace_id` or `correlation_id`.
- **Impact**: NEXUS cannot monitor its own API latency, error rates, PostgreSQL query durations, or background `_alert_evaluation_loop` execution metrics.
- **Verification**: Inspect `services/api/app/main.py` and `services/api/app/core/logging.py`.
- **Remediation**: Add opt-in OpenTelemetry instrumentation + Prometheus `/metrics` exposure and structured JSON logging with `correlation_id` / `trace_id` to `services/api`.

---

## 7. Resilience Test Analysis (Evaluated Against Codebase)

| Failure Scenario | Expected Behavior | Actual Behavior in Codebase | Gap |
| :--- | :--- | :--- | :--- |
| **PostgreSQL unavailable** | `/ready` returns `503`; API fails cleanly without leaking DSN | **Satisfied** (`DatabaseManager.check_health` returns `"unavailable"` -> `503`); background evaluator catches exceptions & rolls back | Evaluator logs only `type(exc).__name__`, no metric incremented |
| **ClickHouse unavailable** | Telemetry routes return `503`; alert evaluator records `storage_unavailable` | **Satisfied** (`TelemetryStorageUnavailableError` -> `503`; `alert_evaluator.py` records `last_outcome="storage_unavailable"`) | No circuit breaker; repeated slow timeouts (5s) can queue threads |
| **Prometheus unavailable** | `/metrics` returns `503`; `/overview` reports `prometheus_status="unavailable"` | **Satisfied** (`telemetry_client.py`) | Sequential 7-query fanout lacks connection pooling |
| **OTel Collector stops** | Collector `:13133` fails; SDK drops/buffers safely without crashing app | **Satisfied** (Collector `health_check` independent; `BatchSpanProcessor` bounded) | No alert/metric surfaced if Collector `sending_queue` fills |
| **Malformed telemetry** | Collector/API rejects invalid payloads with `400`/`422` | **Satisfied** (OTel Collector + Pydantic validation + parameterized ClickHouse SQL) | None observed |
| **API restarts mid-eval** | No orphan incidents or partial alert events | **Satisfied** (PostgreSQL transaction commits `Incident` + `AlertEvent` + `IncidentEvent` atomically) | `last_evaluated_at` only updates on commit |
| **Concurrent eval calls** | Single incident created; no race | **Partially satisfied** (`_EVAL_LOCK` works for 1 worker) | **Fails** across multiple workers/processes (REL-01) |

---

## 8. Missing Operational Controls

1. **No CI/CD Pipeline**: `.github/workflows/` contains only `.gitkeep` — no automated PR checks for `pytest`, `tsc`, `vitest`, `next build`, or security audits.
2. **No Application Dockerfiles**: `infrastructure/docker/docker-compose.yml` defines databases/collector only; `services/api` and `apps/web` lack production Dockerfiles and non-root container definitions.
3. **No Backup/Restore Runbook**: PostgreSQL (`nexus_pgdata`) and ClickHouse (`nexus_clickhouse_data`) lack documented `pg_dump` / `clickhouse-backup` procedures and tested restore drills.
4. **No Production Secrets Management**: `.env` is appropriate for local dev only; production deployment requires KMS/Vault/Secret Manager injection and rotation runbooks.

---

## 9. Prioritized Remediation Roadmap

1. **P0 (Critical — Security & Multi-Worker Safety)**:
   - Implement authentication & RBAC in `modules/identity` (`SEC-01`, `SEC-04`).
   - Replace process-local `_EVAL_LOCK` with PostgreSQL advisory locks / `FOR UPDATE SKIP LOCKED` (`REL-01`).
2. **P1 (High — Reliability, Abuse Prevention & Self-Observability)**:
   - Pool `httpx.Client` connections and add circuit breaking in `TelemetryManager` (`REL-02`).
   - Add API rate limiting (`SEC-02`) and HTTP security headers (`SEC-03`).
   - Instrument `services/api` with structured JSON logging, `/metrics`, and evaluator telemetry (`OBS-01`).
3. **P2 (Medium — Alerting/SLO Accuracy & Operations)**:
   - Scope SLI/SLO queries to server/entry spans (`ALT-01`), add `min_samples` (`ALT-02`), and align SLO windows with ClickHouse retention (`ALT-04`).
   - Add ClickHouse query execution/memory limits (`PERF-01`).
   - Add GitHub Actions CI workflow (`.github/workflows/ci.yml`), pinned lockfiles (`SEC-05`), and backup/restore runbooks.

---

## 10. Explicit Production-Readiness Verdict

**VERDICT: NOT PRODUCTION-READY (Development / Staging-Prototype Grade)**

NEXUS demonstrates **authentic, verified end-to-end observability** (real OTLP ingestion, ClickHouse trace persistence, multi-service W3C propagation, Prometheus metrics, automated alerting, and evidence-backed incident investigation). However, deploying it to a production or multi-user environment without addressing **P0** (`SEC-01` auth/RBAC, `REL-01` distributed evaluator locking) and **P1** (`REL-02` pooled HTTP clients, `SEC-02` rate limiting, `OBS-01` self-instrumentation, CI/CD) would expose sensitive operational data and risk duplicate incidents and resource exhaustion under load.

