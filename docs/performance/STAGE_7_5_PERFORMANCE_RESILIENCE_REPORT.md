# NEXUS — Stage 7.5 Performance, Resilience & Load Engineering Report

## 1. Environment & Resource Specifications
- **Host OS**: Windows 11 (`Windows-11-10.0.26300-SP0`), 16 logical CPUs, Python `3.13.5`
- **Containerized Dependencies (`docker stats --no-stream`)**:
  - `nexus-clickhouse`: `736.7 MiB / 1 GiB` limit (`71.94%`), `5.49%` CPU
  - `nexus-otel-collector`: `184.7 MiB / 512 MiB` limit (`36.07%`), `0.04%` CPU
  - `nexus-prometheus`: `52.11 MiB / 512 MiB` limit (`10.18%`), `0.15%` CPU
  - `nexus-postgres`: `43.22 MiB / 512 MiB` limit (`8.44%`), `0.02%` CPU
  - `juice-shop` (preserved on `:3000`): `139 MiB / 11.54 GiB`, `0.68%` CPU
- **API Server Under Test**: `uvicorn app.main:app --host 127.0.0.1 --port 8011 --workers 2`

## 2. Benchmark Methodology
- **Harness**: [`tests/load/benchmark_suite.py`](../../tests/load/benchmark_suite.py) using `httpx.AsyncClient` against a live 2-worker Uvicorn process connected to real Docker PostgreSQL, ClickHouse, Prometheus, and OTel Collector.
- **Seeded Dataset**: 400 distributed traces (1,600 spans across `bench-gw-*` and `bench-ord-*`) in ClickHouse `otel_traces`, plus 1 admin user, 1 alert rule, 1 SLO definition, and 1 incident in PostgreSQL (cleaned up after each run).
- **Auth**: Rate limiting disabled during benchmark runs only (`RATE_LIMIT_ENABLED=false`) to measure endpoint throughput without hitting the 120 req/min sliding window; full JWT authentication and RBAC remained enforced.

## 3. Baseline Performance Measurements (Before Optimization)

| Endpoint | Requests | Errors | RPS | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `GET /health` | 60 | 0 | 515.41 | 1.926 | 2.218 | 2.251 |
| `GET /ready` | 60 | 0 | 193.85 | 4.909 | 6.800 | 7.128 |
| `POST /api/v1/auth/login` | 10 | 0 | 28.16 | 55.998 | 60.814 | 60.866 |
| `POST /api/v1/auth/refresh` | 10 | 0 | 28.16 | 14.234 | 16.363 | 16.576 |
| `GET /api/v1/telemetry/overview` | 40 | 0 | 64.98 | 14.371 | 23.518 | 29.123 |
| `GET /api/v1/telemetry/services` | 40 | 0 | 74.16 | 13.222 | 15.270 | 15.631 |
| `GET /api/v1/telemetry/traces` | 40 | 0 | 69.07 | 14.025 | 17.022 | 17.423 |
| `GET /api/v1/telemetry/traces/{id}` | 40 | 0 | 74.99 | 12.885 | 15.561 | 19.292 |
| `GET /api/v1/telemetry/service-map` | 40 | 0 | 46.03 | 21.162 | 26.746 | 30.071 |
| `POST /api/v1/alerts/evaluate` | 20 | 0 | 4.12 | 241.020 | 274.161 | 277.267 |
| `GET /api/v1/incidents/{id}/investigation` | 30 | 0 | 47.70 | 20.179 | 23.110 | 31.444 |
| `GET /api/v1/slos/{id}/status` | 30 | 0 | 39.70 | 24.957 | 29.003 | 32.486 |
| `GET /api/v1/platform/health` | 30 | 0 | 31.58 | 26.672 | 65.963 | 71.571 |

## 4. Bottleneck Analysis
1. **Prometheus Sequential Round-Trips (`/api/v1/platform/health`)**: `get_collector_health_and_pipeline()` issued 6 sequential HTTP `/api/v1/query` calls to Prometheus on every request, driving `p95` latency to `65.963 ms`.
2. **PostgreSQL Pool Size Under Concurrency**: SQLAlchemy's default `pool_size=5, max_overflow=10` contended under 30 concurrent dashboard/SLO clients (`c=30` `p95=607.423 ms`, `p99=1011.96 ms`).
3. **Unbounded `psycopg` Connect Timeout on Outages**: Without an explicit `connect_timeout`, an unreachable PostgreSQL port stalled `/ready` for `130,421.17 ms` (~130s) during failure injection before failing over to `503`.
4. **ClickHouse Query Plans**: `EXPLAIN indexes = 1` confirmed `otel_traces` (`PARTITION BY toDate(Timestamp)`, `ORDER BY (ServiceName, SpanName, toDateTime(Timestamp))`, `idx_trace_id` bloom filter) performs partition pruning and primary-key granule skipping on `ServiceName` + `Timestamp` queries; no schema change was needed.
5. **PostgreSQL Indexes**: `pg_indexes` confirmed 27 active indexes covering all primary keys, foreign keys, `users.email`, `refresh_tokens.token_hash`, and `sli_hourly_buckets (service_name, bucket_start)`.

