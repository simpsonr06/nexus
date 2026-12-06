# NEXUS — Disaster Recovery Runbook

## 1. Failure Modes & Recovery Procedures

### Scenario A: PostgreSQL Data Loss or Corruption
1. **Detection**: `/ready` returns `503` (`database="unavailable"`, bounded `< 5s` via `connect_timeout=3`); `/api/v1/platform/health` reports `overall_status="unavailable"`.
2. **Containment**: Stop `nexus-api` to prevent partial writes:
   `docker compose -f infrastructure/docker/docker-compose.prod.yml stop nexus-api`
3. **Recovery**: Restore latest verified `pg_dump` into a clean database, verify `alembic current` (`20261206_0005`), then start `nexus-api`:
   `docker compose -f infrastructure/docker/docker-compose.prod.yml up -d nexus-api`
4. **Validation**: Verify `/ready` returns `200`, users can log in, and `sli_hourly_buckets` + `alert_rules` are intact.

### Scenario B: ClickHouse Volume Loss
1. **Impact**: Raw traces within the last 72h are lost unless exported; historical `sli_hourly_buckets` in PostgreSQL remain intact for SLO compliance.
2. **Recovery**: Recreate ClickHouse container (`init-db.sql` provisions `otel_traces` with 72h TTL), restart `otel-collector`, and verify `/api/v1/platform/health` transitions from `unavailable` to `healthy`.

### Scenario C: OTel Collector Outage
1. **Impact**: `platform/health` reports `otel_collector_status="unavailable"` and `overall_status="degraded"`.
2. **Recovery**: Restart `otel-collector` (`docker compose ... restart otel-collector`), confirm `/api/v1/platform/health` returns `collector_status="healthy"`, and monitor `otelcol_exporter_queue_size` draining to `0`.

## 2. Graceful Shutdown
- `nexus-api` handles `SIGTERM` via `lifespan`: sets `eval_stop_event`, cancels background evaluation with a `3.0s` bounded timeout, shuts down OTel `TracerProvider`, closes `httpx` pools, and disposes SQLAlchemy engine pools.
