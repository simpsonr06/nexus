"""Numerical, minimum-sample, and historical rollup tests for SLI/SLO accuracy."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.core.exceptions import TelemetryStorageUnavailableError
from app.database.models.alerting import AlertRule, SliHourlyBucket, SloDefinition
from app.services.alert_evaluator import compute_slo_status, evaluate_all_rules
from app.services.sli_aggregator import (
    aggregate_hourly_sli_buckets,
    empty_histogram,
    estimate_latency_compliant_from_histogram,
    estimate_percentile_from_histogram,
    merge_histograms,
)


def test_histogram_merge_and_percentile_estimation() -> None:
    # Empty histogram returns 0.0 safely
    assert estimate_percentile_from_histogram({}, 0.95) == 0.0
    assert estimate_percentile_from_histogram(empty_histogram(), 0.99) == 0.0

    # Bucket 1: 90 fast requests in (10, 25] ms
    h1 = empty_histogram()
    h1["le_25"] = 90
    # Bucket 2: 10 slow requests in (250, 500] ms
    h2 = empty_histogram()
    h2["le_500"] = 10

    merged = merge_histograms([h1, h2])
    assert merged["le_25"] == 90
    assert merged["le_500"] == 10

    # p50 falls at rank 50 inside (10, 25]: 10 + (50/90)*15 = 18.333 ms
    p50 = estimate_percentile_from_histogram(merged, 0.50)
    assert p50 == pytest.approx(18.333, abs=0.01)

    # p95 falls at rank 95 (5th out of 10 in (250, 500]): 250 + 0.5*250 = 375.0 ms
    # (Proves we do NOT average h1's p95 (~24ms) and h2's p95 (~487ms) -> ~255ms!)
    p95 = estimate_percentile_from_histogram(merged, 0.95)
    assert p95 == pytest.approx(375.0, abs=0.01)

    # Latency compliance <= 25ms should be 90
    assert estimate_latency_compliant_from_histogram(merged, 25.0) == 90


def test_alert_minimum_sample_threshold_and_missing_telemetry(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    rule_resp = client.post(
        "/api/v1/alerts/rules",
        json={
            "name": "Min Sample Rule",
            "service_name": "checkout-svc",
            "metric_type": "error_rate",
            "threshold": 0.05,
            "window_minutes": 15,
            "severity": "sev2",
            "min_samples": 15,
        },
    )
    assert rule_resp.status_code == 201

    # 1. 5 requests with 100% errors is STILL below min_samples=15 -> insufficient_data (not firing, not ok)
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_requests": 5,
            "error_requests": 5,
            "error_rate": 1.0,
            "avg_latency_ms": 20.0,
            "p50_latency_ms": 20.0,
            "p95_latency_ms": 20.0,
            "p99_latency_ms": 20.0,
            "latency_compliant_requests": 5,
            "sample_error_trace_ids": [],
        },
    )
    ev1 = client.post("/api/v1/alerts/evaluate")
    assert ev1.status_code == 200
    outcome1 = ev1.json()["outcomes"][0]
    assert outcome1["outcome"] == "insufficient_data"
    assert outcome1["sample_count"] == 5
    assert outcome1["min_samples"] == 15
    assert ev1.json()["incidents_created"] == 0

    # 2. Storage unavailable -> storage_unavailable (distinguishable from insufficient_data & ok)
    def _raise_unavailable(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise TelemetryStorageUnavailableError("ClickHouse down")

    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        _raise_unavailable,
    )
    ev2 = client.post("/api/v1/alerts/evaluate")
    assert ev2.status_code == 200
    assert ev2.json()["outcomes"][0]["outcome"] == "storage_unavailable"


def test_slo_error_budget_math_and_minimum_samples(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    # Availability SLO: 99.5% over 3 days, min_samples=50
    slo_resp = client.post(
        "/api/v1/slos",
        json={
            "name": "Checkout Availability 99.5%",
            "service_name": "checkout-svc",
            "sli_type": "availability",
            "target_percentage": 99.5,
            "window_days": 3,
            "min_samples": 50,
        },
    )
    assert slo_resp.status_code == 201
    slo_id = slo_resp.json()["id"]

    # Case A: 0 requests -> insufficient_data (never healthy!)
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_requests": 0,
            "error_requests": 0,
            "error_rate": 0.0,
            "avg_latency_ms": 0.0,
            "p95_latency_ms": 0.0,
            "latency_compliant_requests": 0,
            "sample_error_trace_ids": [],
        },
    )
    r_zero = client.get(f"/api/v1/slos/{slo_id}/status")
    assert r_zero.status_code == 200
    assert r_zero.json()["status"] == "insufficient_data"
    assert r_zero.json()["sli_percentage"] is None

    # Case B: 49 requests with 0 errors -> still insufficient_data
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_requests": 49,
            "error_requests": 0,
            "error_rate": 0.0,
            "avg_latency_ms": 10.0,
            "p95_latency_ms": 20.0,
            "latency_compliant_requests": 49,
            "sample_error_trace_ids": [],
        },
    )
    r_low = client.get(f"/api/v1/slos/{slo_id}/status")
    assert r_low.json()["status"] == "insufficient_data"

    # Case C: 1000 requests, 4 errors -> SLI = 99.6%, budget_total = 5.0, remaining = 1.0 (20% < 25% -> at_risk), burn_rate = 0.8
    monkeypatch.setattr(
        client.app.state.telemetry.clickhouse,  # type: ignore[attr-defined]
        "get_service_sli_metrics",
        lambda service_name, window_minutes, latency_threshold_ms=None: {
            "total_requests": 1000,
            "error_requests": 4,
            "error_rate": 0.004,
            "avg_latency_ms": 12.0,
            "p95_latency_ms": 30.0,
            "latency_compliant_requests": 1000,
            "sample_error_trace_ids": [],
        },
    )
    r_risk = client.get(f"/api/v1/slos/{slo_id}/status")
    body = r_risk.json()
    assert body["status"] == "at_risk"
    assert body["total_events"] == 1000
    assert body["good_events"] == 996
    assert body["bad_events"] == 4
    assert body["sli_percentage"] == 99.6
    assert body["error_budget_total"] == 5.0
    assert body["error_budget_remaining"] == 1.0
    assert body["error_budget_remaining_pct"] == 20.0
    assert body["burn_rate"] == 0.8


def test_long_window_hybrid_slo_and_aggregation_idempotency(
    client: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    db = client.app.state.db.create_session()  # type: ignore[attr-defined]
    try:
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        old_hour = now - timedelta(days=10)
        recent_hour = now - timedelta(hours=2)

        # Mock ClickHouse returning 2 hourly buckets
        h_old = empty_histogram()
        h_old["le_50"] = 100
        h_recent = empty_histogram()
        h_recent["le_50"] = 50

        mock_buckets = [
            {
                "service_name": "billing-svc",
                "bucket_start": old_hour.isoformat(),
                "total_requests": 100,
                "error_requests": 1,
                "latency_sum_ms": 3000.0,
                "latency_count": 100,
                "latency_histogram": h_old,
            },
            {
                "service_name": "billing-svc",
                "bucket_start": recent_hour.isoformat(),
                "total_requests": 50,
                "error_requests": 0,
                "latency_sum_ms": 1500.0,
                "latency_count": 50,
                "latency_histogram": h_recent,
            },
        ]
        ch = client.app.state.telemetry.clickhouse  # type: ignore[attr-defined]
        monkeypatch.setattr(ch, "get_hourly_sli_buckets", lambda lookback_hours=72: mock_buckets)

        # Run aggregation TWICE to prove idempotency (no double-counting)
        res1 = aggregate_hourly_sli_buckets(db=db, ch_client=ch, lookback_hours=72)
        res2 = aggregate_hourly_sli_buckets(db=db, ch_client=ch, lookback_hours=72)
        assert res1["buckets_upserted"] == 2
        assert res2["buckets_upserted"] == 2

        rows = list(
            db.scalars(
                select(SliHourlyBucket).where(SliHourlyBucket.service_name == "billing-svc")
            ).all()
        )
        assert len(rows) == 2
        assert sum(r.total_requests for r in rows) == 150

        # Now test 30-day SLO combining historical bucket (old_hour: 100 req, 1 err) + raw 72h (50 req, 0 err)
        # Note: recent_hour is >= raw_cutoff so it is NOT double-counted from SliHourlyBucket!
        slo = SloDefinition(
            id=uuid.uuid4(),
            name="Billing 30d 99%",
            service_name="billing-svc",
            sli_type="availability",
            target_percentage=99.0,
            window_days=30,
            min_samples=20,
        )
        db.add(slo)
        db.commit()

        monkeypatch.setattr(
            ch,
            "get_service_sli_metrics",
            lambda service_name, window_minutes, latency_threshold_ms=None: {
                "total_requests": 50,
                "error_requests": 0,
                "error_rate": 0.0,
                "avg_latency_ms": 30.0,
                "p50_latency_ms": 30.0,
                "p95_latency_ms": 45.0,
                "p99_latency_ms": 49.0,
                "latency_compliant_requests": 50,
                "sample_error_trace_ids": [],
            },
        )
        slo_status = compute_slo_status(slo=slo, ch_client=ch, db=db)
        assert slo_status["data_source"] == "hybrid"
        assert slo_status["historical_buckets_used"] == 1
        assert slo_status["total_events"] == 150
        assert slo_status["bad_events"] == 1
        assert slo_status["good_events"] == 149
        assert slo_status["sli_percentage"] == pytest.approx(99.3333, abs=0.001)
        assert slo_status["error_budget_total"] == 1.5
        assert slo_status["error_budget_remaining"] == 0.5
        assert slo_status["status"] == "healthy"
    finally:
        db.close()

