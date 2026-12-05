"""Integration tests for the 4-service distributed chain, W3C propagation, and fault injection."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys

os.environ["NEXUS_DEMO_ENABLE_OTLP"] = "false"

import httpx
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
import pytest

ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.distributed.auth_service import create_auth_app  # noqa: E402
from services.distributed.gateway import create_gateway_app  # noqa: E402
from services.distributed.inventory_service import create_inventory_app  # noqa: E402
from services.distributed.order_service import create_order_app  # noqa: E402


class _RoutingTransport(httpx.AsyncBaseTransport):
    """Routes HTTP requests across the 4 ASGI apps in-process for deterministic integration tests."""

    def __init__(self, apps_by_port: dict[int, object]) -> None:
        self.transports = {
            port: httpx.ASGITransport(app=app)  # type: ignore[arg-type]
            for port, app in apps_by_port.items()
        }

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        port = request.url.port or 80
        transport = self.transports[port]
        timeout = request.extensions.get("timeout", {}).get("read")
        coro = transport.handle_async_request(request)
        if timeout:
            try:
                return await asyncio.wait_for(coro, timeout=float(timeout))
            except asyncio.TimeoutError as exc:
                raise httpx.ReadTimeout("Simulated ASGI read timeout", request=request) from exc
        return await coro


@pytest.mark.anyio
async def test_distributed_checkout_trace_propagation_and_fault_modes(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    monkeypatch.setenv("NEXUS_ENABLE_FAULT_INJECTION", "false")
    monkeypatch.setenv("NEXUS_INVENTORY_TIMEOUT_SEC", "0.25")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_HOST", raising=False)

    auth_app = create_auth_app(enable_otlp=False)
    inv_app = create_inventory_app(enable_otlp=False)
    order_app = create_order_app(enable_otlp=False)
    gw_app = create_gateway_app(enable_otlp=False)

    routing = _RoutingTransport({8102: auth_app, 8103: order_app, 8104: inv_app})

    async with (
        auth_app.router.lifespan_context(auth_app),
        inv_app.router.lifespan_context(inv_app),
        order_app.router.lifespan_context(order_app),
        gw_app.router.lifespan_context(gw_app),
    ):
        order_app.state.http = httpx.AsyncClient(transport=routing)
        gw_app.state.http = httpx.AsyncClient(transport=routing)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gw_app),
            base_url="http://127.0.0.1:8101",
        ) as client:
            # 1. Normal request
            ok_resp = await client.post(
                "/gateway/checkout",
                json={"product_id": "prod-1", "quantity": 2},
                headers={"X-Demo-Token": "valid-demo-token"},
            )
            assert ok_resp.status_code == 201
            assert ok_resp.json()["inventory"]["reserved"] is True

            # 2. Fault injection disabled by default -> X-Fault-Mode: error is ignored
            safe_resp = await client.post(
                "/gateway/checkout",
                json={"product_id": "prod-1", "quantity": 1},
                headers={"X-Demo-Token": "valid-demo-token", "X-Fault-Mode": "error"},
            )
            assert safe_resp.status_code == 201

            # 3. Auth rejection
            unauth_resp = await client.post(
                "/gateway/checkout",
                json={"product_id": "prod-1", "quantity": 1},
                headers={"X-Demo-Token": "invalid-token"},
            )
            assert unauth_resp.status_code == 401

            # 4. Enable fault injection -> error -> 502 Bad Gateway
            monkeypatch.setenv("NEXUS_ENABLE_FAULT_INJECTION", "true")
            err_resp = await client.post(
                "/gateway/checkout",
                json={"product_id": "prod-1", "quantity": 1},
                headers={"X-Demo-Token": "valid-demo-token", "X-Fault-Mode": "error"},
            )
            assert err_resp.status_code == 502

            # 5. Downstream timeout -> 504 Gateway Timeout
            to_resp = await client.post(
                "/gateway/checkout",
                json={"product_id": "prod-1", "quantity": 1},
                headers={"X-Demo-Token": "valid-demo-token", "X-Fault-Mode": "timeout"},
            )
            assert to_resp.status_code == 504

    spans = exporter.get_finished_spans()
    span_names = {s.name for s in spans}
    assert "auth.verify_token" in span_names
    assert "orders.process" in span_names
    assert "inventory.reserve" in span_names

    # Verify W3C Trace Context propagation shares trace_id across services
    ok_orders = next(s for s in spans if s.name == "orders.process")
    assert any(
        s.name == "inventory.reserve" and s.context.trace_id == ok_orders.context.trace_id
        for s in spans
    )
