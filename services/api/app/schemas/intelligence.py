"""Schemas for Alerting, Incident Lifecycle, SLOs, and Investigation."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.operations import DeploymentRead, IncidentRead

MetricType = Literal["error_rate", "avg_latency_ms", "p95_latency_ms"]
SeverityType = Literal["sev1", "sev2", "sev3", "sev4"]
IncidentStatusType = Literal["open", "investigating", "mitigated", "resolved"]
SliType = Literal["availability", "latency"]


class AlertRuleCreate(BaseModel):
    """Payload to create an alert rule."""

    name: str = Field(min_length=1, max_length=160)
    service_name: str = Field(min_length=1, max_length=120)
    metric_type: MetricType
    threshold: float = Field(gt=0)
    window_minutes: int = Field(default=15, ge=1, le=1440)
    severity: SeverityType = "sev2"
    enabled: bool = True
    cooldown_minutes: int = Field(default=15, ge=1, le=1440)
    min_samples: int | None = Field(default=None, ge=1, le=10000)


class AlertRuleUpdate(BaseModel):
    """Payload to update an alert rule."""

    enabled: bool | None = None
    threshold: float | None = Field(default=None, gt=0)
    window_minutes: int | None = Field(default=None, ge=1, le=1440)
    cooldown_minutes: int | None = Field(default=None, ge=1, le=1440)
    min_samples: int | None = Field(default=None, ge=1, le=10000)


class AlertRuleRead(BaseModel):
    """Serialized alert rule."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    service_name: str
    metric_type: str
    threshold: float
    window_minutes: int
    severity: str
    enabled: bool
    cooldown_minutes: int
    min_samples: int | None = None
    last_evaluated_at: datetime | None
    last_outcome: str | None
    created_at: datetime


class AlertRuleListResponse(BaseModel):
    """List of alert rules."""

    items: list[AlertRuleRead]
    total: int


class AlertEventRead(BaseModel):
    """Serialized alert firing/resolution event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    rule_id: uuid.UUID
    incident_id: uuid.UUID | None
    status: str
    observed_value: float
    threshold: float
    sample_trace_ids: list[str]
    fired_at: datetime
    resolved_at: datetime | None


class AlertEventListResponse(BaseModel):
    """List of alert events."""

    items: list[AlertEventRead]
    total: int


class AlertEvaluationOutcome(BaseModel):
    """Outcome for a single evaluated rule."""

    rule_id: uuid.UUID
    rule_name: str
    service_name: str
    outcome: Literal[
        "ok",
        "firing_new_incident",
        "firing_deduplicated",
        "cooldown_active",
        "insufficient_data",
        "storage_unavailable",
    ]
    observed_value: float | None = None
    threshold: float
    sample_count: int = 0
    min_samples: int = 10
    incident_id: uuid.UUID | None = None


class AlertEvaluationSummary(BaseModel):
    """Summary of an alert evaluation pass."""

    evaluated_rules: int
    firing_count: int
    incidents_created: int
    outcomes: list[AlertEvaluationOutcome]


class IncidentEventRead(BaseModel):
    """Serialized incident timeline event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    event_type: str
    actor: str
    message: str
    metadata_json: dict[str, Any]
    created_at: datetime


class IncidentUpdate(BaseModel):
    """Payload to transition incident lifecycle state."""

    status: IncidentStatusType
    actor: str = Field(default="engineer", min_length=1, max_length=80)
    resolution_notes: str | None = Field(default=None, max_length=2000)


class IncidentNoteCreate(BaseModel):
    """Payload to append a note to an incident timeline."""

    actor: str = Field(default="engineer", min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=2000)


class IncidentDetailResponse(BaseModel):
    """Full incident detail with timeline, alerts, and recent deployments."""

    incident: IncidentRead
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolution_notes: str | None
    rule_id: uuid.UUID | None
    timeline: list[IncidentEventRead]
    alerts: list[AlertEventRead]
    recent_deployments: list[DeploymentRead]


class InvestigationEvidenceSpan(BaseModel):
    """Real ClickHouse span cited in an investigation report."""

    trace_id: str
    span_id: str
    service_name: str
    span_name: str
    start_time: str
    duration_ms: float
    status_message: str


class InvestigationFinding(BaseModel):
    """Verifiable observation from persisted telemetry or metadata."""

    kind: Literal["failing_span", "slow_span", "service_impact", "recent_deployment"]
    summary: str
    reference_id: str


class InvestigationHypothesis(BaseModel):
    """Explicitly labeled hypothesis derived from observed evidence."""

    statement: str
    confidence: Literal["low", "medium", "high"]
    supporting_references: list[str]


class IncidentInvestigationResponse(BaseModel):
    """Evidence-backed investigation report for an incident."""

    incident_id: uuid.UUID
    service_name: str
    telemetry_status: Literal["ok", "unavailable"]
    impacted_services: list[str]
    failing_spans: list[InvestigationEvidenceSpan]
    slowest_spans: list[InvestigationEvidenceSpan]
    recent_deployments: list[DeploymentRead]
    observed_evidence: list[InvestigationFinding]
    hypotheses: list[InvestigationHypothesis]
    disclaimer: str


class SloCreate(BaseModel):
    """Payload to create an SLO definition."""

    name: str = Field(min_length=1, max_length=160)
    service_name: str = Field(min_length=1, max_length=120)
    sli_type: SliType = "availability"
    target_percentage: float = Field(gt=0.0, lt=100.0)
    latency_threshold_ms: float | None = Field(default=None, gt=0)
    window_days: int = Field(default=7, ge=1, le=90)
    min_samples: int | None = Field(default=None, ge=1, le=100000)
    description: str | None = Field(default=None, max_length=1000)


class SloRead(BaseModel):
    """Serialized SLO definition."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    service_name: str
    sli_type: str
    target_percentage: float
    latency_threshold_ms: float | None
    window_days: int
    min_samples: int | None = None
    description: str | None
    created_at: datetime


class SloListResponse(BaseModel):
    """List of SLO definitions."""

    items: list[SloRead]
    total: int


class SloStatusResponse(BaseModel):
    """Computed SLI and error budget status for an SLO."""

    slo: SloRead
    status: Literal["healthy", "at_risk", "breached", "insufficient_data", "unavailable"]
    total_events: int
    good_events: int
    bad_events: int
    sli_percentage: float | None
    error_budget_total: float
    error_budget_remaining: float
    error_budget_remaining_pct: float | None
    burn_rate: float | None
    window_minutes: int
    min_samples: int = 20
    data_source: Literal["raw_clickhouse", "historical_rollup", "hybrid", "unavailable"] = (
        "raw_clickhouse"
    )
    historical_buckets_used: int = 0
