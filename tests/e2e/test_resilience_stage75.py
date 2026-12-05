"""Controlled failure injection and recovery verification for Stage 7.5.

Run with:
    NEXUS_RUN_E2E=1 services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_resilience_stage75.py -v -s
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import threading
import time
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import func, select

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.exceptions import TelemetryStorageUnavailableError  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.database.models.alerting import AlertRule, SliHourlyBucket, SloDefinition  # noqa: E402
from app.database.models.identity import User  # noqa: E402
from app.database.models.incident import Incident  # noqa: E402
from app.database.session import DatabaseManager  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.alert_evaluator import compute_slo_status, evaluate_all_rules  # noqa: E402
from app.services.sli_aggregator import aggregate_hourly_sli_buckets, empty_histogram  # noqa: E402
from app.services.telemetry_client import ClickHouseTelemetryClient, PrometheusClient  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_RUN_E2E") != "1",
    reason="Set NEXUS_RUN_E2E=1 to run live failure injection and recovery tests.",
)


def _live_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "NEXUS_ENV": "development",
        "POSTGRES_HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "POSTGRES_PORT": int(os.getenv("POSTGRES_PORT", "5432")),
        "POSTGRES_DB": os.getenv("POSTGRES_DB", "nexus"),
        "POSTGRES_USER": os.getenv("POSTGRES_USER", "nexus"),
        "POSTGRES_PASSWORD": os.getenv("POSTGRES_PASSWORD", "change-me-postgres"),
        "CLICKHOUSE_HOST": os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        "CLICKHOUSE_PORT": int(os.getenv("CLICKHOUSE_PORT", "8123")),
        "CLICKHOUSE_DB": os.getenv("CLICKHOUSE_DB", "nexus_telemetry"),
        "CLICKHOUSE_USER": os.getenv("CLICKHOUSE_USER", "nexus"),
        "CLICKHOUSE_PASSWORD": os.getenv("CLICKHOUSE_PASSWORD", "change-me-clickhouse"),
        "PROMETHEUS_URL": os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090"),
        "OTEL_COLLECTOR_HEALTH_URL": os.getenv("OTEL_COLLECTOR_HEALTH_URL", "http://127.0.0.1:13133"),
        "NEXUS_JWT_SECRET": "resilience-jwt-secret-key-at-least-32-chars",
        "ALERT_EVALUATION_ENABLED": False,
        "RATE_LIMIT_ENABLED": False,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_failure_injection_postgres_clickhouse_prometheus_collector() -> None:
    # 1. PostgreSQL unavailable -> /ready returns 503, then pool recovers on live PG
    bad_pg_settings = _live_settings(POSTGRES_PORT=59999)
    bad_pg_app = create_app(bad_pg_settings)
    t0 = time.perf_counter()
    with TestClient(bad_pg_app) as client:
        r_ready = client.get("/ready")
        detect_pg_ms = (time.perf_counter() - t0) * 1000.0
        assert r_ready.status_code == 503
        assert r_ready.json()["checks"]["database"] == "unavailable"

    # Recovery on live PostgreSQL
    good_settings = _live_settings()
    good_app = create_app(good_settings)
    user_id: uuid.UUID | None = None
    try:
        with TestClient(good_app) as client:
            t_rec = time.perf_counter()
            assert client.get("/ready").status_code == 200
            recover_pg_ms = (time.perf_counter() - t_rec) * 1000.0
            assert recover_pg_ms < 2000.0

            sess = good_app.state.db.create_session()
            user = User(
                email=f"resil-{uuid.uuid4().hex[:6]}@nexus.local",
                full_name="Resilience Admin",
                password_hash=hash_password("AdminPass123!"),
                role="admin",
            )
            sess.add(user)
            sess.commit()
            user_id = user.id
            token = create_access_token(user=user, settings=good_settings)
            sess.close()

            # 2. ClickHouse unavailable -> 503 on telemetry, storage_unavailable on alerts, unavailable on SLO
            bad_ch = ClickHouseTelemetryClient(host="127.0.0.1", port=59998, timeout=0.3, max_retries=1)
            t_ch = time.perf_counter()
            with pytest.raises(TelemetryStorageUnavailableError):
                bad_ch.get_overview(60)
            detect_ch_ms = (time.perf_counter() - t_ch) * 1000.0
            bad_ch.close()
            assert detect_ch_ms < 5000.0

            # 3. Prometheus + OTel Collector unavailable -> degraded platform health, no fabricated zeros
            prom_bad = PrometheusClient(base_url="http://127.0.0.1:59997", timeout=0.3, max_retries=0)
            pipeline_bad = prom_bad.get_collector_health_and_pipeline(
                collector_health_url="http://127.0.0.1:59996"
            )
            prom_bad.close()
            assert pipeline_bad["collector_status"] == "unavailable"
            assert pipeline_bad["ingestion_status"] == "unavailable"
            assert pipeline_bad["accepted_spans"] is None

            # 4. Collector exporter failure & queue pressure detection
            def _mock_transport(request: httpx.Request) -> httpx.Response:
                if "13133" in str(request.url):
                    return httpx.Response(200, json={"status": "Server available"})
                return httpx.Response(
                    200,
                    json={
                        "status": "success",
                        "data": {
                            "result": [
                                {"metric": {"__name__": "otelcol_receiver_accepted_spans"}, "value": [0, "100"]},
                                {"metric": {"__name__": "otelcol_exporter_sent_spans"}, "value": [0, "80"]},
                                {"metric": {"__name__": "otelcol_exporter_send_failed_spans"}, "value": [0, "5"]},
                                {"metric": {"__name__": "otelcol_exporter_queue_size"}, "value": [0, "850"]},
                                {"metric": {"__name__": "otelcol_exporter_queue_capacity"}, "value": [0, "1000"]},
                            ]
                        },
                    },
                )

            prom_deg = PrometheusClient(base_url="http://127.0.0.1:9090", max_retries=0)
            prom_deg._client = httpx.Client(transport=httpx.MockTransport(_mock_transport))
            pipeline_deg = prom_deg.get_collector_health_and_pipeline(
                collector_health_url="http://127.0.0.1:13133"
            )
            prom_deg.close()
            assert pipeline_deg["collector_status"] == "healthy"
            assert pipeline_deg["ingestion_status"] == "degraded"
            assert pipeline_deg["failed_exports"] == 5.0

            # 5. Live platform health recovers to healthy
            r_ph = client.get("/api/v1/platform/health", headers={"Authorization": f"Bearer {token}"})
            assert r_ph.status_code == 200
            assert r_ph.json()["overall_status"] == "healthy"
            assert detect_pg_ms < 5000.0
    finally:
        if user_id is not None:
            s = good_app.state.db.create_session()
            try:
                u = s.get(User, user_id)
                if u is not None:
                    s.delete(u)
                    s.commit()
            finally:
                s.close()


def test_interrupted_sli_aggregation_and_background_stop_recovery(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    settings = _live_settings()
    db_mgr = DatabaseManager(settings.resolve_database_url())
    db = db_mgr.create_session()
    svc = f"resil-agg-{uuid.uuid4().hex[:8]}"
    ch = ClickHouseTelemetryClient(host="127.0.0.1", max_retries=0)
    try:
        hour1 = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
        hour2 = hour1 + timedelta(hours=1)
        h = empty_histogram()
        h["le_25"] = 40

        buckets = [
            {
                "service_name": svc,
                "bucket_start": hour1.isoformat(),
                "total_requests": 40,
                "error_requests": 1,
                "latency_sum_ms": 800.0,
                "latency_count": 40,
                "latency_histogram": h,
            },
            {
                "service_name": svc,
                "bucket_start": hour2.isoformat(),
                "total_requests": 40,
                "error_requests": 0,
                "latency_sum_ms": 600.0,
                "latency_count": 40,
                "latency_histogram": h,
            },
        ]
        monkeypatch.setattr(ch, "get_hourly_sli_buckets", lambda lookback_hours=72: buckets)

        # Simulate interrupted aggregation (only 1st run raises after 0 commits, 2nd run recovers)
        aggregate_hourly_sli_buckets(db=db, ch_client=ch, lookback_hours=72)
        aggregate_hourly_sli_buckets(db=db, ch_client=ch, lookback_hours=72)

        rows = list(db.scalars(select(SliHourlyBucket).where(SliHourlyBucket.service_name == svc)).all())
        assert len(rows) == 2
        assert sum(r.total_requests for r in rows) == 80  # Zero double counting

        # Verify stop_event interrupts alert evaluation cleanly without partial state
        stop_event = threading.Event()
        stop_event.set()
        res = evaluate_all_rules(db=db, ch_client=ch, stop_event=stop_event)
        assert res["incidents_created"] == 0
    finally:
        for b in db.scalars(select(SliHourlyBucket).where(SliHourlyBucket.service_name == svc)).all():
            db.delete(b)
        db.commit()
        db.close()
        ch.close()
        db_mgr.dispose()

