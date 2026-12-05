"""Alert rule evaluation, incident lifecycle transitions, SLO math, and investigation builder."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import threading
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import TelemetryStorageUnavailableError
from app.database.models.alerting import AlertEvent, AlertRule, SloDefinition
from app.database.models.deployment import Deployment
from app.database.models.incident import Incident, IncidentEvent
from app.services.sli_aggregator import query_slo_window_metrics
from app.services.telemetry_client import ClickHouseTelemetryClient

logger = logging.getLogger(__name__)
_EVAL_LOCK = threading.Lock()

VALID_TRANSITIONS: dict[str, set[str]] = {
    "open": {"investigating", "mitigated", "resolved"},
    "investigating": {"mitigated", "resolved"},
    "mitigated": {"investigating", "resolved"},
    "resolved": {"investigating"},
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def evaluate_all_rules(
    db: Session,
    ch_client: ClickHouseTelemetryClient,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Evaluate all enabled alert rules idempotently and transactionally.

    Uses PostgreSQL transaction-scoped advisory locks (`pg_advisory_xact_lock`)
    plus row-level `FOR UPDATE` locking when running on PostgreSQL so multiple
    Uvicorn workers or instances cannot create duplicate incidents for the same
    rule. Falls back to process-local `_EVAL_LOCK` on SQLite for unit tests.
    """
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        return _evaluate_all_rules_locked(
            db=db, ch_client=ch_client, use_pg_locks=True, stop_event=stop_event
        )
    with _EVAL_LOCK:
        return _evaluate_all_rules_locked(
            db=db, ch_client=ch_client, use_pg_locks=False, stop_event=stop_event
        )


