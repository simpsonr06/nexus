# NEXUS — Stage 7.9 Security & Edge Deployment Evidence Report

## 1. Container Hardening & Trivy Results (M1–M3)
All base images are pinned to immutable SHA256 digests and patched during image build (`apt-get upgrade -y` / `apk upgrade --no-cache`):
- **`nexus-api`** (`python:3.13.5-slim-bookworm@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419`, `404MB`, UID `10001`):
  - Before: `70` findings (`61` HIGH, `9` CRITICAL)
  - After: **`24` findings (`22` HIGH, `2` CRITICAL)** — **`0` fixable CVEs** (all `46` fixable Debian 12 CVEs resolved; remaining `24` are upstream `affected` / `fix_deferred` with no Debian patch available, e.g., `libsqlite3-0` `CVE-2025-7458` [unreachable: NEXUS uses PostgreSQL], `ncurses` `CVE-2025-69720` [unreachable: no TUI]).
- **`nexus-web`** (`node:22.14.0-alpine@sha256:9bef0ef1e268f60627da9ba7d7605e8831d5b56ad07487d24d1aa386336d1944`, `301MB`, UID `10001`):
  - Before: `27` findings (`25` HIGH, `2` CRITICAL)
  - After: **`0` findings (`0` HIGH, `0` CRITICAL)**
- **`nexus-distributed`** (`python:3.13.5-slim-bookworm@sha256:4c2cf991...`, `403MB`, UID `10001`):
  - **`24` findings (`22` HIGH, `2` CRITICAL)** — **`0` fixable CVEs**
- **`nginx-edge`** (`nginx:1.27.4-alpine@sha256:4ff102c5d78d254a6f0da062b3cf39eaf07f01eec0927fd21e219d0af8bc0591`, `96.4MB`):
  - **`0` findings (`0` HIGH, `0` CRITICAL)**

## 2. TLS Edge Proxy & Multi-Worker Verification (M4 & M5)
Verified on `ubuntu-latest` (Run `47696424737`):
- **Host Port Isolation (`compose-ps.txt`)**: Only `127.0.0.1:8080->80/tcp` and `127.0.0.1:8443->443/tcp` (`nginx-edge`) published; `nexus-api`, `nexus-web`, `postgres`, `clickhouse`, `prometheus`, and `otel-collector` expose zero host ports.
- **HTTP → HTTPS Redirect**: `http://127.0.0.1:8080/health` returned `301` → `https://...`.
- **TLS & Security Headers**: `https://127.0.0.1:8443/health` returned `200` with `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `X-Correlation-ID` (propagated from Nginx `$request_id`).
- **Edge Rate Limiting**: `location ^~ /api/v1/auth/` (`10r/m`, `burst=10`) returned `429` during a 25-request burst against `/api/v1/auth/login`.
- **Multi-Worker API (`uvicorn --workers 2`)**: 12 concurrent authenticated `/api/v1/platform/health` requests succeeded (`200`); `alert_evaluator`, `sli_aggregator`, and `refresh_tokens` share PostgreSQL state across workers. Remaining process-local limitation: `MetricsRegistry` counters are per-worker.

## 3. Mature PostgreSQL & ClickHouse Recovery Drills (M6)
Verified on `ubuntu-latest` (Run `47696424737`):
- **PostgreSQL 16 (full Alembic schema `20261206_0005` + seeded control-plane rows)**:
  - `pg_dump`: `122 ms`, `14,629 bytes`, `sha256sum` verified
  - `psql` restore into isolated `pg_dst`: `115 ms`, `alembic_version=20261206_0005`, `slo_rows=1`
- **ClickHouse 24.8 (`MergeTree` + `TTL toDate(Timestamp) + toIntervalDay(3)` + `Native` format)**:
  - `SHOW CREATE TABLE` + `FORMAT Native` export: `152 ms`, `371 bytes`, `sha256sum` verified
  - Restore into isolated `ch_dst`: `155 ms`, `restored_rows=2`, `ttl_preserved=1`

## 4. GitHub Actions Verification URLs (`63983cbf9d27aaec0270af1f02f1771e0ab9c3c0`)
- **NEXUS CI**: https://github.com/simpsonr06/nexus/actions/runs/47696424581 (**PASSED**)
- **NEXUS Security & Supply Chain**: https://github.com/simpsonr06/nexus/actions/runs/47696424615 (**PASSED**)
- **NEXUS Linux Runtime & DR Verification**: https://github.com/simpsonr06/nexus/actions/runs/47696424737 (**PASSED**)
