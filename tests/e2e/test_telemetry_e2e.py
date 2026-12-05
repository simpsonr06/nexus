"""End-to-end telemetry acceptance test against live Docker infrastructure.

Run with:
    NEXUS_RUN_E2E=1 services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_telemetry_e2e.py -v
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"
SAMPLE_DIR = ROOT_DIR / "services" / "sample_app"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_RUN_E2E") != "1",
    reason="Set NEXUS_RUN_E2E=1 to run live Docker telemetry end-to-end tests.",
)


def test_end_to_end_telemetry_ingestion_and_retrieval() -> None:
    """Verify: sample app -> OTel Collector -> ClickHouse & Prometheus -> NEXUS API."""
    # 1. Verify Collector health endpoint
    collector_health = httpx.get("http://127.0.0.1:13133/", timeout=5.0)
    assert collector_health.status_code == 200

    # 2. Generate real traces & metrics from the instrumented sample app
    import importlib

    saved_app_modules = {
        k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")
    }
    for k in saved_app_modules:
        sys.modules.pop(k, None)
    sys.path.insert(0, str(SAMPLE_DIR))
    try:
        sample_main = importlib.import_module("app.main")
        sample_app = sample_main.create_sample_app(enable_otlp=True)
    finally:
        if str(SAMPLE_DIR) in sys.path:
            sys.path.remove(str(SAMPLE_DIR))
        for k in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            sys.modules.pop(k, None)
        sys.modules.update(saved_app_modules)

    with TestClient(sample_app) as demo_client:
        assert demo_client.get("/demo/health").status_code == 200
        assert demo_client.get("/demo/products").status_code == 200
        order_resp = demo_client.post(
            "/demo/orders", json={"product_id": "prod-1", "quantity": 3}
        )
        assert order_resp.status_code == 201
        order_id = order_resp.json()["id"]
        assert demo_client.get(f"/demo/orders/{order_id}").status_code == 200
        assert demo_client.get("/demo/orders/nonexistent-order").status_code == 404

    # 3. Allow Collector batch processor + Prometheus scrape interval to flush
    time.sleep(6)

    # 4. Query NEXUS API backed by live ClickHouse & Prometheus
    settings = Settings(
        NEXUS_ENV="development",
        CLICKHOUSE_HOST=os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        CLICKHOUSE_PORT=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        CLICKHOUSE_DB=os.getenv("CLICKHOUSE_DB", "nexus_telemetry"),
        CLICKHOUSE_USER=os.getenv("CLICKHOUSE_USER", "nexus"),
        CLICKHOUSE_PASSWORD=os.getenv("CLICKHOUSE_PASSWORD", "change-me-clickhouse"),
        PROMETHEUS_URL=os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090"),
    )
    nexus_app = create_app(settings=settings)
    with TestClient(nexus_app) as api_client:
        overview = api_client.get("/api/v1/telemetry/overview?window_minutes=60")
        assert overview.status_code == 200
        ov_data = overview.json()
        assert ov_data["total_traces"] >= 1
        assert ov_data["total_spans"] >= 1
        assert ov_data["prometheus_status"] == "ok"

        services = api_client.get("/api/v1/telemetry/services?window_minutes=60")
        assert services.status_code == 200
        svc_names = [s["service_name"] for s in services.json()["items"]]
        assert "nexus-demo-store" in svc_names

        traces = api_client.get(
            "/api/v1/telemetry/traces?service_name=nexus-demo-store&limit=10"
        )
        assert traces.status_code == 200
        trace_items = traces.json()["items"]
        assert len(trace_items) >= 1

        # Fetch full trace detail and verify span structure
        target_trace_id = trace_items[0]["trace_id"]
        detail = api_client.get(f"/api/v1/telemetry/traces/{target_trace_id}")
        assert detail.status_code == 200
        detail_data = detail.json()
        assert detail_data["trace_id"] == target_trace_id
        assert detail_data["span_count"] >= 1
        assert "nexus-demo-store" in detail_data["services"]

        metrics_resp = api_client.get("/api/v1/telemetry/metrics")
        assert metrics_resp.status_code == 200
        metrics_data = metrics_resp.json()
        assert metrics_data["targets_up"] >= 1
        assert len(metrics_data["collector_metrics"]) >= 1
