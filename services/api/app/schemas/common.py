"""Common API response schemas."""

from __future__ import annotations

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