def _acquire_pg_rule_lock(db: Session, rule_id: Any) -> None:
    """Acquire a transaction-scoped PostgreSQL advisory lock for a rule."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": f"nexus:alert_rule:{rule_id}"},
    )


def _evaluate_all_rules_locked(
    db: Session,
    ch_client: ClickHouseTelemetryClient,
    use_pg_locks: bool = False,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Evaluate enabled alert rules one-by-one inside isolated transactions."""
    rule_ids = list(
        db.scalars(
            select(AlertRule.id)
            .where(AlertRule.enabled.is_(True))
            .order_by(AlertRule.created_at.asc())
        ).all()
    )
    # Close read transaction before per-rule locked transactions
    db.commit()

    outcomes: list[dict[str, Any]] = []
    firing_count = 0
    incidents_created = 0

    for rule_id in rule_ids:
        if stop_event is not None and stop_event.is_set():
            break

        if use_pg_locks:
            _acquire_pg_rule_lock(db, rule_id)
            rule = db.scalar(
                select(AlertRule).where(AlertRule.id == rule_id).with_for_update()
            )
        else:
            rule = db.get(AlertRule, rule_id)

        if rule is None or not rule.enabled:
            db.commit()
            continue

        now = _utc_now()
        settings = get_settings()
        min_samples = (
            rule.min_samples if rule.min_samples is not None else settings.sli_min_samples_alert
        )
        try:
            sli = ch_client.get_service_sli_metrics(
                service_name=rule.service_name,
                window_minutes=rule.window_minutes,
            )
        except TelemetryStorageUnavailableError:
            rule.last_evaluated_at = now
            rule.last_outcome = "storage_unavailable"
            db.commit()
            outcomes.append(
                {
                    "rule_id": rule.id,
                    "rule_name": rule.name,
                    "service_name": rule.service_name,
                    "outcome": "storage_unavailable",
                    "observed_value": None,
                    "threshold": rule.threshold,
                    "sample_count": 0,
                    "min_samples": min_samples,
                    "incident_id": None,
                }
            )
            continue

        total_requests = int(sli.get("total_requests", sli.get("total_spans", 0)))
        if total_requests < min_samples:
            rule.last_evaluated_at = now
            rule.last_outcome = "insufficient_data"
            db.commit()
            outcomes.append(
                {
                    "rule_id": rule.id,
                    "rule_name": rule.name,
                    "service_name": rule.service_name,
                    "outcome": "insufficient_data",
                    "observed_value": None,
                    "threshold": rule.threshold,
                    "sample_count": total_requests,
                    "min_samples": min_samples,
                    "incident_id": None,
                }
            )
            continue

        observed = float(sli[rule.metric_type])
        is_breaching = observed >= rule.threshold

        if not is_breaching:
            # Auto-resolve open firing alerts for this rule
            open_alerts = list(
                db.scalars(
                    select(AlertEvent).where(
                        AlertEvent.rule_id == rule.id,
                        AlertEvent.status == "firing",
                    )
                ).all()
            )
            for alert in open_alerts:
                alert.status = "resolved"
                alert.resolved_at = now

            rule.last_evaluated_at = now
            rule.last_outcome = "ok"
            db.commit()
            outcomes.append(
                {
                    "rule_id": rule.id,
                    "rule_name": rule.name,
                    "service_name": rule.service_name,
                    "outcome": "ok",
                    "observed_value": observed,
                    "threshold": rule.threshold,
                    "sample_count": total_requests,
                    "min_samples": min_samples,
                    "incident_id": None,
                }
            )
            continue

        firing_count += 1
        sample_traces: list[str] = list(sli.get("sample_error_trace_ids") or [])

        # Deduplication: check for an already-active incident for this rule
        active_incident = db.scalar(
            select(Incident)
            .where(
                Incident.rule_id == rule.id,
                Incident.status != "resolved",
            )
            .order_by(Incident.created_at.desc())
        )

        # Cooldown check against most recent firing alert
        recent_alert = db.scalar(
            select(AlertEvent)
            .where(AlertEvent.rule_id == rule.id)
            .order_by(AlertEvent.fired_at.desc())
        )
        in_cooldown = (
            recent_alert is not None
            and (_ensure_aware(recent_alert.fired_at) + timedelta(minutes=rule.cooldown_minutes)) > now
        )

        if active_incident is not None:
            if not in_cooldown:
                event = AlertEvent(
                    rule_id=rule.id,
                    incident_id=active_incident.id,
                    status="firing",
                    observed_value=observed,
                    threshold=rule.threshold,
                    sample_trace_ids=sample_traces,
                    fired_at=now,
                )
                db.add(event)
                db.add(
                    IncidentEvent(
                        incident_id=active_incident.id,
                        event_type="alert_attached",
                        actor="alert-evaluator",
                        message=(
                            f"Rule '{rule.name}' still breaching ({rule.metric_type}={observed}, "
                            f"threshold={rule.threshold})."
                        ),
                        metadata_json={
                            "observed_value": observed,
                            "threshold": rule.threshold,
                            "sample_trace_ids": sample_traces,
                        },
                        created_at=now,
                    )
                )
            rule.last_evaluated_at = now
            rule.last_outcome = "firing_deduplicated"
            db.commit()
            outcomes.append(
                {
                    "rule_id": rule.id,
                    "rule_name": rule.name,
                    "service_name": rule.service_name,
                    "outcome": "cooldown_active" if in_cooldown else "firing_deduplicated",
                    "observed_value": observed,
                    "threshold": rule.threshold,
                    "sample_count": total_requests,
                    "min_samples": min_samples,
                    "incident_id": active_incident.id,
                }
            )
            continue

        if in_cooldown:
            rule.last_evaluated_at = now
            rule.last_outcome = "cooldown_active"
            db.commit()
            outcomes.append(
                {
                    "rule_id": rule.id,
                    "rule_name": rule.name,
                    "service_name": rule.service_name,
                    "outcome": "cooldown_active",
                    "observed_value": observed,
                    "threshold": rule.threshold,
                    "sample_count": total_requests,
                    "min_samples": min_samples,
                    "incident_id": None,
                }
            )
            continue

        # Transactional creation of Incident + AlertEvent + initial IncidentEvent
        incident = Incident(
            title=f"[{rule.service_name}] {rule.name} ({rule.metric_type} >= {rule.threshold})",
            service_name=rule.service_name,
            severity=rule.severity,
            status="open",
            summary=(
                f"Automated alert triggered by rule '{rule.name}': observed "
                f"{rule.metric_type}={observed} over {rule.window_minutes}m (threshold={rule.threshold})."
            ),
            related_trace_id=sample_traces[0] if sample_traces else None,
            rule_id=rule.id,
            created_at=now,
            updated_at=now,
        )
        db.add(incident)
        db.flush()

        alert_event = AlertEvent(
            rule_id=rule.id,
            incident_id=incident.id,
            status="firing",
            observed_value=observed,
            threshold=rule.threshold,
            sample_trace_ids=sample_traces,
            fired_at=now,
        )
        db.add(alert_event)
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="created",
                actor="alert-evaluator",
                message=f"Incident opened automatically by alert rule '{rule.name}'.",
                metadata_json={
                    "metric_type": rule.metric_type,
                    "observed_value": observed,
                    "threshold": rule.threshold,
                    "sample_trace_ids": sample_traces,
                },
                created_at=now,
            )
        )
        rule.last_evaluated_at = now
        rule.last_outcome = "firing"
        db.commit()
        incidents_created += 1

        outcomes.append(
            {
                "rule_id": rule.id,
                "rule_name": rule.name,
                "service_name": rule.service_name,
                "outcome": "firing_new_incident",
                "observed_value": observed,
                "threshold": rule.threshold,
                "sample_count": total_requests,
                "min_samples": min_samples,
                "incident_id": incident.id,
            }
        )

    return {
        "evaluated_rules": len(rule_ids),
        "firing_count": firing_count,
        "incidents_created": incidents_created,
        "outcomes": outcomes,
    }


