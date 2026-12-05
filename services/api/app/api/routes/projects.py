"""Project management API routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.security import require_roles
from app.database.models.project import Project
from app.database.session import get_db
from app.schemas.project import ProjectCreate, ProjectListResponse, ProjectRead

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("admin"))],
)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
) -> Project:
    """Register a new project."""
    project = Project(
        name=payload.name,
        description=payload.description,
        environment=payload.environment,
        organisation_id=payload.organisation_id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get(
    "",
    response_model=ProjectListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def list_projects(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ProjectListResponse:
    """List registered projects with pagination."""
    total = db.scalar(select(func.count()).select_from(Project)) or 0
    items = list(
        db.scalars(
            select(Project)
            .order_by(Project.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return ProjectListResponse(
        items=[ProjectRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{project_id}",
    response_model=ProjectRead,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_project(
    project_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> Project:
    """Retrieve a single project by UUID."""
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"Project '{project_id}' was not found.")
    return project

