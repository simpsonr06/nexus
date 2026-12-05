"""Live multi-worker PostgreSQL concurrency & dependency outage/recovery tests.

Run with:
    NEXUS_RUN_E2E=1 services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_reliability_live.py -v -s
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import threading
import uuid

import pytest
from sqlalchemy import func, select

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.exceptions import TelemetryStorageUnavailableError  # noqa: E402
from app.database.models.alerting import AlertRule  # noqa: E402
from app.database.models.incident import Incident  # noqa: E402
from app.database.session import DatabaseManager  # noqa: E402
from app.services.alert_evaluator import evaluate_all_rules  # noqa: E402
from app.services.telemetry_client import ClickHouseTelemetryClient, PrometheusClient  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_RUN_E2E") != "1",
    reason="Set NEXUS_RUN_E2E=1 to run live PostgreSQL/ClickHouse/Prometheus resilience tests.",
)


def _live_settings() -> Settings:
    return Settings(
        NEXUS_ENV="development",
        POSTGRES_HOST=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        POSTGRES_PORT=int(os.getenv("POSTGRES_PORT", "5432")),
        POSTGRES_DB=os.getenv("POSTGRES_DB", "nexus"),
        POSTGRES_USER=os.getenv("POSTGRES_USER", "nexus"),
        POSTGRES_PASSWORD=os.getenv("POSTGRES_PASSWORD", "change-me-postgres"),
        CLICKHOUSE_HOST=os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        CLICKHOUSE_PORT=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        CLICKHOUSE_DB=os.getenv("CLICKHOUSE_DB", "nexus_telemetry"),
        CLICKHOUSE_USER=os.getenv("CLICKHOUSE_USER", "nexus"),
        CLICKHOUSE_PASSWORD=os.getenv("CLICKHOUSE_PASSWORD", "change-me-clickhouse"),
        PROMETHEUS_URL=os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090"),
    )


def test_concurrent_workers_create_single_incident_in_live_postgres(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    settings = _live_settings()
    db_url = settings.resolve_database_url()
    assert db_url and db_url.startswith("postgresql")

    setup_mgr = DatabaseManager(db_url)
    setup_sess = setup_mgr.create_session()
    rule_id: uuid.UUID | None = None
    try:
        rule = AlertRule(
            name=f"Live Concurrency Rule {uuid.uuid4().hex[:8]}",
            service_name="order-service",
            metric_type="error_rate",
            threshold=0.05,
            window_minutes=60,
            severity="sev2",
            enabled=True,
            cooldown_minutes=15,
        )
        setup_sess.add(rule)
        setup_sess.commit()
        rule_id = rule.id
    finally:
        setup_sess.close()

    barrier = threading.Barrier(2)

    def worker_run() -> dict[str, object]:
        worker_mgr = DatabaseManager(db_url)
        ch = ClickHouseTelemetryClient(host="127.0.0.1", max_retries=0)
        monkeypatch.setattr(
            ch,
            "get_service_sli_metrics",
            lambda service_name, window_minutes, latency_threshold_ms=None: {
                "total_spans": 20,
                "error_spans": 4,
                "error_rate": 0.2,
                "avg_latency_ms": 25.0,
                "p95_latency_ms": 50.0,
                "latency_compliant_spans": 20,
                "sample_error_trace_ids": ["bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"],
            },
        )
        sess = worker_mgr.create_session()
        try:
            barrier.wait(timeout=5)
            return evaluate_all_rules(sess, ch)
        finally:
            sess.close()
            ch.close()
            worker_mgr.dispose()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker_run)
            f2 = pool.submit(worker_run)
            r1 = f1.result(timeout=15)
            r2 = f2.result(timeout=15)

        o1 = next(o for o in r1["outcomes"] if o["rule_id"] == rule_id)  # type: ignore[index]
        o2 = next(o for o in r2["outcomes"] if o["rule_id"] == rule_id)  # type: ignore[index]
        outcomes = {o1["outcome"], o2["outcome"]}
        assert "firing_new_incident" in outcomes
        assert outcomes.issubset({"firing_new_incident", "cooldown_active", "firing_deduplicated"})

        # Verify in PostgreSQL that exactly 1 incident exists for this rule
        verify_sess = setup_mgr.create_session()
        try:
            count = verify_sess.scalar(
                select(func.count()).select_from(Incident).where(Incident.rule_id == rule_id)
            )
            assert count == 1
        finally:
            verify_sess.close()
    finally:
        # Clean up test rule and incident
        clean_sess = setup_mgr.create_session()
        try:
            if rule_id is not None:
                for inc in clean_sess.scalars(
                    select(Incident).where(Incident.rule_id == rule_id)
                ).all():
                    clean_sess.delete(inc)
                rule_obj = clean_sess.get(AlertRule, rule_id)
                if rule_obj is not None:
                    clean_sess.delete(rule_obj)
                clean_sess.commit()
        finally:
            clean_sess.close()
            setup_mgr.dispose()


def test_live_clickhouse_and_prometheus_outage_and_recovery() -> None:
    settings = _live_settings()

    # Closed port -> explicit TelemetryStorageUnavailableError
    down_ch = ClickHouseTelemetryClient(host="127.0.0.1", port=18123, timeout=0.5, max_retries=1)
    try:
        with pytest.raises(TelemetryStorageUnavailableError):
            down_ch.get_overview(60)
    finally:
        down_ch.close()

    down_prom = PrometheusClient(base_url="http://127.0.0.1:19090", timeout=0.5, max_retries=1)
    try:
        assert down_prom.check_health() == "unavailable"
        with pytest.raises(TelemetryStorageUnavailableError):
            down_prom.get_pipeline_metrics()
    finally:
        down_prom.close()

    # Live healthy containers -> real responses
    live_ch = ClickHouseTelemetryClient(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        database=settings.clickhouse_db,
        user=settings.clickhouse_user,
        password=settings.clickhouse_password,
    )
    live_prom = PrometheusClient(base_url=settings.prometheus_url)
    try:
        assert live_ch.check_health() == "ok"
        assert live_ch.get_overview(360)["total_traces"] >= 1
        assert live_prom.check_health() == "ok"
        assert live_prom.get_pipeline_metrics(360)["targets_up"] >= 1
    finally:
        live_ch.close()
        live_prom.close()
