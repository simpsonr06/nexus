"""Pydantic schemas for NEXUS telemetry query endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class TelemetryOverviewResponse(BaseModel):
    """Aggregated telemetry overview from ClickHouse and Prometheus."""

    window_minutes: int
    total_traces: int
    total_spans: int
    error_spans: int
    services_count: int
    avg_duration_ms: float
    prometheus_status: Literal["ok", "unavailable", "not_configured"]


TelemetrySource = Literal["sample_app", "nexus_platform", "external_service"]


class ServiceSummary(BaseModel):
    """Per-service telemetry rollup."""

    service_name: str
    telemetry_source: TelemetrySource = "external_service"
    trace_count: int
    span_count: int
    error_count: int
    avg_duration_ms: float


class ServiceListResponse(BaseModel):
    """List of observed services."""

    window_minutes: int
    items: list[ServiceSummary]


class TraceSummary(BaseModel):
    """Summary of a distributed trace."""

    trace_id: str
    service_name: str
    telemetry_source: TelemetrySource = "external_service"
    root_span_name: str
    start_time: datetime
    duration_ms: float
    span_count: int
    error_count: int
    status: Literal["OK", "ERROR"]


class TraceListResponse(BaseModel):
    """Paginated list of traces."""

    window_minutes: int
    items: list[TraceSummary]
    limit: int
    offset: int


class SpanDetail(BaseModel):
    """Detailed span record from ClickHouse otel_traces."""

    trace_id: str
    span_id: str
    parent_span_id: str
    service_name: str
    span_name: str
    span_kind: str
    start_time: datetime
    duration_ms: float
    status_code: str
    status_message: str
    span_attributes: dict[str, Any] = Field(default_factory=dict)
    resource_attributes: dict[str, Any] = Field(default_factory=dict)


class TraceDetailResponse(BaseModel):
    """Complete trace with ordered child spans."""

    trace_id: str
    span_count: int
    services: list[str]
    spans: list[SpanDetail]


class MetricSample(BaseModel):
    """Single Prometheus instant query result."""

    metric_name: str
    labels: dict[str, str]
    value: float


class PipelineMetricsResponse(BaseModel):
    """Real Prometheus metrics for NEXUS applications and OTel Collector pipeline."""

    prometheus_url: str
    targets_up: int
    targets_total: int
    collector_metrics: list[MetricSample]
    application_metrics: list[MetricSample]


class ServiceMapNode(BaseModel):
    """Service node in the dependency graph."""

    service_name: str
    telemetry_source: TelemetrySource = "external_service"
    span_count: int
    error_count: int
    avg_duration_ms: float
    last_seen: datetime | None = None


class ServiceMapEdge(BaseModel):
    """Directed service-to-service call edge derived from parent-child spans."""

    source: str
    target: str
    call_count: int
    error_count: int
    error_ratio: float
    avg_duration_ms: float
    last_seen: datetime | None = None


class ServiceMapResponse(BaseModel):
    """Service dependency graph derived from ClickHouse trace data."""

    window_minutes: int
    nodes: list[ServiceMapNode]
    edges: list[ServiceMapEdge]

