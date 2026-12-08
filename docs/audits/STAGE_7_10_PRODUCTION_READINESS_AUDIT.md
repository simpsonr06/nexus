# NEXUS — Stage 7.10: Independent Production Readiness Audit & Operational Validation

**Repository**: `https://github.com/simpsonr06/nexus`  
**Branch**: `main`  
**Audit Baseline Commit**: `8c063d2030b92946e5393723fc864d35199bd12d`  
**Remediation & Validation Commit**: `a45785e`  
**Final Verdict**: **STAGING-READY** (Approved for controlled production cutover only after completing external cutover checklist items in Section 12)

---

## 1. Executive Summary

This audit evaluates NEXUS across application security, container supply chain, multi-worker correctness, edge rate limiting, TLS certificate lifecycle, operational reliability, and disaster recovery maturity following Stages 7.0–7.9.

During the audit, **four concrete reliability/security defects** were confirmed and remediated on `main` (`e78f923`, `a45785e`):
1. **First-admin bootstrap race condition** in `POST /api/v1/auth/register` (`services/api/app/api/routes/auth.py`).
2. **Refresh-token rotation race condition** in `POST /api/v1/auth/refresh` (`services/api/app/api/routes/auth.py`).
3. **Process-local `MetricsRegistry` under multi-worker Uvicorn (`--workers 2`)**, which caused incomplete counter aggregation and inconsistent `/api/v1/platform/health` and `/metrics` totals (`services/api/app/core/observability.py`).
4. **Overly broad Nginx `/api/v1/auth/` rate limit (`10r/m`) and untrusted `X-Forwarded-For` append behavior** (`infrastructure/nginx/nginx.conf`), which risked throttling `/api/v1/auth/me` and `/api/v1/auth/refresh` for normal users.

All remediations were verified via local unit tests (`44 passed`) and live `ubuntu-latest` GitHub Actions Linux runtime, security, and DR drills.

---

## 2. Architecture Assessment

NEXUS operates as a modular monolith (`nexus-api` FastAPI + `nexus-web` Next.js) behind an Nginx TLS edge proxy (`nginx-edge`), backed by PostgreSQL 16 (control plane, Alembic schema `20261206_0005`), ClickHouse 24.8 (OTel telemetry with `72h` TTL), OpenTelemetry Collector (`0.111.0`), and Prometheus (`v2.54.1`).

| ID | Severity | Finding | Evidence | Impact | Remediation | Verification | Status |
|---|---|---|---|---|---|---|---|
| ARCH-01 | **Medium** | `MetricsRegistry` was process-local across `--workers 2` | `services/api/app/core/observability.py` | `/metrics` and `/api/v1/platform/health` under-reported traffic by ~50% | Added atomic per-PID shard aggregation (`NEXUS_METRICS_DIR=/tmp/nexus-metrics`) | Unit test + live `--workers 2` check (`61` aggregated requests) | **Resolved** |
| ARCH-02 | **Low** | `BackgroundTaskTracker` remains process-local per worker | `services/api/app/core/observability.py:214` | `background_tasks` field in `/api/v1/platform/health` reflects the responding worker | Documented; alert/SLI correctness is unaffected (PostgreSQL-backed) | Code inspection | **Accepted** |
| ARCH-03 | **Low** | Both Uvicorn workers run `_alert_evaluation_loop` every 30s | `services/api/app/main.py:167` | Redundant ClickHouse queries; serialized safely via `pg_advisory_xact_lock` | Accepted for 2 workers; move to dedicated worker if scaling replicas | Code inspection + `test_reliability.py` | **Accepted** |
| ARCH-04 | **Informational** | `DatabaseManager` pool (`pool_size=10, max_overflow=20`) per worker | `services/api/app/database/session.py:53` | Up to 60 connections for 2 workers (within Postgres default 100) | Tune `max_connections` if scaling beyond 3 workers | Code inspection | **Accepted** |

---

## 3. Security Assessment

