"""Deployments and incidents API routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, TelemetryStorageUnavailableError
from app.core.security import get_current_user, require_roles
from app.database.models.deployment import Deployment
from app.database.models.identity import User
from app.database.models.incident import Incident, IncidentEvent
from app.database.session import get_db
from app.schemas.operations import (
    DeploymentCorrelationResponse,
    DeploymentCreate,
    DeploymentListResponse,
    DeploymentRead,
    DeploymentWindowStats,
    IncidentCreate,
    IncidentListResponse,
    IncidentRead,
)
from app.services.telemetry_client import TelemetryManager, get_telemetry_manager

router = APIRouter(prefix="/api/v1", tags=["operations"])


@router.post(
    "/deployments",
    response_model=DeploymentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("admin", "operator"))],
)
def create_deployment(
    payload: DeploymentCreate,
    db: Session = Depends(get_db),
) -> Deployment:
    """Record a service deployment marker."""
    deployment = Deployment(**payload.model_dump())
    db.add(deployment)
    db.commit()
    db.refresh(deployment)
    return deployment


@router.get(
    "/deployments",
    response_model=DeploymentListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def list_deployments(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DeploymentListResponse:
    """List recorded deployments ordered by newest first."""
    total = db.scalar(select(func.count()).select_from(Deployment)) or 0
    items = list(
        db.scalars(
            select(Deployment).order_by(Deployment.deployed_at.desc()).offset(offset).limit(limit)
        ).all()
    )
    return DeploymentListResponse(
        items=[DeploymentRead.model_validate(item) for item in items],
        total=total,
    )


@router.get(
    "/deployments/{deployment_id}/telemetry",
    response_model=DeploymentCorrelationResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_deployment_telemetry_correlation(
    deployment_id: uuid.UUID,
    window_minutes: int = Query(default=30, ge=5, le=1440),
    db: Session = Depends(get_db),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> DeploymentCorrelationResponse:
    """Associate a deployment timestamp with before/after ClickHouse telemetry."""
    deployment = db.get(Deployment, deployment_id)
    if deployment is None:
        raise NotFoundError(f"Deployment '{deployment_id}' was not found.")

    note = (
        "Temporal correlation compares spans before and after deployed_at; "
        "it does not establish causation."
    )
    try:
        window = telemetry.clickhouse.get_deployment_window(
            service_name=deployment.service_name,
            deployed_at_iso=deployment.deployed_at.isoformat(),
            window_minutes=window_minutes,
        )
        return DeploymentCorrelationResponse(
            deployment=DeploymentRead.model_validate(deployment),
            window_minutes=window_minutes,
            telemetry_status="ok",
            before=DeploymentWindowStats(**window["before"]),
            after=DeploymentWindowStats(**window["after"]),
            correlation_note=note,
        )
    except TelemetryStorageUnavailableError:
        return DeploymentCorrelationResponse(
            deployment=DeploymentRead.model_validate(deployment),
            window_minutes=window_minutes,
            telemetry_status="unavailable",
            before=None,
            after=None,
            correlation_note=note,
        )


@router.post(
    "/incidents",
    response_model=IncidentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_incident(
    payload: IncidentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "operator")),
) -> Incident:
    """Create a tracked reliability incident."""
    incident = Incident(**payload.model_dump())
    db.add(incident)
    db.flush()
    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="created",
            actor=current_user.email,
            message=f"Incident '{incident.title}' logged by {current_user.email}.",
            metadata_json={"severity": incident.severity, "user_id": str(current_user.id)},
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


@router.get(
    "/incidents",
    response_model=IncidentListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def list_incidents(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> IncidentListResponse:
    """List tracked incidents ordered by newest first."""
    total = db.scalar(select(func.count()).select_from(Incident)) or 0
    items = list(
        db.scalars(
            select(Incident).order_by(Incident.created_at.desc()).offset(offset).limit(limit)
        ).all()
    )
    return IncidentListResponse(
        items=[IncidentRead.model_validate(item) for item in items],
        total=total,
    )

