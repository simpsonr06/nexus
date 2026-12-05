"""Project API request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

ProjectEnvironment = Literal["production", "staging", "development", "test"]


class ProjectCreate(BaseModel):
    """Payload to register a new project in NEXUS."""

    name: str = Field(min_length=1, max_length=120, examples=["checkout-service"])
    description: str | None = Field(default=None, max_length=1000)
    environment: ProjectEnvironment = Field(default="production")
    organisation_id: uuid.UUID | None = Field(
        default=None,
        description="Placeholder for future multi-tenant organisation scoping.",
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Strip whitespace and reject blank project names."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project name must not be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        """Normalize empty descriptions to None."""
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ProjectRead(BaseModel):
    """Serialized project representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organisation_id: uuid.UUID | None
    name: str
    description: str | None
    environment: str
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    """Paginated list of projects."""

    items: list[ProjectRead]
    total: int
    limit: int
    offset: int

