"""Unit and resilience tests for HTTP retries, failure isolation, rollback integrity, and lifecycle."""

from __future__ import annotations

import threading

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import func, select

from app.core.exceptions import TelemetryStorageUnavailableError
from app.database.models.alerting import AlertEvent, AlertRule
from app.database.models.incident import Incident
from app.database.session import DatabaseManager
from app.main import _run_sync_evaluation
from app.services.alert_evaluator import evaluate_all_rules
from app.services.telemetry_client import ClickHouseTelemetryClient, PrometheusClient, TelemetryManager
from app.core.config import Settings


def test_clickhouse_client_retries_transient_503_and_does_not_retry_400() -> None:
    attempts = {"count": 0}

    def handler_transient(_request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] < 3:
            return httpx.Response(503, text="overloaded")
        return httpx.Response(200, json={"data": [{"total_traces": 2}]})

    ch = ClickHouseTelemetryClient(host="127.0.0.1", max_retries=2)
    ch._client = httpx.Client(transport=httpx.MockTransport(handler_transient))
    try:
        rows = ch._query("SELECT 1")
        assert attempts["count"] == 3
        assert rows == [{"total_traces": 2}]
    finally:
        ch.close()

    # 400 Bad Request must NOT be retried
    bad_attempts = {"count": 0}

    def handler_400(_request: httpx.Request) -> httpx.Response:
        bad_attempts["count"] += 1
        return httpx.Response(400, text="SYNTAX_ERROR")

    ch_bad = ClickHouseTelemetryClient(host="127.0.0.1", max_retries=2)
    ch_bad._client = httpx.Client(transport=httpx.MockTransport(handler_400))
    try:
        with pytest.raises(TelemetryStorageUnavailableError):
            ch_bad._query("SELECT invalid")
        assert bad_attempts["count"] == 1
    finally:
        ch_bad.close()


def test_malformed_json_from_clickhouse_or_prometheus_raises_unavailable() -> None:
    ch = ClickHouseTelemetryClient(host="127.0.0.1", max_retries=0)
    ch._client = httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text="not-json"))
    )
    try:
        with pytest.raises(TelemetryStorageUnavailableError):
            ch._query("SELECT 1")
    finally:
        ch.close()

    prom = PrometheusClient(base_url="http://127.0.0.1:9090", max_retries=0)
    prom._client = httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text="{bad"))
    )
    try:
        with pytest.raises(TelemetryStorageUnavailableError):
            prom._instant_query("up")
    finally:
        prom.close()


def test_dependency_outage_and_recovery(client: TestClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    ch = client.app.state.telemetry.clickhouse  # type: ignore[attr-defined]
    ch.configured = True
    ch.base_url = "http://127.0.0.1:8123"

    state = {"down": True}

    def transport_handler(_req: httpx.Request) -> httpx.Response:
        if state["down"]:
            raise httpx.ConnectError("Connection refused")
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "total_traces": 3,
                        "total_spans": 9,
                        "error_spans": 0,
                        "services_count": 1,
                        "avg_duration_ms": 12.0,
                    }
                ]
            },
        )

    ch._client = httpx.Client(transport=httpx.MockTransport(transport_handler))
    monkeypatch.setattr(client.app.state.telemetry.prometheus, "check_health", lambda: "ok")  # type: ignore[attr-defined]

    outage = client.get("/api/v1/telemetry/overview")
    assert outage.status_code == 503

    state["down"] = False
    recovered = client.get("/api/v1/telemetry/overview")
    assert recovered.status_code == 200
    assert recovered.json()["total_traces"] == 3


def test_transaction_rollback_leaves_no_partial_incident_or_orphan_alert(
    migrated_sqlite_url: str, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    db_mgr = DatabaseManager(migrated_sqlite_url)
    ch = ClickHouseTelemetryClient(host="127.0.0.1")
    monkeypatch.setattr(
        ch,
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_spans": 10,
            "error_spans": 5,
            "error_rate": 0.5,
            "avg_latency_ms": 20.0,
            "p95_latency_ms": 40.0,
            "latency_compliant_spans": 10,
            "sample_error_trace_ids": ["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"],
        },
    )

    session = db_mgr.create_session()
    try:
        rule = AlertRule(
            name="Rollback Test Rule",
            service_name="order-service",
            metric_type="error_rate",
            threshold=0.1,
            window_minutes=15,
            severity="sev1",
            enabled=True,
            cooldown_minutes=15,
        )
        session.add(rule)
        session.commit()

        # Simulate crash right after Incident+AlertEvent added, before commit
        original_commit = session.commit
        calls = {"n": 0}

        def failing_commit() -> None:
            calls["n"] += 1
            if calls["n"] >= 2:
                raise RuntimeError("Simulated mid-transaction failure")
            original_commit()

        monkeypatch.setattr(session, "commit", failing_commit)
        with pytest.raises(RuntimeError, match="Simulated mid-transaction failure"):
            evaluate_all_rules(session, ch)
        session.rollback()

        assert session.scalar(select(func.count()).select_from(Incident)) == 0
        assert session.scalar(select(func.count()).select_from(AlertEvent)) == 0
    finally:
        session.close()
        ch.close()
        db_mgr.dispose()


def test_background_evaluator_recovers_from_exceptions_and_respects_stop_event(
    migrated_sqlite_url: str, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    db_mgr = DatabaseManager(migrated_sqlite_url)
    tel_mgr = TelemetryManager(Settings(NEXUS_ENV="test"))
    stop_event = threading.Event()

    monkeypatch.setattr(
        "app.main.evaluate_all_rules",
        lambda db, ch_client, stop_event=None: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    # Must not raise or leak session
    _run_sync_evaluation(db_mgr, tel_mgr, stop_event)

    stop_event.set()
    # When stop_event is already set, evaluation returns immediately with 0 evaluated rules
    session = db_mgr.create_session()
    try:
        session.add(
            AlertRule(
                name="Skipped on stop",
                service_name="order-service",
                metric_type="error_rate",
                threshold=0.1,
            )
        )
        session.commit()
        res = evaluate_all_rules(session, tel_mgr.clickhouse, stop_event=stop_event)
        assert res["outcomes"] == []
    finally:
        session.close()
        tel_mgr.close()
        db_mgr.dispose()
