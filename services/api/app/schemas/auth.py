"""Authentication and user management schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

UserRole = Literal["admin", "operator", "viewer"]


class UserRegisterRequest(BaseModel):
    """User registration payload."""

    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
            raise ValueError("Invalid email address format.")
        return cleaned


class LoginRequest(BaseModel):
    """Email and password login payload."""

    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class RefreshTokenRequest(BaseModel):
    """Refresh or logout token payload."""

    refresh_token: str = Field(min_length=16, max_length=512)


class UserRead(BaseModel):
    """Public user representation (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class TokenPairResponse(BaseModel):
    """Access + refresh token response."""

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in_seconds: int
    user: UserRead


class UserListResponse(BaseModel):
    """Admin user list response."""

    items: list[UserRead]
    total: int


class UserRoleUpdateRequest(BaseModel):
    """Admin-only role/active update payload."""

    role: UserRole | None = None
    is_active: bool | None = None

