"""Alerting, Incident Lifecycle, SLO, and Investigation API routes."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.rate_limit import rate_limit
from app.core.security import require_roles
from app.database.models.alerting import AlertEvent, AlertRule, SloDefinition
from app.database.models.deployment import Deployment
from app.database.models.identity import User
from app.database.models.incident import Incident, IncidentEvent
from app.database.session import get_db
from app.schemas.intelligence import (
    AlertEvaluationSummary,
    AlertEventListResponse,
    AlertEventRead,
    AlertRuleCreate,
    AlertRuleListResponse,
    AlertRuleRead,
    AlertRuleUpdate,
    IncidentDetailResponse,
    IncidentEventRead,
    IncidentInvestigationResponse,
    IncidentNoteCreate,
    IncidentUpdate,
    SloCreate,
    SloListResponse,
    SloRead,
    SloStatusResponse,
)
from app.schemas.operations import DeploymentRead, IncidentRead
from app.services.alert_evaluator import (
    VALID_TRANSITIONS,
    build_investigation_report,
    compute_slo_status,
    evaluate_all_rules,
)
from app.services.telemetry_client import TelemetryManager, get_telemetry_manager

router = APIRouter(prefix="/api/v1", tags=["intelligence"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# --- Alert Rules & Evaluation ---


@router.post(
    "/alerts/rules",
    response_model=AlertRuleRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("admin"))],
)
def create_alert_rule(payload: AlertRuleCreate, db: Session = Depends(get_db)) -> AlertRule:
    """Create a threshold-based alert rule."""
    rule = AlertRule(**payload.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


@router.get(
    "/alerts/rules",
    response_model=AlertRuleListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def list_alert_rules(db: Session = Depends(get_db)) -> AlertRuleListResponse:
    """List configured alert rules."""
    total = db.scalar(select(func.count()).select_from(AlertRule)) or 0
    items = list(db.scalars(select(AlertRule).order_by(AlertRule.created_at.desc())).all())
    return AlertRuleListResponse(
        items=[AlertRuleRead.model_validate(r) for r in items],
        total=total,
    )


@router.patch(
    "/alerts/rules/{rule_id}",
    response_model=AlertRuleRead,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin"))],
)
def update_alert_rule(
    rule_id: uuid.UUID, payload: AlertRuleUpdate, db: Session = Depends(get_db)
) -> AlertRule:
    """Enable/disable or tune an alert rule."""
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise NotFoundError(f"Alert rule '{rule_id}' was not found.")
    for field, value in payload.model_dump(exclude_none=True).items():
        setattr(rule, field, value)
    db.commit()
    db.refresh(rule)
    return rule


@router.post(
    "/alerts/evaluate",
    response_model=AlertEvaluationSummary,
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(require_roles("admin", "operator")),
        Depends(rate_limit("alerts_evaluate", max_requests=10, window_seconds=60)),
    ],
)
def trigger_alert_evaluation(
    db: Session = Depends(get_db),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> AlertEvaluationSummary:
    """Evaluate all enabled alert rules against real ClickHouse telemetry."""
    summary = evaluate_all_rules(db=db, ch_client=telemetry.clickhouse)
    return AlertEvaluationSummary(**summary)


@router.get(
    "/alerts/events",
    response_model=AlertEventListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def list_alert_events(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> AlertEventListResponse:
    """List recent alert firing and resolution events."""
    total = db.scalar(select(func.count()).select_from(AlertEvent)) or 0
    items = list(
        db.scalars(select(AlertEvent).order_by(AlertEvent.fired_at.desc()).limit(limit)).all()
    )
    return AlertEventListResponse(
        items=[AlertEventRead.model_validate(e) for e in items],
        total=total,
    )


# --- Incident Lifecycle & Investigation ---


@router.get(
    "/incidents/{incident_id}",
    response_model=IncidentDetailResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_incident_detail(
    incident_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    """Return full incident details, timeline, linked alerts, and recent deployments."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' was not found.")

    timeline = list(
        db.scalars(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.created_at.asc())
        ).all()
    )
    alerts = list(
        db.scalars(
            select(AlertEvent)
            .where(AlertEvent.incident_id == incident_id)
            .order_by(AlertEvent.fired_at.desc())
        ).all()
    )
    deployments = list(
        db.scalars(
            select(Deployment)
            .where(Deployment.service_name == incident.service_name)
            .order_by(Deployment.deployed_at.desc())
            .limit(5)
        ).all()
    )

    return IncidentDetailResponse(
        incident=IncidentRead.model_validate(incident),
        acknowledged_at=incident.acknowledged_at,
        resolved_at=incident.resolved_at,
        resolution_notes=incident.resolution_notes,
        rule_id=incident.rule_id,
        timeline=[IncidentEventRead.model_validate(t) for t in timeline],
        alerts=[AlertEventRead.model_validate(a) for a in alerts],
        recent_deployments=[DeploymentRead.model_validate(d) for d in deployments],
    )