def compute_slo_status(
    slo: SloDefinition,
    ch_client: ClickHouseTelemetryClient,
    db: Session | None = None,
) -> dict[str, Any]:
    """Compute availability or latency SLI and error budget using raw + historical rollups."""
    window_minutes = slo.window_days * 1440
    settings = get_settings()
    min_samples = slo.min_samples if slo.min_samples is not None else settings.sli_min_samples_slo
    try:
        sli = query_slo_window_metrics(
            db=db,
            ch_client=ch_client,
            service_name=slo.service_name,
            window_days=slo.window_days,
            latency_threshold_ms=slo.latency_threshold_ms,
        )
    except TelemetryStorageUnavailableError:
        return {
            "slo": slo,
            "status": "unavailable",
            "total_events": 0,
            "good_events": 0,
            "bad_events": 0,
            "sli_percentage": None,
            "error_budget_total": 0.0,
            "error_budget_remaining": 0.0,
            "error_budget_remaining_pct": None,
            "burn_rate": None,
            "window_minutes": window_minutes,
            "min_samples": min_samples,
            "data_source": "unavailable",
            "historical_buckets_used": 0,
        }

    total = int(sli.get("total_requests", sli.get("total_spans", 0)))
    data_source = str(sli.get("data_source", "raw_clickhouse"))
    historical_buckets_used = int(sli.get("historical_buckets_used", 0))

    if total < min_samples:
        return {
            "slo": slo,
            "status": "insufficient_data",
            "total_events": total,
            "good_events": 0,
            "bad_events": 0,
            "sli_percentage": None,
            "error_budget_total": 0.0,
            "error_budget_remaining": 0.0,
            "error_budget_remaining_pct": None,
            "burn_rate": None,
            "window_minutes": window_minutes,
            "min_samples": min_samples,
            "data_source": data_source,
            "historical_buckets_used": historical_buckets_used,
        }

    if slo.sli_type == "latency" and slo.latency_threshold_ms is not None:
        good = int(sli.get("latency_compliant_requests", sli.get("latency_compliant_spans", 0)))
        bad = max(0, total - good)
    else:
        bad = int(sli.get("error_requests", sli.get("error_spans", 0)))
        good = max(0, total - bad)

    sli_pct = round((good / total) * 100.0, 4)
    allowed_error_ratio = max(0.0, (100.0 - slo.target_percentage) / 100.0)
    budget_total = round(total * allowed_error_ratio, 3)
    budget_remaining = round(max(0.0, budget_total - bad), 3)
    budget_remaining_pct = (
        round((budget_remaining / budget_total) * 100.0, 2)
        if budget_total > 0
        else (0.0 if bad > 0 else 100.0)
    )
    burn_rate = round(bad / budget_total, 3) if budget_total > 0 else None

    if sli_pct < slo.target_percentage:
        status_str = "breached"
    elif budget_remaining_pct is not None and budget_remaining_pct < 25.0:
        status_str = "at_risk"
    else:
        status_str = "healthy"

    return {
        "slo": slo,
        "status": status_str,
        "total_events": total,
        "good_events": good,
        "bad_events": bad,
        "sli_percentage": sli_pct,
        "error_budget_total": budget_total,
        "error_budget_remaining": budget_remaining,
        "error_budget_remaining_pct": budget_remaining_pct,
        "burn_rate": burn_rate,
        "window_minutes": window_minutes,
        "min_samples": min_samples,
        "data_source": data_source,
        "historical_buckets_used": historical_buckets_used,
    }


