"""Tests for Stage 7.4 platform self-observability (tracing, metrics, logging, health)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time

from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
import pytest

from app.core.config import Settings
from app.core.logging import StructuredJsonFormatter, correlation_id_ctx, redact_sensitive
from app.core.observability import BackgroundTaskTracker
from app.core.security import create_access_token, hash_password
from app.core.telemetry import configure_otel, shutdown_otel
from app.database.models.identity import User
from app.main import create_app


def test_structured_logging_redacts_secrets_and_includes_trace_and_correlation_ids() -> None:
    raw = "Auth failed for Bearer eyJhbGciOiJIUzI1NiJ9.abc.def password=supersecret postgresql://nexus:pgpass@db:5432/nexus"
    redacted = redact_sensitive(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "supersecret" not in redacted
    assert "pgpass" not in redacted
    assert "[REDACTED]" in redacted

    formatter = StructuredJsonFormatter(service_name="nexus-api", environment="test")
    token = correlation_id_ctx.set("corr-abc-123")
    try:
        record = logging.LogRecord(
            name="nexus.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="User login password=secret_pw",
            args=(),
            exc_info=None,
        )
        record.event = "auth_attempt"
        parsed = json.loads(formatter.format(record))
        assert parsed["service_name"] == "nexus-api"
        assert parsed["environment"] == "test"
        assert parsed["event"] == "auth_attempt"
        assert parsed["correlation_id"] == "corr-abc-123"
        assert "secret_pw" not in parsed["message"]
        assert "[REDACTED]" in parsed["message"]
    finally:
        correlation_id_ctx.reset(token)


def test_fastapi_trace_generation_correlation_id_and_health_exclusion(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "otel_unit.db"
    settings = Settings(
        NEXUS_ENV="test",
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        NEXUS_JWT_SECRET="test-jwt-secret-key-at-least-32-chars-long",
        ALERT_EVALUATION_ENABLED=False,
        RATE_LIMIT_ENABLED=False,
    )
    app = create_app(settings)
    exporter = InMemorySpanExporter()
    provider = configure_otel(app, settings, exporter=exporter)
    assert provider is not None

    try:
        with TestClient(app) as client:
            # 1. /health must propagate X-Correlation-ID but NOT generate noisy OTel spans
            r_health = client.get("/health", headers={"X-Correlation-ID": "corr-health-1"})
            assert r_health.status_code == 200
            assert r_health.headers["X-Correlation-ID"] == "corr-health-1"

            # 2. Normal API route generates OTel span + traceparent + X-Correlation-ID
            r_docs = client.get("/openapi.json", headers={"X-Correlation-ID": "corr-api-2"})
            assert r_docs.status_code == 200
            assert r_docs.headers["X-Correlation-ID"] == "corr-api-2"
            assert "traceparent" in r_docs.headers

            provider.force_flush()
            spans = exporter.get_finished_spans()
            span_names = [s.name for s in spans]
            assert len(spans) >= 1
            assert any("GET" in name for name in span_names)
            assert not any("/health" in name for name in span_names)
    finally:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.uninstrument_app(app)
        shutdown_otel(provider)


def test_metrics_protection_bounded_cardinality_and_db_instrumentation(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "metrics_unit.db"
    settings = Settings(
        NEXUS_ENV="test",
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        NEXUS_JWT_SECRET="test-jwt-secret-key-at-least-32-chars-long",
        ALERT_EVALUATION_ENABLED=False,
        RATE_LIMIT_ENABLED=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        from app.database.base import Base

        Base.metadata.create_all(bind=app.state.db.engine)
        sess = app.state.db.create_session()
        viewer = User(
            email="viewer@nexus.local",
            full_name="Viewer",
            password_hash=hash_password("ViewerPass123!"),
            role="viewer",
        )
        operator = User(
            email="op@nexus.local",
            full_name="Operator",
            password_hash=hash_password("OperatorPass123!"),
            role="operator",
        )
        sess.add_all([viewer, operator])
        sess.commit()
        viewer_token = create_access_token(user=viewer, settings=settings)
        op_token = create_access_token(user=operator, settings=settings)
        sess.close()

        # Unauthenticated -> 401
        assert client.get("/metrics").status_code == 401
        # Viewer -> 403
        assert (
            client.get("/metrics", headers={"Authorization": f"Bearer {viewer_token}"}).status_code
            == 403
        )

        # Trigger parameterized route with UUID to verify bounded route template label
        fake_uuid = "12345678-1234-5678-1234-567812345678"
        client.get(
            f"/api/v1/projects/{fake_uuid}",
            headers={"Authorization": f"Bearer {op_token}"},
        )

        r_metrics = client.get("/metrics", headers={"Authorization": f"Bearer {op_token}"})
        assert r_metrics.status_code == 200
        body = r_metrics.text
        assert "nexus_http_requests_total" in body
        assert "nexus_db_queries_total" in body
        assert "nexus_db_pool_size" in body
        # Raw UUID must NEVER appear in metric labels
        assert fake_uuid not in body
        assert "user_id=" not in body
        assert "trace_id=" not in body


def test_background_task_tracker_and_collector_failure_detection(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    tracker: BackgroundTaskTracker = client.app.state.task_tracker  # type: ignore[attr-defined]
    tracker.mark_running("alert_evaluator")
    tracker.record_failure("alert_evaluator", 0.05, "TelemetryStorageUnavailableError")
    time.sleep(0.02)
    tracker.record_success("sli_aggregator", 0.12, lag_seconds=0.0)

    snapshot = tracker.get_all()
    assert snapshot["alert_evaluator"]["state"] == "degraded"
    assert snapshot["alert_evaluator"]["consecutive_failures"] == 1
    assert snapshot["sli_aggregator"]["state"] == "running"
    assert snapshot["sli_aggregator"]["lag_seconds"] is not None

    # Simulate ClickHouse healthy, OTel collector unavailable -> overall_status == "degraded"
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "check_health",
        lambda: "ok",
    )
    monkeypatch.setattr(
        client.app.state.telemetry.prometheus,  # type: ignore[attr-defined]
        "get_collector_health_and_pipeline",
        lambda collector_health_url=None: {
            "collector_status": "unavailable",
            "ingestion_status": "unavailable",
            "accepted_spans": None,
            "exported_spans": None,
            "failed_exports": None,
            "dropped_spans": None,
            "queue_size": None,
            "queue_capacity": None,
        },
    )
    resp = client.get("/api/v1/platform/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["overall_status"] == "degraded"
    assert data["otel_collector_status"] == "unavailable"
    assert data["background_tasks"]["alert_evaluator"]["state"] == "degraded"
    assert data["telemetry_pipeline"]["accepted_spans"] is None


def test_metrics_registry_aggregates_across_worker_shards(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from app.core.observability import MetricsRegistry

    w1 = MetricsRegistry(metrics_dir=tmp_path, worker_id="w1")
    w2 = MetricsRegistry(metrics_dir=tmp_path, worker_id="w2")

    for _ in range(3):
        w1.record_http_request("GET", "/health", 200, 0.01)
    for _ in range(2):
        w2.record_http_request("GET", "/health", 200, 0.02)
    w2.record_http_request("POST", "/api/v1/auth/login", 500, 0.05)

    snap = w1.snapshot_api_metrics()
    assert snap["total_requests"] == 6
    assert snap["error_requests"] == 1
    assert snap["error_rate"] == round(1 / 6, 4)

    prom = w2.render_prometheus()
    assert 'nexus_http_requests_total{method="GET",route="/health",status_class="2xx"} 5.0' in prom
    assert 'nexus_http_errors_total{method="POST",route="/api/v1/auth/login",status_class="5xx"} 1.0' in prom
