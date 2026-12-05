# Contributing to NEXUS

Thank you for contributing to NEXUS. Please follow these engineering practices to keep the codebase clean, secure, and maintainable.

## Core Principles

1. **Respect Module Boundaries**: Domain logic lives in `modules/<domain>/`. Modules must communicate through explicit public interfaces rather than reaching into another module's internal models or database tables.
2. **Keep Metadata and Telemetry Separate**: Transactional state belongs in PostgreSQL; high-volume traces, logs, and events belong in ClickHouse; time-series metrics belong in Prometheus.
3. **No Speculative Complexity**: Do not split modules into microservices, introduce message brokers (e.g., Kafka), or add Redis unless an explicit requirement and ADR justify it.
4. **Never Commit Secrets**: All credentials, tokens, and environment-specific values must come from `.env` (gitignored) or a secret manager, never hardcoded.

## Branching & Commit Workflow

- Default branch: `main` (always keep `main` deployable and green).
- Feature branches: `feat/<short-description>`, `fix/<short-description>`, `docs/<short-description>`, `chore/<short-description>`.
- Use Conventional Commits:
  - `feat(telemetry): add OTLP span batching validation`
  - `fix(alerting): prevent duplicate alert firing on flap`
  - `docs(adr): document telemetry storage separation`

## Code Quality & Review Checklist

- Read [Engineering Standards](docs/architecture/engineering-standards.md) before writing code.
- Include unit tests (`tests/unit/`) for new domain logic and integration tests (`tests/integration/`) for storage/API boundaries.
- Update relevant docs or ADRs when introducing architectural or contract changes.
- Verify `git status` and `git diff` before committing to ensure no `.env`, local caches, or build artifacts are staged.

