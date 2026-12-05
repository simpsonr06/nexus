"""Telemetry investigation API routes."""

from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, Query, status

from app.core.exceptions import NotFoundError
from app.core.rate_limit import rate_limit
from app.core.security import require_roles
from app.schemas.telemetry import (
    PipelineMetricsResponse,
    ServiceListResponse,
    ServiceMapResponse,
    ServiceSummary,
    TelemetryOverviewResponse,
    TraceDetailResponse,
    TraceListResponse,
    TraceSummary,
)
from app.services.telemetry_client import TelemetryManager, get_telemetry_manager

router = APIRouter(
    prefix="/api/v1/telemetry",
    tags=["telemetry"],
    dependencies=[
        Depends(require_roles("admin", "operator", "viewer")),
        Depends(rate_limit("telemetry", max_requests=120, window_seconds=60)),
    ],
)

_TRACE_ID_RE = re.compile(r"^[0-9a-fA-F]{32}$")


@router.get(
    "/overview",
    response_model=TelemetryOverviewResponse,
    status_code=status.HTTP_200_OK,
)
def get_telemetry_overview(
    window_minutes: int = Query(default=60, ge=1, le=10080),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> TelemetryOverviewResponse:
    """Return real aggregated telemetry overview from ClickHouse and Prometheus."""
    overview = telemetry.clickhouse.get_overview(window_minutes=window_minutes)
    prom_status = telemetry.prometheus.check_health()
    return TelemetryOverviewResponse(
        **overview,
        prometheus_status=prom_status,  # type: ignore[arg-type]
    )


@router.get(
    "/services",
    response_model=ServiceListResponse,
    status_code=status.HTTP_200_OK,
)
def list_telemetry_services(
    window_minutes: int = Query(default=60, ge=1, le=10080),
    limit: int = Query(default=50, ge=1, le=100),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> ServiceListResponse:
    """List services observed in ClickHouse telemetry storage."""
    items = telemetry.clickhouse.list_services(window_minutes=window_minutes, limit=limit)
    return ServiceListResponse(
        window_minutes=window_minutes,
        items=[ServiceSummary(**item) for item in items],
    )


@router.get(
    "/traces",
    response_model=TraceListResponse,
    status_code=status.HTTP_200_OK,
)
def list_traces(
    service_name: str | None = Query(default=None, min_length=1, max_length=120),
    status_code: Literal["OK", "ERROR"] | None = Query(default=None),
    window_minutes: int = Query(default=60, ge=1, le=10080),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=5000),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> TraceListResponse:
    """List recent distributed traces with bounded pagination."""
    items = telemetry.clickhouse.list_traces(
        window_minutes=window_minutes,
        limit=limit,
        offset=offset,
        service_name=service_name,
        status_code=status_code,
    )
    return TraceListResponse(
        window_minutes=window_minutes,
        items=[TraceSummary(**item) for item in items],
        limit=limit,
        offset=offset,
    )


@router.get(
    "/traces/{trace_id}",
    response_model=TraceDetailResponse,
    status_code=status.HTTP_200_OK,
)
def get_trace_detail(
    trace_id: str,
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> TraceDetailResponse:
    """Retrieve a full trace and all child spans by 32-char hex TraceId."""
    if not _TRACE_ID_RE.match(trace_id):
        raise NotFoundError(f"Trace '{trace_id}' is invalid or was not found.")
    trace_data = telemetry.clickhouse.get_trace(trace_id)
    if trace_data is None:
        raise NotFoundError(f"Trace '{trace_id}' was not found.")
    return TraceDetailResponse(**trace_data)


@router.get(
    "/metrics",
    response_model=PipelineMetricsResponse,
    status_code=status.HTTP_200_OK,
)
def get_pipeline_metrics(
    window_minutes: int = Query(default=60, ge=1, le=10080),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> PipelineMetricsResponse:
    """Retrieve real collector and application metrics from Prometheus."""
    data = telemetry.prometheus.get_pipeline_metrics(window_minutes=window_minutes)
    return PipelineMetricsResponse(**data)


@router.get(
    "/service-map",
    response_model=ServiceMapResponse,
    status_code=status.HTTP_200_OK,
)
def get_service_map(
    window_minutes: int = Query(default=60, ge=1, le=10080),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> ServiceMapResponse:
    """Return service dependency graph derived from real trace parent-child spans."""
    data = telemetry.clickhouse.get_service_map(window_minutes=window_minutes)
    return ServiceMapResponse(**data)

