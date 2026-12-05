"""Schemas for deployments and incidents endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field


class DeploymentCreate(BaseModel):
    """Payload to record a service deployment."""

    service_name: str = Field(min_length=1, max_length=120)
    environment: Literal["production", "staging", "development", "test"] = "production"
    version: str = Field(min_length=1, max_length=64)
    commit_sha: str | None = Field(default=None, max_length=40)
    repository: str | None = Field(default=None, max_length=200)
    status: Literal["succeeded", "failed", "in_progress", "rolled_back"] = "succeeded"
    notes: str | None = Field(default=None, max_length=1000)


class DeploymentRead(BaseModel):
    """Serialized deployment record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    service_name: str
    environment: str
    version: str
    commit_sha: str | None
    repository: str | None
    status: str
    notes: str | None
    deployed_at: datetime


class DeploymentListResponse(BaseModel):
    """Paginated list of deployments."""

    items: list[DeploymentRead]
    total: int


class DeploymentWindowStats(BaseModel):
    """Telemetry rollup for a deployment comparison window."""

    span_count: int
    error_count: int
    avg_duration_ms: float


class DeploymentCorrelationResponse(BaseModel):
    """Temporal correlation between a deployment and ClickHouse telemetry."""

    deployment: DeploymentRead
    window_minutes: int
    telemetry_status: Literal["ok", "unavailable"]
    before: DeploymentWindowStats | None = None
    after: DeploymentWindowStats | None = None
    correlation_note: str


class IncidentCreate(BaseModel):
    """Payload to create an incident record."""

    title: str = Field(min_length=1, max_length=200)
    service_name: str = Field(min_length=1, max_length=120)
    severity: Literal["sev1", "sev2", "sev3", "sev4"] = "sev2"
    status: Literal["open", "investigating", "mitigated", "resolved"] = "open"
    summary: str | None = Field(default=None, max_length=2000)
    related_trace_id: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{32}$")


class IncidentRead(BaseModel):
    """Serialized incident record."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    service_name: str
    severity: str
    status: str
    summary: str | None
    related_trace_id: str | None
    created_at: datetime
    updated_at: datetime


class IncidentListResponse(BaseModel):
    """Paginated list of incidents."""

    items: list[IncidentRead]
    total: int

