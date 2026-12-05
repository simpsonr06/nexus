"""FastAPI application entrypoint and factory for NEXUS Core API."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
import threading

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.intelligence import router as intelligence_router
from app.api.routes.operations import router as operations_router
from app.api.routes.projects import router as projects_router
from app.api.routes.telemetry import router as telemetry_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.rate_limit import SlidingWindowRateLimiter
from app.database.session import DatabaseManager
from app.services.alert_evaluator import evaluate_all_rules
from app.services.sli_aggregator import aggregate_hourly_sli_buckets
from app.services.telemetry_client import TelemetryManager

logger = logging.getLogger(__name__)


def _run_sync_evaluation(
    db_manager: DatabaseManager,
    telemetry_manager: TelemetryManager,
    stop_event: threading.Event,
) -> None:
    session = db_manager.create_session()
    try:
        if get_settings().sli_rollup_enabled and not stop_event.is_set():
            try:
                aggregate_hourly_sli_buckets(
                    db=session,
                    ch_client=telemetry_manager.clickhouse,
                    lookback_hours=72,
                )
            except Exception as exc:
                logger.warning("Background SLI hourly rollup failed: %s", type(exc).__name__)
                session.rollback()
        evaluate_all_rules(
            db=session,
            ch_client=telemetry_manager.clickhouse,
            stop_event=stop_event,
        )
    except Exception as exc:
        logger.warning("Background alert evaluation failed: %s", type(exc).__name__)
        session.rollback()
    finally:
        session.close()


async def _alert_evaluation_loop(
    db_manager: DatabaseManager,
    telemetry_manager: TelemetryManager,
    interval_sec: int,
    stop_event: threading.Event,
) -> None:
    """Periodic background alert evaluator (never runs in test env)."""
    while not stop_event.is_set():
        await asyncio.sleep(interval_sec)
        if stop_event.is_set() or not db_manager.configured:
            continue
        await asyncio.to_thread(
            _run_sync_evaluation, db_manager, telemetry_manager, stop_event
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and graceful bounded shutdown of database, telemetry, and evaluator."""
    settings: Settings = app.state.settings
    db_manager = DatabaseManager(
        database_url=settings.resolve_database_url(),
        echo=settings.database_echo,
    )
    telemetry_manager = TelemetryManager(settings=settings)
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
        eval_task = asyncio.create_task(
            _alert_evaluation_loop(
                db_manager,
                telemetry_manager,
                settings.alert_evaluation_interval_sec,
                stop_event,
            )
        )

    try:
        yield
    finally:
        stop_event.set()
        if eval_task is not None:
            eval_task.cancel()
            try:
                await asyncio.wait_for(eval_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        telemetry_manager.close()
        db_manager.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the NEXUS FastAPI application instance."""
    resolved_settings = settings or get_settings()
    resolved_settings.validate_security_config()
    configure_logging(resolved_settings.nexus_log_level)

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

    @app.middleware("http")
    async def enforce_size_and_security_headers(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > resolved_settings.max_request_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={
                            "error": {
                                "code": "payload_too_large",
                                "message": "Request payload exceeds maximum allowed size.",
                            }
                        },
                    )
            except ValueError:
                pass

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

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

    return app


app = create_app()

