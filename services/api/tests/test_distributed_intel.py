"""Unit tests for enhanced service-map and deployment correlation APIs."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def test_service_map_returns_edges_with_error_ratio(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_map",
        lambda window_minutes: {
            "window_minutes": window_minutes,
            "nodes": [
                {
                    "service_name": "api-gateway",
                    "telemetry_source": "external_service",
                    "span_count": 10,
                    "error_count": 1,
                    "avg_duration_ms": 24.5,
                    "last_seen": "2026-12-05T16:00:00Z",
                }
            ],
            "edges": [
                {
                    "source": "api-gateway",
                    "target": "order-service",
                    "call_count": 10,
                    "error_count": 2,
                    "error_ratio": 0.2,
                    "avg_duration_ms": 18.0,
                    "last_seen": "2026-12-05T16:00:00Z",
                }
            ],
        },
    )

    resp = client.get("/api/v1/telemetry/service-map?window_minutes=60")
    assert resp.status_code == 200
    body = resp.json()
    assert body["edges"][0]["error_ratio"] == 0.2
    assert body["nodes"][0]["service_name"] == "api-gateway"


def test_deployment_correlation_returns_before_after_and_disclaimer(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    dep = client.post(
        "/api/v1/deployments",
        json={
            "service_name": "order-service",
            "environment": "production",
            "version": "v0.2.0",
            "commit_sha": "5ff2a8395401d1a7b0459b3dbb66bf1e145a0c53",
            "repository": "simpsonr06/nexus",
            "status": "succeeded",
        },
    )
    assert dep.status_code == 201
    dep_id = dep.json()["id"]

    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_deployment_window",
        lambda service_name, deployed_at_iso, window_minutes: {
            "before": {"span_count": 4, "error_count": 0, "avg_duration_ms": 10.0},
            "after": {"span_count": 6, "error_count": 1, "avg_duration_ms": 22.0},
        },
    )

    corr = client.get(f"/api/v1/deployments/{dep_id}/telemetry?window_minutes=30")
    assert corr.status_code == 200
    data = corr.json()
    assert data["telemetry_status"] == "ok"
    assert data["before"]["span_count"] == 4
    assert data["after"]["error_count"] == 1
    assert "does not establish causation" in data["correlation_note"]

    missing = client.get(f"/api/v1/deployments/{uuid.uuid4()}/telemetry")
    assert missing.status_code == 404