@router.patch("/incidents/{incident_id}", response_model=IncidentRead, status_code=status.HTTP_200_OK)
def transition_incident(
    incident_id: uuid.UUID,
    payload: IncidentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "operator")),
) -> Incident:
    """Transition incident lifecycle state with validation and authenticated actor logging."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' was not found.")

    if payload.status == incident.status:
        return incident

    allowed = VALID_TRANSITIONS.get(incident.status, set())
    if payload.status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid transition from '{incident.status}' to '{payload.status}'.",
        )

    now = _utc_now()
    prev_status = incident.status
    incident.status = payload.status
    incident.updated_at = now

    if payload.status == "investigating" and incident.acknowledged_at is None:
        incident.acknowledged_at = now
    if payload.status == "resolved":
        incident.resolved_at = now
        if payload.resolution_notes:
            incident.resolution_notes = payload.resolution_notes
        open_alerts = list(
            db.scalars(
                select(AlertEvent).where(
                    AlertEvent.incident_id == incident.id,
                    AlertEvent.status == "firing",
                )
            ).all()
        )
        for alert in open_alerts:
            alert.status = "resolved"
            alert.resolved_at = now

    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="status_changed",
            actor=current_user.email,
            message=f"Status transitioned from '{prev_status}' to '{payload.status}'.",
            metadata_json={"from": prev_status, "to": payload.status, "user_id": str(current_user.id)},
            created_at=now,
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


@router.post(
    "/incidents/{incident_id}/notes",
    response_model=IncidentEventRead,
    status_code=status.HTTP_201_CREATED,
)
def add_incident_note(
    incident_id: uuid.UUID,
    payload: IncidentNoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "operator")),
) -> IncidentEvent:
    """Append an engineer note to an incident timeline using authenticated actor."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' was not found.")

    note = IncidentEvent(
        incident_id=incident.id,
        event_type="note",
        actor=current_user.email,
        message=payload.message,
        metadata_json={"user_id": str(current_user.id)},
        created_at=_utc_now(),
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


@router.get(
    "/incidents/{incident_id}/investigation",
    response_model=IncidentInvestigationResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_incident_investigation(
    incident_id: uuid.UUID,
    window_minutes: int = Query(default=30, ge=5, le=1440),
    db: Session = Depends(get_db),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> IncidentInvestigationResponse:
    """Generate an evidence-backed root cause investigation report."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' was not found.")

    report = build_investigation_report(
        incident=incident,
        db=db,
        ch_client=telemetry.clickhouse,
        window_minutes=window_minutes,
    )
    return IncidentInvestigationResponse(**report)


# --- SLOs & Error Budgets ---


@router.post(
    "/slos",
    response_model=SloRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles("admin"))],
)
def create_slo(payload: SloCreate, db: Session = Depends(get_db)) -> SloDefinition:
    """Create a Service Level Objective definition."""
    if payload.sli_type == "latency" and payload.latency_threshold_ms is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="latency_threshold_ms is required when sli_type='latency'.",
        )
    slo = SloDefinition(**payload.model_dump())
    db.add(slo)
    db.commit()
    db.refresh(slo)
    return slo


@router.get(
    "/slos",
    response_model=SloListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def list_slos(db: Session = Depends(get_db)) -> SloListResponse:
    """List defined SLOs."""
    total = db.scalar(select(func.count()).select_from(SloDefinition)) or 0
    items = list(db.scalars(select(SloDefinition).order_by(SloDefinition.created_at.desc())).all())
    return SloListResponse(
        items=[SloRead.model_validate(s) for s in items],
        total=total,
    )


@router.get(
    "/slos/{slo_id}/status",
    response_model=SloStatusResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_roles("admin", "operator", "viewer"))],
)
def get_slo_status(
    slo_id: uuid.UUID,
    db: Session = Depends(get_db),
    telemetry: TelemetryManager = Depends(get_telemetry_manager),
) -> SloStatusResponse:
    """Compute live SLI compliance and remaining error budget for an SLO."""
    slo = db.get(SloDefinition, slo_id)
    if slo is None:
        raise NotFoundError(f"SLO '{slo_id}' was not found.")
    result = compute_slo_status(slo=slo, ch_client=telemetry.clickhouse, db=db)
    return SloStatusResponse(
        **{**result, "slo": SloRead.model_validate(slo)},
    )

