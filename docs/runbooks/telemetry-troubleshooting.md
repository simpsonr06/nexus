# Telemetry Troubleshooting Runbook

## 1. No Traces Appearing in ClickHouse

1. Check Collector health: `Invoke-RestMethod http://127.0.0.1:13133/`
2. Check Collector logs: `docker logs nexus-otel-collector --tail 50`
3. Verify `BatchSpanProcessor` flush: short-lived scripts or `TestClient` contexts must flush/shutdown `TracerProvider` before exiting, or wait `~2-3s` for the Collector `batch` processor (`timeout: 2s`).
4. Verify ClickHouse table exists:
   `docker exec nexus-clickhouse clickhouse-client --user nexus --password <password> --query "SHOW TABLES FROM nexus_telemetry"`

## 2. `503 telemetry_storage_unavailable` from NEXUS API

- Check that `.env` defines `CLICKHOUSE_HOST`, `CLICKHOUSE_PORT`, `CLICKHOUSE_DB`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, and `PROMETHEUS_URL`.
- Verify containers are healthy: `docker ps --filter "name=nexus-"`.

## 3. Prometheus Metrics Missing

- Confirm Prometheus scrape targets are `up` at `http://127.0.0.1:9090/targets` or via `GET /api/v1/telemetry/metrics`.
- Wait at least one `scrape_interval` (`5s`) plus `PeriodicExportingMetricReader` interval (`2s`) after sending HTTP requests.

