"""FastAPI application entrypoint and factory for NEXUS Core API."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
import re
import threading
import time
import uuid

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from opentelemetry import trace

from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.intelligence import router as intelligence_router
from app.api.routes.operations import router as operations_router
from app.api.routes.projects import router as projects_router
from app.api.routes.telemetry import router as telemetry_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, correlation_id_ctx
from app.core.observability import BackgroundTaskTracker, MetricsRegistry
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.telemetry import configure_otel, current_traceparent, shutdown_otel
from app.database.session import DatabaseManager
from app.services.alert_evaluator import evaluate_all_rules
from app.services.sli_aggregator import aggregate_hourly_sli_buckets
from app.services.telemetry_client import TelemetryManager

logger = logging.getLogger(__name__)
_CORR_ID_RE = re.compile(r"^[A-Za-z0-9\-_]{1,64}$")


def _run_sync_evaluation(
    db_manager: DatabaseManager,
    telemetry_manager: TelemetryManager,
    stop_event: threading.Event,
    metrics: MetricsRegistry | None = None,
    tracker: BackgroundTaskTracker | None = None,
) -> None:
    session = db_manager.create_session()
    try:
        if get_settings().sli_rollup_enabled and not stop_event.is_set():
            if tracker is not None:
                tracker.mark_running("sli_aggregator")
            agg_start = time.monotonic()
            try:
                aggregate_hourly_sli_buckets(
                    db=session,
                    ch_client=telemetry_manager.clickhouse,
                    lookback_hours=72,
                )
                agg_elapsed = time.monotonic() - agg_start
                if tracker is not None:
                    tracker.record_success("sli_aggregator", agg_elapsed, lag_seconds=0.0)
                if metrics is not None:
                    metrics.inc_counter("nexus_sli_aggregations_total", {"outcome": "ok"})
                    metrics.observe_histogram("nexus_sli_aggregation_duration_seconds", agg_elapsed)
                    metrics.set_gauge("nexus_sli_aggregation_lag_seconds", 0.0)
            except Exception as exc:
                agg_elapsed = time.monotonic() - agg_start
                if tracker is not None:
                    tracker.record_failure("sli_aggregator", agg_elapsed, type(exc).__name__)
                if metrics is not None:
                    metrics.inc_counter("nexus_sli_aggregations_total", {"outcome": "error"})
                logger.warning(
                    "Background SLI hourly rollup failed: %s",
                    type(exc).__name__,
                    extra={"event": "sli_aggregation_failed"},
                )
                session.rollback()

        if tracker is not None:
            tracker.mark_running("alert_evaluator")
        eval_start = time.monotonic()
        summary = evaluate_all_rules(
            db=session,
            ch_client=telemetry_manager.clickhouse,
            stop_event=stop_event,
        )
        eval_elapsed = time.monotonic() - eval_start
        if tracker is not None:
            tracker.record_success("alert_evaluator", eval_elapsed, lag_seconds=0.0)
        if metrics is not None:
            metrics.inc_counter("nexus_alert_evaluations_total", {"outcome": "ok"})
            metrics.observe_histogram("nexus_alert_evaluation_duration_seconds", eval_elapsed)
            metrics.inc_counter(
                "nexus_alert_rules_evaluated_total",
                amount=float(summary.get("evaluated_rules", 0)),
            )
            metrics.inc_counter(
                "nexus_alerts_fired_total",
                amount=float(summary.get("firing_count", 0)),
            )
    except Exception as exc:
        eval_elapsed = time.monotonic() - eval_start if "eval_start" in locals() else 0.0
        if tracker is not None:
            tracker.record_failure("alert_evaluator", eval_elapsed, type(exc).__name__)
        if metrics is not None:
            metrics.inc_counter("nexus_alert_evaluations_total", {"outcome": "error"})
        logger.warning(
            "Background alert evaluation failed: %s",
            type(exc).__name__,
            extra={"event": "alert_evaluation_failed"},
        )
        session.rollback()
    finally:
        session.close()


async def _alert_evaluation_loop(
    db_manager: DatabaseManager,
    telemetry_manager: TelemetryManager,
    interval_sec: int,
    stop_event: threading.Event,
    metrics: MetricsRegistry | None = None,
    tracker: BackgroundTaskTracker | None = None,
) -> None:
    """Periodic background alert evaluator (never runs in test env)."""
    while not stop_event.is_set():
        await asyncio.sleep(interval_sec)
        if stop_event.is_set() or not db_manager.configured:
            continue
        await asyncio.to_thread(
            _run_sync_evaluation,
            db_manager,
            telemetry_manager,
            stop_event,
            metrics,
            tracker,
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and graceful bounded shutdown of database, telemetry, and evaluator."""
    settings: Settings = app.state.settings
    metrics: MetricsRegistry = app.state.metrics
    tracker: BackgroundTaskTracker = app.state.task_tracker
    db_manager = DatabaseManager(
        database_url=settings.resolve_database_url(),
        echo=settings.database_echo,
        metrics=metrics,
    )
    telemetry_manager = TelemetryManager(settings=settings, metrics=metrics)
    stop_event = threading.Event()
    app.state.db = db_manager
    app.state.telemetry = telemetry_manager
    app.state.eval_stop_event = stop_event

    eval_task: asyncio.Task[None] | None = None
    if (
        settings.nexus_env != "test"
        and settings.alert_evaluation_enabled
        and db_manager.configured
        and telemetry_manager.clickhouse.configured
    ):
        tracker.mark_running("alert_evaluator")
        if settings.sli_rollup_enabled:
            tracker.mark_running("sli_aggregator")
        eval_task = asyncio.create_task(
            _alert_evaluation_loop(
                db_manager,
                telemetry_manager,
                settings.alert_evaluation_interval_sec,
                stop_event,
                metrics,
                tracker,
            )
        )

    try:
        yield
    finally:
        stop_event.set()
        tracker.mark_stopped("alert_evaluator")
        tracker.mark_stopped("sli_aggregator")
        if eval_task is not None:
            eval_task.cancel()
            try:
                await asyncio.wait_for(eval_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        shutdown_otel(getattr(app.state, "otel_provider", None))
        telemetry_manager.close()
        db_manager.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the NEXUS FastAPI application instance."""
    resolved_settings = settings or get_settings()
    resolved_settings.validate_security_config()
    configure_logging(
        resolved_settings.nexus_log_level,
        service_name=resolved_settings.otel_service_name,
        environment=resolved_settings.nexus_env,
    )

    app = FastAPI(
        title=resolved_settings.nexus_api_title,
        version=resolved_settings.nexus_api_version,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.rate_limiter = SlidingWindowRateLimiter()
    app.state.metrics = MetricsRegistry(metrics_dir=resolved_settings.nexus_metrics_dir)
    app.state.task_tracker = BackgroundTaskTracker()

    @app.middleware("http")
    async def observability_and_security_middleware(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        incoming_corr = (
            request.headers.get("x-correlation-id", "").strip()
            or request.headers.get("x-request-id", "").strip()
        )
        corr_id = (
            incoming_corr
            if incoming_corr and _CORR_ID_RE.match(incoming_corr)
            else uuid.uuid4().hex
        )
        token = correlation_id_ctx.set(corr_id)
        span = trace.get_current_span()
        if span is not None and span.is_recording():
            span.set_attribute("correlation.id", corr_id)

        started = time.monotonic()
        status_code = 500
        try:
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > resolved_settings.max_request_bytes:
                        status_code = status.HTTP_413_CONTENT_TOO_LARGE
                        response = JSONResponse(
                            status_code=status_code,
                            content={
                                "error": {
                                    "code": "payload_too_large",
                                    "message": "Request payload exceeds maximum allowed size.",
                                }
                            },
                        )
                        return response
                except ValueError:
                    pass

            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            response.headers["X-Correlation-ID"] = corr_id
            tp = current_traceparent()
            if tp is not None:
                response.headers["traceparent"] = tp
            return response
        finally:
            elapsed = max(0.0, time.monotonic() - started)
            route_obj = request.scope.get("route")
            route_path = getattr(route_obj, "path", None) or "unmatched"
            app.state.metrics.record_http_request(
                method=request.method,
                route=route_path,
                status_code=status_code,
                duration_seconds=elapsed,
            )
            correlation_id_ctx.reset(token)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(projects_router)
    app.include_router(telemetry_router)
    app.include_router(operations_router)
    app.include_router(intelligence_router)
    app.state.otel_provider = configure_otel(app, resolved_settings)

    return app


app = create_app()

