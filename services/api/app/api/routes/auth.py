"""Authentication and Admin user-management API routes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.core.rate_limit import rate_limit
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    get_current_user,
    hash_password,
    hash_refresh_token,
    require_roles,
    verify_password,
)
from app.database.models.identity import RefreshToken, User
from app.database.session import get_db
from app.schemas.auth import (
    LoginRequest,
    RefreshTokenRequest,
    TokenPairResponse,
    UserListResponse,
    UserRead,
    UserRegisterRequest,
    UserRoleUpdateRequest,
)

router = APIRouter(prefix="/api/v1", tags=["auth"])

_MAX_FAILED_ATTEMPTS = 5
_LOCKOUT_MINUTES = 15


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _issue_session_tokens(user: User, settings: Settings, db: Session) -> TokenPairResponse:
    access_token = create_access_token(user, settings)
    raw_refresh = generate_refresh_token()
    now = _utc_now()
    refresh_row = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=now + timedelta(days=settings.jwt_refresh_ttl_days),
        created_at=now,
    )
    db.add(refresh_row)
    db.commit()
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in_seconds=settings.jwt_access_ttl_minutes * 60,
        user=UserRead.model_validate(user),
    )


@router.post(
    "/auth/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("auth_register", max_requests=20, window_seconds=60))],
)
def register_user(
    payload: UserRegisterRequest,
    db: Session = Depends(get_db),
) -> User:
    """Register a user. First user bootstraps as 'admin'; all subsequent public signups are 'viewer'."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        )

    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('nexus:bootstrap_first_admin'))"))

    user_count = db.scalar(select(func.count()).select_from(User)) or 0
    assigned_role = "admin" if user_count == 0 else "viewer"

    user = User(
        email=payload.email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=assigned_role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post(
    "/auth/login",
    response_model=TokenPairResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limit("auth_login", max_requests=20, window_seconds=60))],
)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenPairResponse:
    """Authenticate with email/password, enforcing brute-force lockout."""
    user = db.scalar(select(User).where(User.email == payload.email))
    now = _utc_now()

    if user is not None and user.locked_until is not None:
        if _ensure_aware(user.locked_until) > now:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Account temporarily locked due to repeated failed login attempts.",
            )
        user.locked_until = None
        user.failed_login_attempts = 0

    if user is None or not verify_password(payload.password, user.password_hash):
        if user is not None:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= _MAX_FAILED_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=_LOCKOUT_MINUTES)
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled.",
        )

    user.failed_login_attempts = 0
    user.locked_until = None
    settings: Settings = request.app.state.settings
    return _issue_session_tokens(user, settings, db)


@router.post(
    "/auth/refresh",
    response_model=TokenPairResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limit("auth_refresh", max_requests=30, window_seconds=60))],
)
def refresh_session(
    payload: RefreshTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenPairResponse:
    """Rotate a valid refresh token and revoke reused tokens."""
    token_hash = hash_refresh_token(payload.refresh_token)
    stored = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    now = _utc_now()

    if stored is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    if stored.revoked_at is not None:
        # Refresh token reuse detected -> revoke all active sessions for user
        active_tokens = list(
            db.scalars(
                select(RefreshToken).where(
                    RefreshToken.user_id == stored.user_id,
                    RefreshToken.revoked_at.is_(None),
                )
            ).all()
        )
        for t in active_tokens:
            t.revoked_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked.",
        )

    if _ensure_aware(stored.expires_at) <= now:
        stored.revoked_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired.",
        )

    user = db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive.",
        )

    settings: Settings = request.app.state.settings
    new_access = create_access_token(user, settings)
    new_raw_refresh = generate_refresh_token()
    new_refresh = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(new_raw_refresh),
        expires_at=now + timedelta(days=settings.jwt_refresh_ttl_days),
        created_at=now,
    )
    db.add(new_refresh)
    db.flush()

    stored.revoked_at = now
    stored.replaced_by_id = new_refresh.id
    db.commit()

    return TokenPairResponse(
        access_token=new_access,
        refresh_token=new_raw_refresh,
        expires_in_seconds=settings.jwt_access_ttl_minutes * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    payload: RefreshTokenRequest,
    db: Session = Depends(get_db),
) -> None:
    """Revoke the provided refresh token on logout."""
    token_hash = hash_refresh_token(payload.refresh_token)
    stored = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    if stored is not None and stored.revoked_at is None:
        stored.revoked_at = _utc_now()
        db.commit()


@router.get("/auth/me", response_model=UserRead, status_code=status.HTTP_200_OK)
def get_me(current_user: User = Depends(get_current_user)) -> User:
    """Return the currently authenticated user."""
    return current_user


@router.get(
    "/users",
    response_model=UserListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin"))],
)
def list_users(db: Session = Depends(get_db)) -> UserListResponse:
    """Admin-only: list all registered platform users."""
    total = db.scalar(select(func.count()).select_from(User)) or 0
    items = list(db.scalars(select(User).order_by(User.created_at.asc())).all())
    return UserListResponse(
        items=[UserRead.model_validate(u) for u in items],
        total=total,
    )


@router.patch(
    "/users/{user_id}/role",
    response_model=UserRead,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin"))],
)
def update_user_role(
    user_id: uuid.UUID,
    payload: UserRoleUpdateRequest,
    db: Session = Depends(get_db),
) -> User:
    """Admin-only: update a user's role or active status."""
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User '{user_id}' was not found.")
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    db.commit()
    db.refresh(user)
    return user

