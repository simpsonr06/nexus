# ADR-001: Modular Monolith as Initial Backend Architecture

- **Status**: Accepted
- **Date**: 2026-12-05
- **Decision Makers**: NEXUS Engineering Architecture

## Context

NEXUS spans nine distinct functional domains: `identity`, `projects`, `telemetry`, `observability`, `service_graph`, `deployments`, `alerting`, `incidents`, and `diagnosis`.

Splitting each domain into an independent microservice at project inception introduces severe operational and development overhead:
- Nine separate deployment units, CI pipelines, and container builds.
- Distributed tracing/debugging overhead before the core platform is even functional.
- Network serialization, eventual consistency, and schema-versioning friction across rapidly evolving domain boundaries.
- High local memory and disk footprint on developer machines.

At the same time, an unstructured monolith would couple business logic tightly and make future scaling or extraction painful.

## Decision

We will build NEXUS initially as a **Modular Monolith**:

1. A single FastAPI application (`services/api`) serves as the HTTP/API runtime and dependency-injection root.
2. Each domain lives in its own package under `modules/<domain>/` with explicit public interfaces (services, DTOs/schemas) and private internals (repositories, internal helpers).
3. Cross-module communication happens in-process through public module interfaces—never via direct cross-module database table joins or internal imports.
4. No independent microservices will be created for individual modules unless concrete throughput, isolation, or team-scaling bottlenecks justify extraction in a future ADR.

## Consequences

### Positive
- **Fast iteration**: Refactoring across module boundaries is a single-repo, type-checked change.
- **Simple local development**: One API process + core datastores in Docker Compose, keeping CPU, RAM, and disk usage low.
- **Transactional consistency**: Operations spanning `projects`, `deployments`, and `incidents` can share PostgreSQL transactions when needed.
- **Clean extraction path**: Well-defined module interfaces allow extracting a hot path (e.g., `telemetry` ingestion) into a standalone worker/service later with minimal rewrite.

### Negative / Mitigations
- **Discipline required**: Developers could bypass module boundaries with direct imports. Mitigated by code review, linting/import-boundary rules, and [Engineering Standards](../architecture/engineering-standards.md).
- **Shared failure domain**: A memory leak or unhandled crash in one module affects the API process. Mitigated by strict async I/O hygiene, bounded queries, and health checks.