| ID | Severity | Finding | Evidence | Impact | Remediation | Verification | Status |
|---|---|---|---|---|---|---|---|
| SEC-01 | **High** | Concurrent `/api/v1/auth/refresh` lacked row locking | `services/api/app/api/routes/auth.py:164` | Two simultaneous refresh calls could both issue new tokens before revocation | Added `.with_for_update()` on `RefreshToken` lookup | Code inspection + `test_security.py` | **Resolved** |
| SEC-02 | **Medium** | Concurrent `/api/v1/auth/register` could bootstrap two `admin` users | `services/api/app/api/routes/auth.py:88` | Race window on empty `users` table | Added `pg_advisory_xact_lock(hashtext('nexus:bootstrap_first_admin'))` | Code inspection + `test_security.py` | **Resolved** |
| SEC-03 | **Medium** | `nginx-edge` rate-limited all `/api/v1/auth/*` at `10r/m` and appended untrusted `X-Forwarded-For` | `infrastructure/nginx/nginx.conf:48` | Legitimate `/auth/me` or `/auth/refresh` calls could hit `429`; spoofed XFF appended | Narrowed `10r/m` to `^/api/v1/auth/(login\|register)$`; set `X-Forwarded-For $remote_addr` | Live CI test: `15/15` `/auth/me` `200`; `17/25` spoofed XFF `/auth/login` `429` | **Resolved** |
| SEC-04 | **Low** | Public `/api/v1/auth/register` remains enabled in `production` (assigns `viewer`) | `services/api/app/api/routes/auth.py:70` | Any user who can reach the private/edge endpoint can self-register as `viewer` | Add `ALLOW_PUBLIC_REGISTRATION` toggle or network ACL before public exposure | Code inspection | **Open (Cutover Gate)** |
| SEC-05 | **Low** | `/docs`, `/redoc`, `/openapi.json` enabled in `production` on `nexus-api` | `services/api/app/main.py:208` | Internal API schema exposed on internal Docker network (not routed by Nginx `/`) | Disable docs when `NEXUS_ENV=production` | Code inspection | **Open (Low Risk)** |
| SEC-06 | **Informational** | `SlidingWindowRateLimiter` in-memory buckets never evict stale IP keys | `services/api/app/core/rate_limit.py:20` | Minor memory growth if exposed directly without Nginx | Mitigated because `nginx-edge` is the sole ingress | Code inspection | **Accepted** |

---

## 4. Container Vulnerability Register (M1)

Trivy `0.58.2` (`--severity HIGH,CRITICAL`) scans on `ubuntu-latest`:
- **`nexus-web`** (`node:22.14.0-alpine`, `301MB`, UID `10001`): **`0` HIGH, `0` CRITICAL**.
- **`nginx-edge`** (`nginx:1.27.4-alpine`, `96.4MB`): **`0` HIGH, `0` CRITICAL**.
- **`nexus-api`** (`python:3.13.5-slim-bookworm`, `404MB`, UID `10001`) & **`nexus-distributed`** (`403MB`, UID `10001`): **`24` findings (`22` HIGH, `2` CRITICAL)** — **`0` fixable CVEs** (`apt-get upgrade -y` applied).

### Vulnerability Exception Register (Debian 12 `bookworm` — No Upstream Fix Available)

| CVE ID | Severity | Package(s) & Installed Version | Debian Status | Runtime Required? | Reachability & Mitigation | Residual Risk |
|---|---|---|---|---|---|---|
| `CVE-2023-45853` | **CRITICAL** | `zlib1g` `1:1.2.13.dfsg-1+deb12u1` | `will_not_fix` | Yes (CPython `zlib`) | Affects `contrib/minizip` only; NEXUS does not use MiniZip. | **Low** |
| `CVE-2025-7458` | **CRITICAL** | `libsqlite3-0` `3.40.1-2+deb12u2` | `affected` | Yes (CPython stdlib) | Production uses PostgreSQL (`psycopg`) & ClickHouse; SQLite is unused in prod. | **Low** |
| `CVE-2026-11822`, `CVE-2026-11824`, `CVE-2026-119373`, `CVE-2026-119374`, `CVE-2026-119379` | **HIGH** (5) | `libsqlite3-0` `3.40.1-2+deb12u2` | `affected` / `fix_deferred` | Yes (CPython stdlib) | Requires untrusted SQLite DB/FTS5/session input; SQLite is unused in prod. | **Low** |
| `CVE-2025-69720` | **HIGH** (4) | `libncursesw6`, `libtinfo6`, `ncurses-base`, `ncurses-bin` `6.4-4` | `affected` | Base image | Headless API container; no TUI or untrusted terminfo parsing. | **Low** |
| `CVE-2026-16742` | **HIGH** (2) | `libsystemd0`, `libudev1` `252.39-1~deb12u2` | `fix_deferred` | Base image | `systemd-homed` LPE; no `systemd` daemon in container and UID `10001` non-root. | **Low** |
| `CVE-2026-41992` | **HIGH** (1) | `gzip` `1.12-1` | `fix_deferred` | Base image | `gzip` CLI not invoked on untrusted user files. | **Low** |
| `CVE-2026-53613` | **HIGH** (8) | `bsdutils`, `libblkid1`, `libmount1`, `libsmartcols1`, `libuuid1`, `mount`, `util-linux`, `util-linux-extra` `1:2.38.1-5+deb12u3` | `affected` | Base image | `mount` TOCTOU; container runs as UID `10001` without `CAP_SYS_ADMIN`. | **Low** |
| `CVE-2026-54369` | **HIGH** (1) | `libacl1` `2.3.1-3` | `fix_deferred` | Base image | Symlink traversal in `libacl` utilities; not invoked by NEXUS. | **Low** |
| `CVE-2026-9538` | **HIGH** (1) | `perl-base` `5.36.0-7+deb12u4` | `fix_deferred` | Base image | `perl-Archive-Tar` DoS; Perl is never invoked by NEXUS. | **Low** |

