"""Alerting and SLO ORM models."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AlertRule(Base):
    """Threshold-based alert rule evaluated against real ClickHouse telemetry."""

    __tablename__ = "alert_rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    window_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="sev2")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    min_samples: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)


class AlertEvent(Base):
    """Recorded alert firing/resolution event linked to a rule and optional incident."""

    __tablename__ = "alert_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="firing")
    observed_value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    sample_trace_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    fired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SloDefinition(Base):
    """Service Level Objective definition for availability or latency."""

    __tablename__ = "slo_definitions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    sli_type: Mapped[str] = mapped_column(String(24), nullable=False, default="availability")
    target_percentage: Mapped[float] = mapped_column(Float, nullable=False, default=99.0)
    latency_threshold_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    min_samples: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)


class SliHourlyBucket(Base):
    """Deterministic hourly SLI rollup persisted in PostgreSQL beyond raw 72h ClickHouse TTL."""

    __tablename__ = "sli_hourly_buckets"
    __table_args__ = (
        UniqueConstraint(
            "service_name",
            "bucket_start",
            name="uq_sli_hourly_bucket_service_start",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    service_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    total_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_sum_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    latency_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_histogram: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    aggregated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)

