"""FastAPI application entrypoint and factory for NEXUS Core API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.routes.operations import router as operations_router
from app.api.routes.projects import router as projects_router
from app.api.routes.telemetry import router as telemetry_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.session import DatabaseManager
from app.services.telemetry_client import TelemetryManager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown of database and telemetry clients."""
    settings: Settings = app.state.settings
    db_manager = DatabaseManager(
        database_url=settings.resolve_database_url(),
        echo=settings.database_echo,
    )
    app.state.db = db_manager
    app.state.telemetry = TelemetryManager(settings=settings)
    try:
        yield
    finally:
        db_manager.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the NEXUS FastAPI application instance."""
    resolved_settings = settings or get_settings()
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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(projects_router)
    app.include_router(telemetry_router)
    app.include_router(operations_router)

    return app


app = create_app()