*Recommendation*: Retain `python:3.13.5-slim-bookworm` for glibc wheel compatibility (`psycopg`, `grpcio`) rather than migrating to Alpine/Distroless solely for scan cosmetics; rebuild regularly to pick up Debian security patches.

---

## 5. Authentication & Authorization Review

- **Password hashing**: `scrypt` (`N=16384, r=8, p=1, dklen=32`) with per-user 16-byte random salt and `hmac.compare_digest`.
- **Tokens**: Short-lived `HS256` JWT access tokens (`15 min` default, `NEXUS_JWT_SECRET >= 32 chars` enforced in `production`) + SHA-256-hashed opaque refresh tokens with rotation, reuse detection (revokes all active user sessions), and `with_for_update()` locking.
- **Brute-force protection**: 5 failed logins trigger a 15-minute account lockout (`429`).
- **RBAC**: Every non-health route enforces `require_roles(...)` (`admin`, `operator`, `viewer`). `/metrics` requires `admin` or `operator`.

---

## 6. Multi-Worker Assessment (M2)

- **Before remediation**: `MetricsRegistry` was strictly process-local; `GET /metrics` and `GET /api/v1/platform/health` reported only the responding worker's counters.
- **Remediation**: Added `NEXUS_METRICS_DIR=/tmp/nexus-metrics` shard aggregation in `MetricsRegistry` (no Redis or external dependency).
- **Measured verification (`ubuntu-latest`, `--workers 2`)**: After `59` API test requests + `2` container healthchecks (`61` total), `GET /api/v1/platform/health` reported `api_metrics.total_requests = 61`.

---

## 7. Network & TLS Assessment (M3–M4)

- **Port Isolation**: Only `nginx-edge` exposes host ports (`80`, `443`); internal services (`nexus-api`, `nexus-web`, `postgres`, `clickhouse`, `prometheus`, `otel-collector`) are isolated on `nexus_internal`.
- **Rate Limiting & Anti-Spoofing**:
  - `location ~ ^/api/v1/auth/(login|register)$` enforces `10r/m` (`burst=10 nodelay`) keyed on `$binary_remote_addr`.
  - `15/15` requests to `/api/v1/auth/me` returned `200` (normal users are not locked out).
  - `17/25` burst requests to `/api/v1/auth/login` with rotating spoofed `X-Forwarded-For` headers returned `429`.
