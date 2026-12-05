"""Unit tests for the instrumented sample application and span generation."""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
import sys

from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

SAMPLE_APP_DIR = Path(__file__).resolve().parents[1]


def _load_create_sample_app():  # type: ignore[no-untyped-def]
    # Isolate sample_app's `app` package from services/api's `app` package
    saved_app_modules = {
        k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")
    }
    for k in saved_app_modules:
        sys.modules.pop(k, None)
    sys.path.insert(0, str(SAMPLE_APP_DIR))
    try:
        mod = importlib.import_module("app.main")
        return mod.create_sample_app
    finally:
        if str(SAMPLE_APP_DIR) in sys.path:
            sys.path.remove(str(SAMPLE_APP_DIR))
        for k in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            sys.modules.pop(k, None)
        sys.modules.update(saved_app_modules)


def test_sample_app_endpoints_and_span_generation() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    create_sample_app = _load_create_sample_app()
    app = create_sample_app(enable_otlp=False)
    with TestClient(app) as client:
        health = client.get("/demo/health")
        assert health.status_code == 200
        assert health.json()["service"] == "nexus-demo-store"

        products = client.get("/demo/products")
        assert products.status_code == 200
        assert len(products.json()["items"]) == 3

        order = client.post("/demo/orders", json={"product_id": "prod-1", "quantity": 2})
        assert order.status_code == 201
        order_id = order.json()["id"]
        assert order.json()["total_cents"] == 9800

        fetched = client.get(f"/demo/orders/{order_id}")
        assert fetched.status_code == 200
        assert fetched.json()["id"] == order_id

        missing = client.get("/demo/orders/does-not-exist")
        assert missing.status_code == 404

    spans = exporter.get_finished_spans()
    span_names = {s.name for s in spans}
    assert "db.query.products" in span_names
    assert "orders.create" in span_names
    assert "db.insert.order" in span_names
    assert "db.get.order" in span_names

    orders_create = next(s for s in spans if s.name == "orders.create")
    db_insert = next(s for s in spans if s.name == "db.insert.order")
    assert db_insert.context.trace_id == orders_create.context.trace_id
    assert db_insert.parent is not None
    assert db_insert.parent.span_id == orders_create.context.span_id
