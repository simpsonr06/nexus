# NEXUS — Production Deployment Guide

## 1. Architecture Overview
NEXUS deploys as a containerized modular monolith on Linux using `infrastructure/docker/docker-compose.prod.yml`:
- `nexus-api`: FastAPI + Uvicorn (`2` workers, non-root `nexus` UID `10001`, `python:3.13.5-slim-bookworm`)
- `nexus-web`: Next.js standalone server (non-root `nextjs` UID `10001`, `node:22.14.0-alpine`)
- `postgres`: `postgres:16-alpine` (internal network only, `512m` limit, `1.0` CPU)
- `clickhouse`: `clickhouse/clickhouse-server:24.8-alpine` (internal network only, `1024m` limit, `1.5` CPU, 72h raw span TTL)
- `prometheus`: `prom/prometheus:v2.54.1` (internal network only, 15d retention)
- `otel-collector`: `otel/opentelemetry-collector-contrib:0.111.0` (internal network only)

## 2. Security Review & Network Controls (Stage 7.7)
- **No public database or telemetry ports**: `postgres`, `clickhouse`, `prometheus`, and `otel-collector` expose no host ports in `docker-compose.prod.yml`; only `nexus-api` (`127.0.0.1:8000`) and `nexus-web` (`127.0.0.1:3001`) bind loopback host ports for reverse-proxy TLS termination.
- **Mandatory environment variables** (fail closed if missing): `POSTGRES_PASSWORD`, `CLICKHOUSE_PASSWORD`, `NEXUS_JWT_SECRET` (min 32 chars), `CORS_ORIGINS`, `NEXT_PUBLIC_API_BASE_URL`.
- **First-admin bootstrap**: Only the very first registered user via `POST /api/v1/auth/register` receives `admin`; subsequent registrations receive `viewer` (409 on duplicate email). Run bootstrap immediately after initial deployment.
- **Multi-worker caveats**:
  - `SlidingWindowRateLimiter` and `MetricsRegistry` are process-local per Uvicorn worker (`--workers 2`); horizontal/multi-worker deployments should enforce edge rate-limiting at the reverse proxy (Nginx/Caddy/ALB) and aggregate `/metrics` per worker or via OTel Collector if exact global counters are required.
- **Dependency & CVE Status**:
  - **Python (`services/api/requirements.lock` & `requirements-dev.lock`)**: `pytest` upgraded `8.4.2 -> 9.2.0` to patch `CVE-2025-71176` (`GHSA-6w46-j5rx-g56g`); `pytest` is excluded from `requirements.lock` (production image). `pip-audit` reports **0 known vulnerabilities** on both lockfiles.
  - **Frontend (`apps/web/package-lock.json`)**: `npm audit` reports 9 advisories (`2` critical, `2` high, `5` moderate):
    - *Dev-only* (`vitest`, `vite`, `vite-node`, `esbuild`, `@vitest/mocker`, `tinypool`): never included in the Next.js standalone production image (`apps/web/Dockerfile` copies only `.next/standalone` and `.next/static`).
    - *Prod transitive/direct*: `echarts < 6.1.0` (moderate XSS `GHSA-fgmj-fm8m-jvvx`, requires major upgrade `6.1.0`; chart data comes strictly from typed JSON telemetry APIs, not untrusted HTML) and `next` -> `postcss < 8.5.10` (high `GHSA-6g55-p6wh-862q`, requires major upgrade `next@16.5.0`; CSS is compiled statically at build time, never user-supplied). Accepted with documented mitigations until scheduled major-version upgrade.

## 3. Reproducible Linux Verification Script
Run `bash scripts/verify_linux_deployment.sh` on any Linux host with Docker Engine & Compose v2 to validate image builds, non-root UIDs (`10001`), optional Trivy scans, clean `alembic upgrade head`, health/readiness endpoints, and isolated PostgreSQL/ClickHouse backup & restore.

## 4. Recommended Reverse Proxy & TLS (Not Tested Locally)
Place Nginx or Caddy in front of `127.0.0.1:3001` (UI) and `127.0.0.1:8000` (API) with TLS 1.2+/1.3 termination, HSTS headers, and edge rate limiting.
