"""Health, readiness, and API metadata endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import Settings
from app.core.security import require_roles
from app.database.session import DatabaseManager
from app.schemas.common import ApiInfoResponse, HealthResponse, ReadinessChecks, ReadinessResponse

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

