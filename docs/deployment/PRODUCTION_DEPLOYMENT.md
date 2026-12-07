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
  - **Frontend (`apps/web/package-lock.json`)**: `echarts` upgraded to `^6.1.0` and `next` upgraded to `^16.5.0`; `npm audit --omit=dev` reports **0 production vulnerabilities**. Dev-only `vitest` (`2.1.9`) advisories remain in `devDependencies` (not shipped in the Next.js standalone runtime image).
- **Container OS Packages (Trivy)**: Hardened digest-pinned images (`47696424737`) report **`0` HIGH/CRITICAL** in `nexus-web` and `nginx-edge`, and **`0` fixable** HIGH/CRITICAL in `nexus-api` / `nexus-distributed` (`24` upstream `affected`/`fix_deferred` Debian 12 findings remain with no patch available; `libsqlite3-0` and `ncurses` are unreachable in PostgreSQL-backed API runtime).
- **TLS Edge (`infrastructure/nginx/nginx.conf`)**: `nginx-edge` terminates TLS 1.2/1.3, redirects HTTP (`80`) → HTTPS (`443`), enforces `client_max_body_size 1m`, `limit_req` (`10r/m` on `/api/v1/auth/`, `30r/s` on `/api/`), and injects `X-Request-ID` / `X-Forwarded-*` headers. Generate staging certs with `bash scripts/generate_local_tls.sh` (never commit `infrastructure/certs/`); mount production CA-signed certs via `NEXUS_TLS_CERT_DIR`.

## 3. Reproducible Linux Verification Script
Run `bash scripts/verify_linux_deployment.sh` on any Linux host with Docker Engine & Compose v2 to validate image builds, non-root UIDs (`10001`), optional Trivy scans, clean `alembic upgrade head`, health/readiness endpoints, and isolated PostgreSQL/ClickHouse backup & restore.

## 4. Recommended Reverse Proxy & TLS (Not Tested Locally)
Place Nginx or Caddy in front of `127.0.0.1:3001` (UI) and `127.0.0.1:8000` (API) with TLS 1.2+/1.3 termination, HSTS headers, and edge rate limiting.

## Production Certificate Lifecycle (M4)

1. **Provisioning**:
   - **Staging**: `bash scripts/generate_local_tls.sh infrastructure/certs` generates self-signed certificates (`tls.crt`, `tls.key`). Never commit `infrastructure/certs/` to Git.
   - **Production**: Provision CA-signed certificates (e.g., Let's Encrypt via Certbot ACME HTTP-01/DNS-01 or cloud-managed ACM/Vault PKI) and mount them into `nginx-edge` at `/etc/nginx/certs/tls.crt` and `/etc/nginx/certs/tls.key` (read-only).
2. **Private Key Permissions**:
   - Store `tls.key` on the host with `chmod 600` (`root:root` or dedicated cert owner) and never expose it inside application containers (`nexus-api`, `nexus-web`).
3. **Zero-Downtime Renewal & Reload**:
   - Validate configuration before reloading: `docker compose -f infrastructure/docker/docker-compose.prod.yml exec -T nginx-edge nginx -t`
   - Reload Nginx gracefully without dropping active connections: `docker compose -f infrastructure/docker/docker-compose.prod.yml exec -T nginx-edge nginx -s reload`
4. **Expiration Monitoring & Renewal Failure Recovery**:
   - Monitor certificate expiry (`openssl x509 -in tls.crt -noout -enddate`) and alert when remaining validity is `< 30 days` (warning) and `< 7 days` (critical).
   - If automated renewal fails, inspect ACME/Certbot logs, keep the existing valid certificate active while resolving DNS/firewall/challenge issues, and re-run `nginx -t && nginx -s reload` once renewed.
