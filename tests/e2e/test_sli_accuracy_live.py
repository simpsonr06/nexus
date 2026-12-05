"""Live ClickHouse & PostgreSQL integration tests for Stage 7.3 SLI/SLO accuracy.

Run with:
    NEXUS_RUN_E2E=1 services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_sli_accuracy_live.py -v -s
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import uuid

import httpx
import pytest
from sqlalchemy import select

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import Settings  # noqa: E402
from app.database.models.alerting import AlertRule, SliHourlyBucket, SloDefinition  # noqa: E402
from app.database.models.incident import Incident  # noqa: E402
from app.database.session import DatabaseManager  # noqa: E402
from app.services.alert_evaluator import compute_slo_status, evaluate_all_rules  # noqa: E402
from app.services.sli_aggregator import aggregate_hourly_sli_buckets  # noqa: E402
from app.services.telemetry_client import ClickHouseTelemetryClient  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_RUN_E2E") != "1",
    reason="Set NEXUS_RUN_E2E=1 to run live ClickHouse/PostgreSQL SLI accuracy tests.",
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
    )


def _ch_exec(settings: Settings, sql: str) -> None:
    headers = {}
    if settings.clickhouse_user:
        headers["X-ClickHouse-User"] = settings.clickhouse_user
    if settings.clickhouse_password is not None:
        headers["X-ClickHouse-Key"] = settings.clickhouse_password
    resp = httpx.post(
        f"http://{settings.clickhouse_host}:{settings.clickhouse_port}",
        params={"database": settings.clickhouse_db},
        content=sql.encode("utf-8"),
        headers=headers,
        timeout=10.0,
    )
    resp.raise_for_status()


def test_live_clickhouse_denominators_percentiles_and_rollup() -> None:
    settings = _live_settings()
    ch = ClickHouseTelemetryClient(
        host=settings.clickhouse_host,
        port=settings.clickhouse_port,
        database=settings.clickhouse_db,
        user=settings.clickhouse_user,
        password=settings.clickhouse_password,
    )
    db_mgr = DatabaseManager(settings.resolve_database_url())
    suffix = uuid.uuid4().hex[:8]
    svc_a = f"sli-test-a-{suffix}"
    svc_b = f"sli-test-b-{suffix}"
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")

    db = db_mgr.create_session()
    rule_id: uuid.UUID | None = None
    slo_id: uuid.UUID | None = None

    try:
        # Insert 100 valid Server requests for svc_a with durations 1ms..100ms,
        # 4 errors (2 via StatusCode='Error', 2 via http.status_code='503'),
        # PLUS 300 child Internal/Client spans (0.01ms) that MUST be excluded from denominator,
        # PLUS 1 malformed span with empty SpanId that MUST be excluded.
        values: list[str] = []
        for i in range(1, 101):
            trace_id = f"{i:032x}"
            server_span_id = f"{i:016x}"
            duration_ns = i * 1_000_000  # i ms in nanoseconds
            status_code = "Error" if i in (99, 100) else "Unset"
            attrs = "{'http.status_code':'503'}" if i in (97, 98) else "{'http.status_code':'200'}"
            values.append(
                f"('{now_str}','{trace_id}','{server_span_id}','','POST /checkout','Server','{svc_a}',{duration_ns},'{status_code}',{attrs})"
            )
            # 2 Internal child spans + 1 Client child span per trace
            for c in range(1, 3):
                child_id = f"{(i * 10 + c):016x}"
                values.append(
                    f"('{now_str}','{trace_id}','{child_id}','{server_span_id}','http.send','Internal','{svc_a}',10000,'Unset',{{}})"
                )
            client_id = f"{(i * 10 + 9):016x}"
            values.append(
                f"('{now_str}','{trace_id}','{client_id}','{server_span_id}','HTTP POST svc_b','Client','{svc_a}',500000,'Unset',{{}})"
            )
            # Downstream Server span in svc_b for trace 1..10
            if i <= 10:
                b_span_id = f"{(i * 100 + 1):016x}"
                values.append(
                    f"('{now_str}','{trace_id}','{b_span_id}','{client_id}','POST /reserve','Server','{svc_b}',2000000,'Unset',{{}})"
                )

        # Malformed span with empty SpanId -> must be excluded
        values.append(
            f"('{now_str}','{'f'*32}','','','bad.span','Server','{svc_a}',999000000,'Error',{{}})"
        )

        insert_sql = (
            "INSERT INTO otel_traces "
            "(Timestamp, TraceId, SpanId, ParentSpanId, SpanName, SpanKind, ServiceName, Duration, StatusCode, SpanAttributes) "
            "VALUES " + ",".join(values)
        )
        _ch_exec(settings, insert_sql)

        # 1. Verify svc_a SLI metrics: 100 requests (NOT 401 spans!), 4 errors -> 0.04 error_rate
        sli_a = ch.get_service_sli_metrics(
            service_name=svc_a,
            window_minutes=15,
            latency_threshold_ms=80.0,
        )
        assert sli_a["total_requests"] == 100
        assert sli_a["error_requests"] == 4
        assert sli_a["error_rate"] == pytest.approx(0.04, abs=1e-6)
        assert sli_a["avg_latency_ms"] == pytest.approx(50.5, abs=0.1)
        assert 49.0 <= sli_a["p50_latency_ms"] <= 51.0
        assert 94.0 <= sli_a["p95_latency_ms"] <= 96.0
        assert 98.0 <= sli_a["p99_latency_ms"] <= 100.0
        assert sli_a["latency_compliant_requests"] == 80

        # 2. Verify svc_b received exactly 10 Server requests
        sli_b = ch.get_service_sli_metrics(service_name=svc_b, window_minutes=15)
        assert sli_b["total_requests"] == 10
        assert sli_b["error_requests"] == 0

        # 3. Verify hourly rollup aggregation + idempotency into live PostgreSQL
        agg1 = aggregate_hourly_sli_buckets(db=db, ch_client=ch, lookback_hours=2)
        agg2 = aggregate_hourly_sli_buckets(db=db, ch_client=ch, lookback_hours=2)
        assert agg1["buckets_upserted"] >= 2
        assert agg2["buckets_upserted"] >= 2

        buckets_a = list(
            db.scalars(
                select(SliHourlyBucket).where(SliHourlyBucket.service_name == svc_a)
            ).all()
        )
        assert len(buckets_a) == 1
        assert buckets_a[0].total_requests == 100
        assert buckets_a[0].error_requests == 4

        # 4. Verify SLO evaluation & Alert evaluation against real ClickHouse data
        slo = SloDefinition(
            name=f"Live SLO {suffix}",
            service_name=svc_a,
            sli_type="availability",
            target_percentage=99.0,
            window_days=1,
            min_samples=20,
        )
        db.add(slo)
        rule = AlertRule(
            name=f"Live Alert {suffix}",
            service_name=svc_a,
            metric_type="error_rate",
            threshold=0.02,
            window_minutes=15,
            severity="sev2",
            enabled=True,
            cooldown_minutes=15,
            min_samples=20,
        )
        db.add(rule)
        db.commit()
        slo_id = slo.id
        rule_id = rule.id

        slo_status = compute_slo_status(slo=slo, ch_client=ch, db=db)
        assert slo_status["status"] == "breached"
        assert slo_status["total_events"] == 100
        assert slo_status["bad_events"] == 4
        assert slo_status["sli_percentage"] == 96.0
        assert slo_status["error_budget_total"] == 1.0
        assert slo_status["burn_rate"] == 4.0

        eval_summary = evaluate_all_rules(db=db, ch_client=ch)
        matching = [o for o in eval_summary["outcomes"] if o["rule_id"] == rule_id]
        assert len(matching) == 1
        assert matching[0]["outcome"] == "firing_new_incident"
        assert matching[0]["sample_count"] == 100
    finally:
        # Clean up synthetic ClickHouse spans and PostgreSQL test rows
        try:
            _ch_exec(
                settings,
                f"ALTER TABLE otel_traces DELETE WHERE ServiceName IN ('{svc_a}', '{svc_b}') SETTINGS mutations_sync = 1",
            )
        except Exception:
            pass
        if rule_id is not None:
            for inc in db.scalars(select(Incident).where(Incident.rule_id == rule_id)).all():
                db.delete(inc)
            r = db.get(AlertRule, rule_id)
            if r is not None:
                db.delete(r)
        if slo_id is not None:
            s = db.get(SloDefinition, slo_id)
            if s is not None:
                db.delete(s)
        for b in db.scalars(
            select(SliHourlyBucket).where(SliHourlyBucket.service_name.in_([svc_a, svc_b]))
        ).all():
            db.delete(b)
        db.commit()
        db.close()
        ch.close()
        db_mgr.dispose()

