# NEXUS Engineering Standards

These standards apply across all code, configuration, infrastructure, and documentation in the NEXUS repository.

---

## 1. Code Quality & Design

- **Module Encapsulation**: Each directory under `modules/` owns its domain models, schemas, and business logic. Cross-module calls must go through the target module's public service/interface layer—never import internal ORM models or query another module's tables directly.
- **Explicit Typing**:
  - **Python (`services/api`, `modules/`)**: Full type annotations on all public functions, methods, and Pydantic schemas. Use `from __future__ import annotations` where helpful.
  - **TypeScript (`apps/web`)**: Strict mode enabled (`strict: true`). Avoid `any`; model API responses and domain types explicitly.
- **Small, Single-Purpose Units**: Keep functions focused, with shallow nesting and early returns. Avoid duplicating validation, serialization, or query-building logic across modules.
- **Error Handling**: Fail loudly with structured, domain-specific errors at module boundaries. Map domain errors to consistent HTTP status codes and problem details in `services/api`. Never swallow exceptions silently.
- **Formatting & Line Endings**: Enforced via `.editorconfig` (UTF-8, LF line endings, 4 spaces for Python/Markdown/configs, 2 spaces for TS/JS/JSON/YAML).

## 2. Naming Conventions

| Context | Convention | Example |
| :--- | :--- | :--- |
| Python packages, modules, functions, variables | `snake_case` | `modules/service_graph/edge_builder.py` |
| Python classes & Pydantic models | `PascalCase` | `IncidentTimelineEvent` |
| Constants & environment variables | `UPPER_SNAKE_CASE` | `NEXUS_API_PORT`, `DEFAULT_RETENTION_DAYS` |
| TypeScript/React components | `PascalCase` | `ServiceGraphCanvas.tsx` |
| TypeScript utilities & hooks | `camelCase` | `useIncidentStream.ts` |
| Database tables & columns (PostgreSQL / ClickHouse) | `snake_case` (plural tables) | `alert_rules`, `created_at` |
| ADRs | `ADR-NNN-kebab-case.md` | `ADR-001-modular-monolith.md` |
| API routes | Lowercase plural nouns, versioned | `/api/v1/projects/{project_id}/incidents` |

## 3. Security Standards

- **Zero Secrets in Git**: Never commit `.env` files, API keys, private keys (`*.pem`, `*.key`), or production credentials. Use `.env.example` with safe placeholder values only.
- **Least Privilege**: Separate database roles/credentials for migrations vs. runtime where applicable, and scope project ingestion tokens to specific projects/environments.
- **Input Validation**: Validate all external inputs (HTTP payloads, query params, OTLP metadata) at the boundary using Pydantic (backend) and Zod/TypeScript schemas (frontend).
- **Parameterized Queries Only**: Never interpolate user-supplied strings into SQL (PostgreSQL or ClickHouse). Always use bound parameters.
- **Dependency Hygiene**: Pin or lock dependencies reproducibly (`package-lock.json`, Python lock/constraints). Avoid speculative packages.

## 4. Testing Standards

Tests are organized by scope under `tests/`:

- **`tests/unit/`**: Fast, deterministic tests with no network or database dependencies. Mock external clients and storage adapters at module boundaries.
- **`tests/integration/`**: Verify module interactions with real PostgreSQL, ClickHouse, or Prometheus instances (via Docker Compose).
- **`tests/e2e/`**: End-to-end verification of ingestion (OTLP -> Collector -> ClickHouse/Prometheus) and API/UI workflows.
- **`tests/load/`**: Repeatable throughput and latency benchmarks for telemetry ingestion and analytical queries.

**Rule**: Never report a test or check as passing unless it was actually executed after the latest edit.

## 5. Configuration Standards

- Follow **12-Factor App** configuration: all runtime settings are injected via environment variables and validated at startup using typed settings (e.g., `pydantic-settings`).
- Every new environment variable must be documented in `.env.example` with a sensible local default or clear placeholder.
- Infrastructure configs (`infrastructure/otel/`, `infrastructure/prometheus/`, `infrastructure/clickhouse/`) must be declarative, version-controlled, and mounted read-only where possible in Docker Compose.

