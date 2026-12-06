# NEXUS — Stage 7.8 Verification & Evidence Report

## 1. GitHub Actions Verification Runs (`ubuntu-latest`)
- **Commit Verified**: `9aa23fc34140253a6697f8dcacce5c647d667f1f`
- **NEXUS CI**: https://github.com/simpsonr06/nexus/actions/runs/47692052390 (**PASSED**)
  - `Backend & Distributed Tests` (`28s`): `43` tests passed
  - `Clean PostgreSQL Migration Validation` (`39s`): `postgres:16-alpine`, `alembic upgrade head` run twice idempotently
  - `Frontend Typecheck, Tests & Build` (`1m3s`): `tsc --noEmit`, `vitest run`, `next build` (`Next.js 16.5.0`)
  - `Docker Compose & Syntax Validation` (`5s`)
- **NEXUS Security & Supply Chain**: https://github.com/simpsonr06/nexus/actions/runs/47692052399 (**PASSED**)
  - `Secret & Hygiene Check`: `0` hits
  - `Python Dependency Audit & SBOM`: `0` vulnerabilities (`pip-audit` on `requirements.lock` & `requirements-dev.lock`), CycloneDX SBOM uploaded
  - `Frontend npm Audit & SBOM`: `npm audit --omit=dev --audit-level=high` **PASSED (`0` production vulnerabilities)**; full `npm audit --json` and CycloneDX SBOM uploaded
- **NEXUS Linux Runtime & DR Verification**: https://github.com/simpsonr06/nexus/actions/runs/47692052406 (**PASSED**)
  - `Linux Production Compose Runtime & Trivy Scan` (`2m37s`)
  - `Isolated PostgreSQL & ClickHouse Backup/Restore Drills` (`23s`)

## 2. Frontend Vulnerability Remediation (M1)
- **Upgrades Applied**:
  - `echarts`: `5.6.0` → `^6.1.0` (patched `GHSA-fgmj-fm8m-jvvx`, moderate XSS)
  - `next`: `15.5.29` → `^16.5.0` (patched bundled `postcss` advisories `GHSA-6g55-p6wh-862q`, `GHSA-r28c-9q8g-f849`, `GHSA-qx2v-qp2m-jg93`, `GHSA-fxqj-rqcc-2cmp`)
- **Post-Upgrade Audit**:
  - `npm audit --omit=dev`: **`0` vulnerabilities**
  - Dev-only `vitest` (`2.1.9`) advisories remain in `devDependencies` (not shipped in `apps/web` standalone runtime image).

## 3. Linux Docker Build, Runtime & Trivy Findings (M2)
- **Built Images & Non-Root UIDs**:
  - `nexus_ci_prod-nexus-api`: `321MB`, UID `10001` (`nexus`)
  - `nexus_ci_prod-nexus-web`: `290MB`, UID `10001` (`nextjs`)
  - `nexus-distributed:ci`: `320MB`, UID `10001` (`nexus`)
- **Host Port Exposure (`compose-ps.txt`)**: Only `127.0.0.1:8000->8000/tcp` (`nexus-api`) and `127.0.0.1:3001->3001/tcp` (`nexus-web`) published; `postgres`, `clickhouse`, `prometheus`, and `otel-collector` expose zero host ports.
- **End-to-End Runtime Smoke Checks**:
  - Clean `alembic upgrade head` on `postgres:16-alpine` (`20261206_0005 (head)`).
  - `/health`, `/ready`, and frontend `http://127.0.0.1:3001/` returned `200`.
  - Admin bootstrap + viewer RBAC (`viewer` received `403` on `/metrics`).
  - Alert rule creation/evaluation, SLO creation/status, `/api/v1/platform/health` (`postgres`, `clickhouse`, `prometheus`, `otel_collector` all `healthy`), and self-telemetry traces persisted in ClickHouse.
  - `nexus-api` container restart preserved PostgreSQL users/SLOs; graceful `SIGTERM` (`stop -t 10`) completed cleanly.
- **Trivy OS-Package Scan Findings (`--severity HIGH,CRITICAL`)**:
  - `nexus-api` (`debian 12.11`): `70` OS-package findings (`61` HIGH, `9` CRITICAL, e.g., `libgnutls30`, `libsqlite3-0`, `apt`, `libpam0g`, `libpcre2-8-0`, `util-linux`, `ncurses`). `0` Python application CVEs.
  - `nexus-web` (`alpine 3.21.3`): `27` OS-package findings (`25` HIGH, `2` CRITICAL in `openssl`/`libcrypto3`/`libssl3`, `musl`, `busybox`). `0` production npm CVEs.

## 4. Backup & Restore Drill Evidence (M3 & M4)
- **PostgreSQL (`postgres:16-alpine`)**:
  - Backup (`pg_dump --no-owner --no-acl`): `139 ms`, `1,392 bytes`
  - Restore (`psql` into isolated `pg_dst` `nexus_restored`): `73 ms`, `3/3` rows verified
- **ClickHouse (`clickhouse/clickhouse-server:24.8-alpine`)**:
  - Export (`SELECT * FROM otel_traces_dr FORMAT JSONEachRow`): `509 bytes` (sub-second; raw runner clock step logged `-302 ms`)
  - Restore (`INSERT INTO otel_traces_dr FORMAT JSONEachRow` into isolated `ch_dst`): `184 ms`, `2/2` rows verified
  - *Limitation*: `JSONEachRow` export/import was tested on a 2-row synthetic table; multi-GB production datasets should use ClickHouse native `BACKUP TABLE ... TO Disk(...)` or `S3(...)` with incremental parts.

## 5. Remaining Risks & Production Blockers
1. **Base Image OS CVEs**: Trivy reported `9` CRITICAL / `61` HIGH Debian 12 OS packages in `nexus-api` and `2` CRITICAL / `25` HIGH Alpine 3.21.3 OS packages in `nexus-web` (base image updates / `apt-get upgrade` / `apk upgrade` needed before internet-facing production).
2. **Reverse Proxy & TLS**: No TLS termination proxy (Nginx/Caddy/ALB) is deployed in front of `127.0.0.1:3001` / `127.0.0.1:8000` yet.
3. **Multi-Worker Rate Limiting & Metrics**: `SlidingWindowRateLimiter` and `MetricsRegistry` are process-local per Uvicorn worker (`--workers 2`).