- **TLS & Certificate Lifecycle**:
  - TLS 1.2/1.3, `HSTS`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `client_max_body_size 1m`.
  - Zero-downtime `nginx -t && nginx -s reload` verified in CI (`GET /health` returned `200` immediately after reload).
  - Full CA-signed provisioning, `chmod 600` key permissions, `< 30d` expiry alerting, and renewal failure recovery documented in [PRODUCTION_DEPLOYMENT.md](file:///D:/Simpson/Antigravity/Nexus/docs/deployment/PRODUCTION_DEPLOYMENT.md).

---

## 8. Performance & Reliability Evidence (M5)

Measured on `ubuntu-latest` (`2 vCPU`, `nexus-api` `--workers 2`, `512m` memory limit) behind `nginx-edge` TLS:
- **40 concurrent authenticated `/api/v1/platform/health` requests (8 client threads)**: `0` errors (`40/40` HTTP `200`), **`p50 = 201.27 ms`**, **`p95 = 309.53 ms`**.
- **Self-telemetry**: OTel spans persisted to ClickHouse `otel_traces` and queried via `/api/v1/telemetry/traces`.
- **Restart & Shutdown**: `nexus-api` restart preserved state and passed `/ready`; `docker compose stop -t 10` completed graceful shutdown.
- *Capacity Note*: Measured CI concurrency (8 threads / 40 requests) validates functional multi-worker correctness, not production peak throughput; production capacity sizing must be benchmarked against target hardware and telemetry ingestion rates.

---

## 9. Backup & Disaster Recovery Evidence (M6)

Verified in isolated containers on `ubuntu-latest` (`47884728284`):
- **PostgreSQL 16** (Alembic `20261206_0005` + `users`, `projects`, `alert_rules`, `incidents`, `slo_definitions`):
  - `pg_dump`: **`89 ms`**, **`15,115 bytes`**, `sha256sum` verified.
  - `psql` restore into isolated `pg_dst`: **`81 ms`**, `alembic_version=20261206_0005`, `slo_rows=1`, `incident_rows=1`.
  - **Application startup against restored `pg_dst`**: `nexus-api` booted cleanly and `GET /ready` returned `{"status":"ready"}`.
- **ClickHouse 24.8** (`MergeTree` + `TTL toDate(Timestamp) + toIntervalDay(3)` + `1,000` synthetic spans across `5` services):
  - `SHOW CREATE TABLE` + `FORMAT Native` export: **`118 ms`**, **`106,061 bytes`**, `sha256sum` verified.
  - Isolated restore into `ch_dst`: **`119 ms`**, `restored_rows=1000`, `distinct_services=5`, `ttl_preserved=1`.
- *Proposed Targets (unmeasured at multi-GB scale)*: **RPO <= 24h** (daily off-host dumps; <= 15m if WAL archiving enabled), **RTO <= 30m** for small/medium deployments.

---

## 10. Operational Limitations

1. `BackgroundTaskTracker` remains process-local per Uvicorn worker.
2. `SlidingWindowRateLimiter` is process-local (relying on `nginx-edge` for multi-worker rate limiting).
3. Multi-replica horizontal scaling across multiple hosts would require moving from local `/tmp/nexus-metrics` shards to Prometheus scraping each replica directly.

---

## 11. Outstanding Risks

1. **External TLS & Secret Management**: CI tested self-signed certs and CI env secrets; production requires CA-signed certificates and secret-manager injection.
2. **Public Registration**: `/api/v1/auth/register` is open (`viewer` role) unless gated behind a VPN/private network or disabled via config.
3. **Production-Scale DR Timing**: CI drills measured 15 KB Postgres / 106 KB ClickHouse backups; multi-GB restore times are not yet measured.

---

## 12. Production Cutover Checklist

- [ ] Provision CA-signed TLS certificate (`tls.crt` / `tls.key` with `chmod 600`) and configure `< 30d` expiry alert.
- [ ] Generate cryptographically random `NEXUS_JWT_SECRET`, `POSTGRES_PASSWORD`, and `CLICKHOUSE_PASSWORD` (never defaults).
- [ ] Restrict ingress or disable public `/api/v1/auth/register` if NEXUS is exposed beyond an internal VPN/SSO perimeter.
- [ ] Configure off-host encrypted PostgreSQL (`pg_dump`) and ClickHouse (`FORMAT Native`) backup schedule + test restore on staging volume.
- [ ] Verify `CORS_ORIGINS` and `NEXT_PUBLIC_API_BASE_URL` match the production HTTPS domain.

---

## 13. Verification Evidence Links (`a45785e`)

- **NEXUS CI**: https://github.com/simpsonr06/nexus/actions/runs/47884728245 (**PASSED**)
- **NEXUS Security & Supply Chain**: https://github.com/simpsonr06/nexus/actions/runs/47884730456 (**PASSED**)
- **NEXUS Linux Runtime & DR Verification**: https://github.com/simpsonr06/nexus/actions/runs/47884728284 (**PASSED**)

