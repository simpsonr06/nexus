"""Health, readiness, and API metadata endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import PlainTextResponse

from app.core.config import Settings
from app.core.observability import BackgroundTaskTracker, MetricsRegistry
from app.core.security import require_roles
from app.database.session import DatabaseManager
from app.schemas.common import (
    ApiInfoResponse,
    ApiSelfMetrics,
    BackgroundTaskHealth,
    HealthResponse,
    PlatformHealthResponse,
    PostgresPoolHealth,
    ReadinessChecks,
    ReadinessResponse,
    TelemetryPipelineHealth,
)
from app.services.telemetry_client import TelemetryManager

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
def get_health(request: Request) -> HealthResponse:
    """Basic application liveness check with no external dependencies."""
    settings: Settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        service="nexus-api",
        version=settings.nexus_api_version,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_200_OK: {"model": ReadinessResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse},
    },
)
def get_ready(request: Request, response: Response) -> ReadinessResponse:
    """Verify required runtime dependencies without exposing credentials."""
    db_manager: DatabaseManager | None = getattr(request.app.state, "db", None)
    db_status = db_manager.check_health() if db_manager is not None else "not_configured"

    if db_status == "ok":
        response.status_code = status.HTTP_200_OK
        return ReadinessResponse(
            status="ready",
            checks=ReadinessChecks(database="ok"),
        )

    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status="not_ready",
        checks=ReadinessChecks(database=db_status),
    )


@router.get(
    "/api/v1",
    response_model=ApiInfoResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_api_info(request: Request) -> ApiInfoResponse:
    """Return basic API v1 metadata."""
    settings: Settings = request.app.state.settings
    return ApiInfoResponse(
        name=settings.nexus_api_title,
        version=settings.nexus_api_version,
        environment=settings.nexus_env,
        docs_url="/docs",
    )


def _map_dep_status(raw: str) -> str:
    if raw == "ok":
        return "healthy"
    if raw == "unavailable":
        return "unavailable"
    return "unknown"


@router.get(
    "/metrics",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator"))],
)
def get_prometheus_metrics(request: Request) -> PlainTextResponse:
    """Expose bounded-cardinality internal Prometheus metrics to authorized operators."""
    metrics: MetricsRegistry | None = getattr(request.app.state, "metrics", None)
    if metrics is None:
        return PlainTextResponse("", media_type="text/plain; version=0.0.4; charset=utf-8")

    extra_gauges: dict[str, float] = {}
    db_manager: DatabaseManager | None = getattr(request.app.state, "db", None)
    if db_manager is not None:
        pool = db_manager.get_pool_stats()
        extra_gauges["nexus_db_pool_size"] = float(pool["pool_size"])
        extra_gauges["nexus_db_pool_checked_out"] = float(pool["checked_out"])
        extra_gauges["nexus_db_pool_overflow"] = float(pool["overflow"])

    tracker: BackgroundTaskTracker | None = getattr(request.app.state, "task_tracker", None)
    if tracker is not None:
        for task_name, info in tracker.get_all().items():
            metrics.set_gauge(
                "nexus_background_task_consecutive_failures",
                float(info.get("consecutive_failures") or 0),
                {"task": task_name},
            )
            last_ok = info.get("last_success_at")
            if last_ok is not None:
                metrics.set_gauge(
                    "nexus_background_task_last_success_timestamp_seconds",
                    float(last_ok.timestamp()),
                    {"task": task_name},
                )

    payload = metrics.render_prometheus(extra_gauges=extra_gauges)
    return PlainTextResponse(payload, media_type="text/plain; version=0.0.4; charset=utf-8")


@router.get(
    "/api/v1/platform/health",
    response_model=PlatformHealthResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_platform_health(request: Request) -> PlatformHealthResponse:
    """Return real-time self-observability status for NEXUS components and background tasks."""
    settings: Settings = request.app.state.settings
    db_manager: DatabaseManager | None = getattr(request.app.state, "db", None)
    telemetry: TelemetryManager | None = getattr(request.app.state, "telemetry", None)
    metrics: MetricsRegistry | None = getattr(request.app.state, "metrics", None)
    tracker: BackgroundTaskTracker | None = getattr(request.app.state, "task_tracker", None)

    pg_raw = db_manager.check_health() if db_manager is not None else "not_configured"
    pg_status = _map_dep_status(pg_raw)
    pool_stats = db_manager.get_pool_stats() if db_manager is not None else {}

    ch_raw = telemetry.clickhouse.check_health() if telemetry is not None else "not_configured"
    ch_status = _map_dep_status(ch_raw)

    prom_raw = telemetry.prometheus.check_health() if telemetry is not None else "not_configured"
    prom_status = _map_dep_status(prom_raw)

    if telemetry is not None:
        pipeline = telemetry.prometheus.get_collector_health_and_pipeline(
            collector_health_url=settings.otel_collector_health_url
        )
    else:
        pipeline = {
            "collector_status": "unknown",
            "ingestion_status": "unknown",
            "accepted_spans": None,
            "exported_spans": None,
            "failed_exports": None,
            "dropped_spans": None,
            "queue_size": None,
            "queue_capacity": None,
        }

    tasks_raw = tracker.get_all() if tracker is not None else {}
    tasks_model = {k: BackgroundTaskHealth(**v) for k, v in tasks_raw.items()}

    api_metrics = (
        metrics.snapshot_api_metrics()
        if metrics is not None
        else {"total_requests": 0, "error_requests": 0, "error_rate": 0.0, "avg_latency_ms": 0.0}
    )

    collector_status = pipeline["collector_status"]
    degraded_tasks = any(t.state == "degraded" for t in tasks_model.values())
    if pg_status == "unavailable" or ch_status == "unavailable":
        overall = "unavailable"
    elif (
        prom_status == "unavailable"
        or collector_status == "unavailable"
        or pipeline["ingestion_status"] == "degraded"
        or degraded_tasks
    ):
        overall = "degraded"
    else:
        overall = "healthy"

    return PlatformHealthResponse(
        overall_status=overall,  # type: ignore[arg-type]
        api_status="healthy",
        api_version=settings.nexus_api_version,
        environment=settings.nexus_env,
        otel_enabled=bool(getattr(request.app.state, "otel_provider", None) is not None),
        postgres=PostgresPoolHealth(
            status=pg_status,  # type: ignore[arg-type]
            pool_size=int(pool_stats.get("pool_size", 0)),
            checked_out=int(pool_stats.get("checked_out", 0)),
            overflow=int(pool_stats.get("overflow", 0)),
        ),
        clickhouse_status=ch_status,  # type: ignore[arg-type]
        prometheus_status=prom_status,  # type: ignore[arg-type]
        otel_collector_status=collector_status,  # type: ignore[arg-type]
        background_tasks=tasks_model,
        api_metrics=ApiSelfMetrics(**api_metrics),
        telemetry_pipeline=TelemetryPipelineHealth(**pipeline),
    )

