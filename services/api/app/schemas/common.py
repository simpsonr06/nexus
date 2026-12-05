"""Common API response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness response schema."""

    status: Literal["ok"]
    service: str
    version: str


class ReadinessChecks(BaseModel):
    """Dependency readiness status details (no secrets or URLs)."""

    database: Literal["ok", "unavailable", "not_configured"]


class ReadinessResponse(BaseModel):
    """Readiness response schema."""

    status: Literal["ready", "not_ready"]
    checks: ReadinessChecks


class ApiInfoResponse(BaseModel):
    """Basic API v1 metadata response."""

    name: str
    version: str
    environment: str
    docs_url: str


PlatformStatus = Literal["healthy", "degraded", "unavailable", "unknown"]


class PostgresPoolHealth(BaseModel):
    """PostgreSQL status and connection pool utilization."""

    status: PlatformStatus
    pool_size: int = 0
    checked_out: int = 0
    overflow: int = 0


class BackgroundTaskHealth(BaseModel):
    """Health and progress information for a background task."""

    name: str
    state: Literal["running", "degraded", "stopped"]
    last_started_at: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_error_type: str | None = None
    consecutive_failures: int = 0
    last_duration_ms: float | None = None
    lag_seconds: float | None = None


class ApiSelfMetrics(BaseModel):
    """Bounded aggregate API HTTP self-metrics."""

    total_requests: int
    error_requests: int
    error_rate: float
    avg_latency_ms: float


class TelemetryPipelineHealth(BaseModel):
    """OTel Collector health and pipeline ingestion counters."""

    collector_status: PlatformStatus
    ingestion_status: PlatformStatus
    accepted_spans: float | None = None
    exported_spans: float | None = None
    failed_exports: float | None = None
    dropped_spans: float | None = None
    queue_size: float | None = None
    queue_capacity: float | None = None


class PlatformHealthResponse(BaseModel):
    """Comprehensive platform self-observability summary."""

    overall_status: PlatformStatus
    api_status: PlatformStatus
    api_version: str
    environment: str
    otel_enabled: bool
    postgres: PostgresPoolHealth
    clickhouse_status: PlatformStatus
    prometheus_status: PlatformStatus
    otel_collector_status: PlatformStatus
    background_tasks: dict[str, BackgroundTaskHealth]
    api_metrics: ApiSelfMetrics
    telemetry_pipeline: TelemetryPipelineHealth

