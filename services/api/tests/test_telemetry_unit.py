"""Unit tests for NEXUS telemetry query APIs and failure handling."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.exceptions import TelemetryStorageUnavailableError


def test_telemetry_overview_returns_503_when_clickhouse_unconfigured(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    def _raise(window_minutes: int = 60):  # type: ignore[no-untyped-def]
        raise TelemetryStorageUnavailableError("ClickHouse telemetry storage is not configured.")

    monkeypatch.setattr(client.app.state.telemetry.clickhouse, "get_overview", _raise)  # type: ignore[attr-defined]
    resp = client.get("/api/v1/telemetry/overview")
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "telemetry_storage_unavailable"


def test_telemetry_metrics_returns_503_when_prometheus_unconfigured(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    def _raise(window_minutes: int = 60):  # type: ignore[no-untyped-def]
        raise TelemetryStorageUnavailableError("Prometheus is not configured.")

    monkeypatch.setattr(client.app.state.telemetry.prometheus, "get_pipeline_metrics", _raise)  # type: ignore[attr-defined]
    resp = client.get("/api/v1/telemetry/metrics")
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "telemetry_storage_unavailable"


def test_telemetry_query_validation_rejects_unbounded_params(client: TestClient) -> None:
    bad_window = client.get("/api/v1/telemetry/overview?window_minutes=999999")
    assert bad_window.status_code == 422
    assert bad_window.json()["error"]["code"] == "validation_error"

    bad_limit = client.get("/api/v1/telemetry/traces?limit=500")
    assert bad_limit.status_code == 422
    assert bad_limit.json()["error"]["code"] == "validation_error"


def test_telemetry_trace_detail_rejects_invalid_trace_id(client: TestClient) -> None:
    resp = client.get("/api/v1/telemetry/traces/not-a-valid-trace-id")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


def test_telemetry_overview_returns_real_client_data(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_overview",
        lambda window_minutes: {
            "window_minutes": window_minutes,
            "total_traces": 4,
            "total_spans": 12,
            "error_spans": 1,
            "services_count": 1,
            "avg_duration_ms": 14.5,
        },
    )
    monkeypatch.setattr(
        client.app.state.telemetry.prometheus,  # type: ignore[attr-defined]
        "check_health",
        lambda: "ok",
    )
    resp = client.get("/api/v1/telemetry/overview?window_minutes=30")

    assert resp.status_code == 200
    assert resp.json() == {
        "window_minutes": 30,
        "total_traces": 4,
        "total_spans": 12,
        "error_spans": 1,
        "services_count": 1,
        "avg_duration_ms": 14.5,
        "prometheus_status": "ok",
    }
