"""Live distributed tracing end-to-end acceptance test across 4 independent processes.

Run with:
    NEXUS_RUN_E2E=1 services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_distributed_e2e.py -v -s
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_RUN_E2E") != "1",
    reason="Set NEXUS_RUN_E2E=1 to run live multi-service distributed E2E tests.",
)


def _wait_for_health(url: str, timeout_sec: float = 15.0) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Service did not become healthy at {url}")


def test_live_distributed_tracing_and_service_map() -> None:
    """Start 4 independent services, run normal + fault scenarios, verify ClickHouse & service-map."""
    py = str(API_DIR / ".venv" / "Scripts" / "python.exe")
    env = os.environ.copy()
    env["NEXUS_ENABLE_FAULT_INJECTION"] = "true"
    env["NEXUS_INVENTORY_TIMEOUT_SEC"] = "1.5"
    env["NEXUS_DEMO_ENABLE_OTLP"] = "true"
    env.setdefault("POSTGRES_HOST", "127.0.0.1")
    env.setdefault("POSTGRES_DB", "nexus")
    env.setdefault("POSTGRES_USER", "nexus")
    env.setdefault("POSTGRES_PASSWORD", "change-me-postgres")

    specs = [
        ("services.distributed.auth_service:app", 8102),
        ("services.distributed.inventory_service:app", 8104),
        ("services.distributed.order_service:app", 8103),
        ("services.distributed.gateway:app", 8101),
    ]
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for target, port in specs:
            proc = subprocess.Popen(
                [py, "-m", "uvicorn", target, "--host", "127.0.0.1", "--port", str(port)],
                cwd=str(ROOT_DIR),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            procs.append(proc)

        for _, port in specs:
            _wait_for_health(f"http://127.0.0.1:{port}/health")

        # 1. Normal request
        r_ok = httpx.post(
            "http://127.0.0.1:8101/gateway/checkout",
            json={"product_id": "prod-1", "quantity": 2},
            headers={"X-Demo-Token": "valid-demo-token"},
            timeout=5.0,
        )
        assert r_ok.status_code == 201
        assert r_ok.json()["inventory"]["postgres_verified"] is True

        # 2. Inventory latency injection
        r_lat = httpx.post(
            "http://127.0.0.1:8101/gateway/checkout",
            json={"product_id": "prod-2", "quantity": 1},
            headers={"X-Demo-Token": "valid-demo-token", "X-Fault-Mode": "latency"},
            timeout=5.0,
        )
        assert r_lat.status_code == 201

        # 3. Inventory failure
        r_err = httpx.post(
            "http://127.0.0.1:8101/gateway/checkout",
            json={"product_id": "prod-1", "quantity": 1},
            headers={"X-Demo-Token": "valid-demo-token", "X-Fault-Mode": "error"},
            timeout=5.0,
        )
        assert r_err.status_code == 502

        # 4. Auth rejection
        r_auth = httpx.post(
            "http://127.0.0.1:8101/gateway/checkout",
            json={"product_id": "prod-1", "quantity": 1},
            headers={"X-Demo-Token": "invalid-token"},
            timeout=5.0,
        )
        assert r_auth.status_code == 401

        # 5. Downstream timeout
        r_to = httpx.post(
            "http://127.0.0.1:8101/gateway/checkout",
            json={"product_id": "prod-1", "quantity": 1},
            headers={"X-Demo-Token": "valid-demo-token", "X-Fault-Mode": "timeout"},
            timeout=6.0,
        )
        assert r_to.status_code == 504
    finally:
        for proc in procs:
            proc.terminate()
        for proc in procs:
            proc.wait(timeout=5)

    # Wait for Collector batch flush to ClickHouse
    time.sleep(4)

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
        svc_resp = api_client.get("/api/v1/telemetry/services?window_minutes=60")
        assert svc_resp.status_code == 200
        svc_names = {s["service_name"] for s in svc_resp.json()["items"]}
        assert {
            "api-gateway",
            "auth-service",
            "order-service",
            "inventory-service",
        }.issubset(svc_names)

        map_resp = api_client.get("/api/v1/telemetry/service-map?window_minutes=60")
        assert map_resp.status_code == 200
        edges = {(e["source"], e["target"]) for e in map_resp.json()["edges"]}
        assert ("api-gateway", "auth-service") in edges
        assert ("api-gateway", "order-service") in edges
        assert ("order-service", "inventory-service") in edges

        traces_resp = api_client.get(
            "/api/v1/telemetry/traces?service_name=api-gateway&limit=10"
        )
        assert traces_resp.status_code == 200
        gw_traces = traces_resp.json()["items"]
        assert len(gw_traces) >= 1

        # Verify a distributed trace spans multiple services with shared trace_id
        multi_trace = next(
            (t for t in gw_traces if t["span_count"] >= 4 and t["status"] == "OK"),
            gw_traces[0],
        )
        detail = api_client.get(f"/api/v1/telemetry/traces/{multi_trace['trace_id']}")
        assert detail.status_code == 200
        detail_data = detail.json()
        assert len(detail_data["services"]) >= 3

