"""Unit tests for alerting, incident lifecycle, SLO error budgets, and investigation."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_alert_evaluation_creates_deduplicates_and_resolves_incident(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    rule_resp = client.post(
        "/api/v1/alerts/rules",
        json={
            "name": "High Error Rate",
            "service_name": "order-service",
            "metric_type": "error_rate",
            "threshold": 0.1,
            "window_minutes": 15,
            "severity": "sev1",
            "cooldown_minutes": 10,
        },
    )
    assert rule_resp.status_code == 201
    rule_id = rule_resp.json()["id"]

    # 1. Breaching telemetry -> creates 1 incident
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_spans": 20,
            "error_spans": 4,
            "error_rate": 0.2,
            "avg_latency_ms": 45.0,
            "p95_latency_ms": 110.0,
            "latency_compliant_spans": 20,
            "sample_error_trace_ids": ["0123456789abcdef0123456789abcdef"],
        },
    )
    eval1 = client.post("/api/v1/alerts/evaluate")
    assert eval1.status_code == 200
    assert eval1.json()["incidents_created"] == 1
    assert eval1.json()["outcomes"][0]["outcome"] == "firing_new_incident"
    incident_id = eval1.json()["outcomes"][0]["incident_id"]

    # 2. Second evaluation while still breaching -> deduplicated / cooldown, 0 new incidents
    eval2 = client.post("/api/v1/alerts/evaluate")
    assert eval2.status_code == 200
    assert eval2.json()["incidents_created"] == 0
    assert eval2.json()["outcomes"][0]["outcome"] == "cooldown_active"

    # 3. Telemetry recovers -> alert auto-resolves
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_spans": 20,
            "error_spans": 0,
            "error_rate": 0.0,
            "avg_latency_ms": 20.0,
            "p95_latency_ms": 40.0,
            "latency_compliant_spans": 20,
            "sample_error_trace_ids": [],
        },
    )
    eval3 = client.post("/api/v1/alerts/evaluate")
    assert eval3.status_code == 200
    assert eval3.json()["outcomes"][0]["outcome"] == "ok"

    # Verify incident detail & rule state
    detail = client.get(f"/api/v1/incidents/{incident_id}")
    assert detail.status_code == 200
    assert detail.json()["rule_id"] == rule_id
    assert len(detail.json()["timeline"]) == 1
    assert detail.json()["alerts"][0]["status"] == "resolved"


def test_incident_lifecycle_transitions_notes_and_investigation(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    created = client.post(
        "/api/v1/incidents",
        json={
            "title": "Inventory latency spike",
            "service_name": "order-service",
            "severity": "sev2",
            "status": "open",
        },
    )
    assert created.status_code == 201
    inc_id = created.json()["id"]

    # Invalid transition: open -> open is idempotent; resolved -> open is invalid
    ack = client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={"status": "investigating", "actor": "oncall"},
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "investigating"

    note = client.post(
        f"/api/v1/incidents/{inc_id}/notes",
        json={"actor": "oncall", "message": "Inspecting downstream inventory spans."},
    )
    assert note.status_code == 201

    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_incident_evidence",
        lambda service_name, anchor_time_iso, window_minutes=30: {
            "failing_spans": [
                {
                    "trace_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                    "span_id": "bbbbbbbbbbbbbbbb",
                    "service_name": "inventory-service",
                    "span_name": "inventory.reserve",
                    "start_time": "2026-12-05T17:00:00Z",
                    "duration_ms": 620.5,
                    "status_message": "Simulated inventory storage failure",
                }
            ],
            "slowest_spans": [],
            "impacted_services": ["inventory-service"],
        },
    )
    inv = client.get(f"/api/v1/incidents/{inc_id}/investigation")
    assert inv.status_code == 200
    inv_data = inv.json()
    assert inv_data["telemetry_status"] == "ok"
    assert inv_data["impacted_services"] == ["inventory-service"]
    assert len(inv_data["observed_evidence"]) == 1
    assert len(inv_data["hypotheses"]) >= 1
    assert "do not establish causal certainty" in inv_data["disclaimer"]

    resolved = client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={
            "status": "resolved",
            "actor": "oncall",
            "resolution_notes": "Cleared fault injection.",
        },
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"

    bad_reopen = client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={"status": "open", "actor": "oncall"},
    )
    assert bad_reopen.status_code == 409


def test_slo_error_budget_calculations(client: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    slo_resp = client.post(
        "/api/v1/slos",
        json={
            "name": "Order Availability 99%",
            "service_name": "order-service",
            "sli_type": "availability",
            "target_percentage": 99.0,
            "window_days": 7,
        },
    )
    assert slo_resp.status_code == 201
    slo_id = slo_resp.json()["id"]

    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_spans": 100,
            "error_spans": 2,
            "error_rate": 0.02,
            "avg_latency_ms": 15.0,
            "p95_latency_ms": 30.0,
            "latency_compliant_spans": 100,
            "sample_error_trace_ids": [],
        },
    )
    status_resp = client.get(f"/api/v1/slos/{slo_id}/status")
    assert status_resp.status_code == 200
    body = status_resp.json()
    assert body["status"] == "breached"
    assert body["sli_percentage"] == 98.0
    assert body["error_budget_total"] == 1.0
    assert body["error_budget_remaining"] == 0.0
    assert body["burn_rate"] == 2.0
