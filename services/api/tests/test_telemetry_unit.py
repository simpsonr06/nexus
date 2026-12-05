"""Unit tests for NEXUS telemetry query APIs and failure handling."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_telemetry_overview_returns_503_when_clickhouse_unconfigured() -> None:
    settings = Settings(
        NEXUS_ENV="test",
        CLICKHOUSE_HOST=None,
        PROMETHEUS_URL=None,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        resp = client.get("/api/v1/telemetry/overview")
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "telemetry_storage_unavailable"


def test_telemetry_metrics_returns_503_when_prometheus_unconfigured() -> None:
    settings = Settings(
        NEXUS_ENV="test",
        CLICKHOUSE_HOST=None,
        PROMETHEUS_URL=None,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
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


def test_telemetry_overview_returns_real_client_data(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    settings = Settings(
        NEXUS_ENV="test",
        CLICKHOUSE_HOST="localhost",
        PROMETHEUS_URL="http://localhost:9090",
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        monkeypatch.setattr(
            app.state.telemetry.clickhouse,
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
            app.state.telemetry.prometheus,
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

