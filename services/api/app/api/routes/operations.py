"""Deployments and incidents API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.deployment import Deployment
from app.database.models.incident import Incident
from app.database.session import get_db
from app.schemas.operations import (
    DeploymentCreate,
    DeploymentListResponse,
    DeploymentRead,
    IncidentCreate,
    IncidentListResponse,
    IncidentRead,
)

router = APIRouter(prefix="/api/v1", tags=["operations"])


@router.post("/deployments", response_model=DeploymentRead, status_code=status.HTTP_201_CREATED)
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


@router.get("/deployments", response_model=DeploymentListResponse, status_code=status.HTTP_200_OK)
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


@router.post("/incidents", response_model=IncidentRead, status_code=status.HTTP_201_CREATED)
def create_incident(
    payload: IncidentCreate,
    db: Session = Depends(get_db),
) -> Incident:
    """Create a tracked reliability incident."""
    incident = Incident(**payload.model_dump())
    db.add(incident)
    db.commit()
    db.refresh(incident)
    return incident


@router.get("/incidents", response_model=IncidentListResponse, status_code=status.HTTP_200_OK)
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