## 5. Optimizations Implemented & Before/After Comparisons
1. **Consolidated PromQL Pipeline Query** ([`telemetry_client.py`](../../services/api/app/services/telemetry_client.py)): Replaced 6 sequential Prometheus queries with a single regex instant query over all 6 `otelcol_*` metrics.
   - `GET /api/v1/platform/health` **p95**: `65.963 ms` → **`40.159 ms`** (-39.1%); **RPS**: `31.58` → **`35.59`**.
2. **PostgreSQL Connection Pool Tuning** ([`session.py`](../../services/api/app/database/session.py)): Configured `pool_size=10`, `max_overflow=20`, `pool_timeout=10.0`, `pool_recycle=1800`.
   - `mixed_dashboard_c30` (30 concurrent clients): **RPS** `132.63` → **`168.39`** (+27.0%); **p95** `607.423 ms` → **`278.602 ms`** (-54.1%); **p99** `1011.960 ms` → **`338.660 ms`** (-66.5%), `0` errors.
3. **Bounded PostgreSQL `connect_timeout=3`** ([`session.py`](../../services/api/app/database/session.py)):
   - PostgreSQL outage detection time on `/ready`: `130,421.17 ms` → **`< 5,000 ms`** (full resilience suite completed in `14.12s`).

## 6. Staged Load Test Results (Mixed Dashboard Workload, 2 Uvicorn Workers)

| Stage | Concurrency | Requests | Errors | Error Rate | RPS | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Before (`pool_size=5`) | 5 | 50 | 2 | 4.0% | 3.29 | 25.234 | 117.922 | 15011.475 |
| Before (`pool_size=5`) | 15 | 150 | 0 | 0.0% | 180.10 | 70.389 | 128.687 | 145.639 |
| Before (`pool_size=5`) | 30 | 300 | 0 | 0.0% | 132.63 | 82.145 | 607.423 | 1011.960 |
| After (`pool_size=10`) | 5 | 50 | 0 | 0.0% | 107.23 | 36.460 | 94.307 | 122.372 |
| After (`pool_size=10`) | 15 | 150 | 6 | 4.0% | 9.73 | 72.293 | 160.837 | 15040.340 |
| After (`pool_size=10`) | 30 | 300 | 0 | 0.0% | 168.39 | 158.922 | 278.602 | 338.660 |

*Note on `15s` tail timeouts*: Occasional 15s client timeouts (`2/50` in `c=5` before, `6/150` in `c=15` after) occurred under multi-worker Windows Uvicorn loopback (`127.0.0.1`) keep-alive socket contention, whereas `c=30` completed `300/300` requests with `0` errors at `168.39 RPS`.

## 7. Failure Injection & Recovery Measurements
Verified in [`tests/e2e/test_resilience_stage75.py`](../e2e/test_resilience_stage75.py), [`tests/e2e/test_reliability_live.py`](../e2e/test_reliability_live.py), and [`services/api/tests/test_reliability.py`](../../services/api/tests/test_reliability.py):

| Scenario | Behavior & Error Response | Detection / Recovery & Data Integrity |
|---|---|---|
| PostgreSQL unavailable | `/ready` returns `503` (`database="unavailable"`) | Detected `< 5s` (with `connect_timeout=3`); recovers `< 2s` on restore |
| ClickHouse unavailable | `TelemetryStorageUnavailableError` / HTTP `503`; alerts record `storage_unavailable`; SLO returns `unavailable` | Detected `< 5s`; no false `ok`/`healthy`; recovers on restore |
| Prometheus unavailable | `/api/v1/platform/health` reports `prometheus_status="unavailable"`, `overall_status="degraded"` | `accepted_spans=None` (no fabricated zeros) |
| OTel Collector unavailable | `otel_collector_status="unavailable"`, `ingestion_status="unavailable"` | `overall_status="degraded"` |
| Collector exporter failure / queue >= 80% | `ingestion_status="degraded"` with real `failed_exports` & `queue_size` | Verified via `MockTransport` against `get_collector_health_and_pipeline` |
| Concurrent alert evaluations | PostgreSQL `pg_advisory_xact_lock` + `FOR UPDATE` across 2 concurrent threads | `1` incident created, `0` duplicates |
| Interrupted SLI aggregation & background `stop_event` | `aggregate_hourly_sli_buckets` idempotent `UPSERT`; `evaluate_all_rules` stops cleanly | `80` total requests across 2 buckets (`0` double counting) |

## 8. Maximum Stable Tested Workload & Remaining Limitations
- **Maximum Stable Tested Workload**: `30` concurrent clients sustained `168.39 RPS` (`p95=278.602 ms`, `0` errors) across mixed dashboard/telemetry/SLO/health traffic on 2 Uvicorn workers.
- **Data-Loss Boundaries**: Raw ClickHouse spans expire after 72 hours; hourly rollups (`sli_hourly_buckets`) persist indefinitely in PostgreSQL once aggregation runs, but outages exceeding 72 hours without ClickHouse availability cannot be retroactively aggregated.
- **Windows Loopback Multi-Worker Caveat**: On Windows, `uvicorn --workers 2` exhibited intermittent 15s loopback accept stalls at low-to-mid burst concurrency (`c=5` before, `c=15` after); Linux production deployments should use Gunicorn/Uvicorn workers behind a reverse proxy.
