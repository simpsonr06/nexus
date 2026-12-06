# NEXUS — Production Deployment Guide

## 1. Architecture Overview
NEXUS deploys as a containerized modular monolith on Linux using `infrastructure/docker/docker-compose.prod.yml`:
- `nexus-api`: FastAPI + Uvicorn (`2` workers, non-root `nexus` UID `10001`, `python:3.13.5-slim-bookworm`)
- `nexus-web`: Next.js standalone server (non-root `nextjs` UID `10001`, `node:22.14.0-alpine`)
- `postgres`: `postgres:16-alpine` (internal network only, `512m` limit, `1.0` CPU)
- `clickhouse`: `clickhouse/clickhouse-server:24.8-alpine` (internal network only, `1024m` limit, `1.5` CPU, 72h raw span TTL)
- `prometheus`: `prom/prometheus:v2.54.1` (internal network only, 15d retention)
- `otel-collector`: `otel/opentelemetry-collector-contrib:0.111.0` (internal network only)

## 2. Security & Network Controls
- **No public database or telemetry ports**: `postgres`, `clickhouse`, `prometheus`, and `otel-collector` expose no host ports in `docker-compose.prod.yml`; only `nexus-api` (`127.0.0.1:8000`) and `nexus-web` (`127.0.0.1:3001`) bind loopback host ports for reverse-proxy termination (Nginx/Caddy/ALB with TLS).
- **Mandatory environment variables** (fail closed if missing):
  - `POSTGRES_PASSWORD`
  - `CLICKHOUSE_PASSWORD`
  - `NEXUS_JWT_SECRET` (minimum 32 random characters; `NEXUS_ENV=production` enforces `require_jwt_secret()`)
  - `CORS_ORIGINS` (comma-separated allowed HTTPS origins)
  - `NEXT_PUBLIC_API_BASE_URL` (build-time arg for `nexus-web`)

## 3. Verified Deployment Commands (Linux)
```bash
# 1. Validate Compose configuration
docker compose -f infrastructure/docker/docker-compose.prod.yml config -q

# 2. Build production images
docker compose -f infrastructure/docker/docker-compose.prod.yml build

# 3. Start infrastructure & run forward Alembic migrations before traffic
docker compose -f infrastructure/docker/docker-compose.prod.yml up -d postgres clickhouse prometheus otel-collector
docker compose -f infrastructure/docker/docker-compose.prod.yml run --rm nexus-api alembic upgrade head

# 4. Start API and frontend
docker compose -f infrastructure/docker/docker-compose.prod.yml up -d nexus-api nexus-web

# 5. Verify health and readiness
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/ready
curl -fsS http://127.0.0.1:3001/ >/dev/null
```

## 4. Recommended Reverse Proxy & TLS (Not Tested Locally)
Place Nginx or Caddy in front of `127.0.0.1:3001` (UI) and `127.0.0.1:8000` (API) with TLS 1.2+/1.3 termination and HSTS headers.