def build_investigation_report(
    incident: Incident,
    db: Session,
    ch_client: ClickHouseTelemetryClient,
    window_minutes: int = 30,
) -> dict[str, Any]:
    """Build an evidence-backed investigation report separating facts from hypotheses."""
    anchor = _ensure_aware(incident.created_at)
    since_dt = anchor - timedelta(minutes=window_minutes)
    recent_deployments = list(
        db.scalars(
            select(Deployment)
            .where(
                Deployment.service_name == incident.service_name,
                Deployment.deployed_at >= since_dt,
                Deployment.deployed_at <= anchor,
            )
            .order_by(Deployment.deployed_at.desc())
            .limit(5)
        ).all()
    )

    observed_evidence: list[dict[str, str]] = []
    hypotheses: list[dict[str, Any]] = []

    try:
        evidence = ch_client.get_incident_evidence(
            service_name=incident.service_name,
            anchor_time_iso=anchor.isoformat(),
            window_minutes=window_minutes,
        )
        telemetry_status = "ok"
    except TelemetryStorageUnavailableError:
        telemetry_status = "unavailable"
        evidence = {
            "failing_spans": [],
            "slowest_spans": [],
            "impacted_services": [],
        }

    for span in evidence["failing_spans"][:5]:
        observed_evidence.append(
            {
                "kind": "failing_span",
                "summary": (
                    f"{span['service_name']} span '{span['span_name']}' failed "
                    f"({span['duration_ms']} ms)"
                    + (f": {span['status_message']}" if span["status_message"] else "")
                ),
                "reference_id": span["trace_id"],
            }
        )

    for dep in recent_deployments:
        observed_evidence.append(
            {
                "kind": "recent_deployment",
                "summary": (
                    f"Deployment {dep.version} of {dep.service_name} ({dep.environment}) "
                    f"occurred within {window_minutes}m prior to incident"
                ),
                "reference_id": str(dep.id),
            }
        )

    downstream_errors = [
        s for s in evidence["failing_spans"] if s["service_name"] != incident.service_name
    ]
    if downstream_errors:
        downstream_names = sorted({s["service_name"] for s in downstream_errors})
        hypotheses.append(
            {
                "statement": (
                    f"Downstream error propagation from {', '.join(downstream_names)} "
                    f"may be contributing to failures on {incident.service_name}."
                ),
                "confidence": "high",
                "supporting_references": sorted({s["trace_id"] for s in downstream_errors[:3]}),
            }
        )
    elif evidence["failing_spans"]:
        hypotheses.append(
            {
                "statement": (
                    f"Errors are localized within {incident.service_name} without "
                    "observed downstream failing spans."
                ),
                "confidence": "medium",
                "supporting_references": sorted({s["trace_id"] for s in evidence["failing_spans"][:3]}),
            }
        )

    if recent_deployments:
        hypotheses.append(
            {
                "statement": (
                    f"Recent deployment {recent_deployments[0].version} occurred prior to incident onset; "
                    "temporal proximity warrants code-diff inspection (not causal proof)."
                ),
                "confidence": "low",
                "supporting_references": [str(recent_deployments[0].id)],
            }
        )

    return {
        "incident_id": incident.id,
        "service_name": incident.service_name,
        "telemetry_status": telemetry_status,
        "impacted_services": evidence["impacted_services"],
        "failing_spans": evidence["failing_spans"],
        "slowest_spans": evidence["slowest_spans"],
        "recent_deployments": recent_deployments,
        "observed_evidence": observed_evidence,
        "hypotheses": hypotheses,
        "disclaimer": (
            "Findings cite observed ClickHouse spans and PostgreSQL records. "
            "Hypotheses and temporal deployment proximity do not establish causal certainty."
        ),
    }

