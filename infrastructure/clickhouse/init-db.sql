-- NEXUS ClickHouse telemetry database initialization.
-- OTel Collector (clickhouse exporter) creates otel_traces / otel_logs tables automatically
-- with create_schema: true and 72h TTL retention.

CREATE DATABASE IF NOT EXISTS nexus_telemetry;
