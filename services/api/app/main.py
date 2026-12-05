"""FastAPI application entrypoint and factory for NEXUS Core API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.health import router as health_router
from app.api.routes.projects import router as projects_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.session import DatabaseManager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown of database resources."""
    settings: Settings = app.state.settings
    db_manager = DatabaseManager(
        database_url=settings.resolve_database_url(),
        echo=settings.database_echo,
    )
    app.state.db = db_manager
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

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(projects_router)

    return app


app = create_app()

