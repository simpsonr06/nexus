"""Instrumented sample FastAPI service generating real OTel traces and metrics."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
import sqlite3
import time
import uuid

from fastapi import FastAPI, HTTPException, Request, Response, status
from opentelemetry import metrics, trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field

from app.telemetry import configure_telemetry


class OrderCreate(BaseModel):
    """Order creation request (no PII)."""

    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=100)


class OrderRead(BaseModel):
    """Order response schema."""

    id: str
    product_id: str
    quantity: int
    total_cents: int
    status: str


def _init_demo_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE products (id TEXT PRIMARY KEY, name TEXT NOT NULL, price_cents INTEGER NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE orders (id TEXT PRIMARY KEY, product_id TEXT NOT NULL, quantity INTEGER NOT NULL, total_cents INTEGER NOT NULL, status TEXT NOT NULL)"
    )
    conn.executemany(
        "INSERT INTO products (id, name, price_cents) VALUES (?, ?, ?)",
        [
            ("prod-1", "Telemetry Gateway License", 4900),
            ("prod-2", "Trace Retention Add-on", 1900),
            ("prod-3", "Alerting Pack", 2900),
        ],
    )
    conn.commit()
    return conn


def create_sample_app(enable_otlp: bool = True) -> FastAPI:
    """Create the instrumented sample FastAPI application."""
    tracer_provider = None
    meter_provider = None
    if enable_otlp:
        tracer_provider, meter_provider = configure_telemetry()

    tracer = trace.get_tracer("nexus.demo.store")
    meter = metrics.get_meter("nexus.demo.store")
    request_counter = meter.create_counter(
        name="demo_http_requests_total",
        description="Total HTTP requests handled by the demo store",
        unit="1",
    )
    request_duration = meter.create_histogram(
        name="demo_http_request_duration_ms",
        description="HTTP request duration in milliseconds",
        unit="ms",
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.demo_db = _init_demo_db()
        try:
            yield
        finally:
            app.state.demo_db.close()
            if tracer_provider is not None:
                tracer_provider.force_flush()
                tracer_provider.shutdown()
            if meter_provider is not None:
                meter_provider.force_flush()
                meter_provider.shutdown()

    app = FastAPI(title="NEXUS Demo Store", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def record_http_metrics(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        attrs = {
            "http.request.method": request.method,
            "http.route": request.url.path,
            "http.response.status_code": response.status_code,
        }
        request_counter.add(1, attrs)
        request_duration.record(elapsed_ms, attrs)
        return response

    @app.get("/demo/health")
    def demo_health() -> dict[str, str]:
        return {"status": "ok", "service": "nexus-demo-store"}

    @app.get("/demo/products")
    def list_products(request: Request) -> dict[str, list[dict[str, object]]]:
        conn: sqlite3.Connection = request.app.state.demo_db
        with tracer.start_as_current_span("db.query.products") as span:
            span.set_attribute("db.system.name", "sqlite")
            span.set_attribute("db.operation.name", "SELECT")
            span.set_attribute("db.collection.name", "products")
            rows = conn.execute("SELECT id, name, price_cents FROM products").fetchall()
            span.set_attribute("db.result.count", len(rows))
        return {"items": [dict(row) for row in rows]}

    @app.post("/demo/orders", response_model=OrderRead, status_code=status.HTTP_201_CREATED)
    def create_order(payload: OrderCreate, request: Request) -> OrderRead:
        conn: sqlite3.Connection = request.app.state.demo_db
        with tracer.start_as_current_span("orders.create") as parent_span:
            parent_span.set_attribute("order.product_id", payload.product_id)
            parent_span.set_attribute("order.quantity", payload.quantity)

            with tracer.start_as_current_span("db.lookup.product") as lookup_span:
                lookup_span.set_attribute("db.system.name", "sqlite")
                lookup_span.set_attribute("db.operation.name", "SELECT")
                product = conn.execute(
                    "SELECT id, price_cents FROM products WHERE id = ?",
                    (payload.product_id,),
                ).fetchone()

            if product is None:
                err = HTTPException(status_code=404, detail="Product not found")
                parent_span.record_exception(err)
                parent_span.set_status(Status(StatusCode.ERROR, "Product not found"))
                raise err

            order_id = str(uuid.uuid4())
            total_cents = int(product["price_cents"]) * payload.quantity

            with tracer.start_as_current_span("db.insert.order") as insert_span:
                insert_span.set_attribute("db.system.name", "sqlite")
                insert_span.set_attribute("db.operation.name", "INSERT")
                conn.execute(
                    "INSERT INTO orders (id, product_id, quantity, total_cents, status) VALUES (?, ?, ?, ?, ?)",
                    (order_id, payload.product_id, payload.quantity, total_cents, "confirmed"),
                )
                conn.commit()

            parent_span.set_attribute("order.id", order_id)
            return OrderRead(
                id=order_id,
                product_id=payload.product_id,
                quantity=payload.quantity,
                total_cents=total_cents,
                status="confirmed",
            )

    @app.get("/demo/orders/{order_id}", response_model=OrderRead)
    def get_order(order_id: str, request: Request) -> OrderRead:
        conn: sqlite3.Connection = request.app.state.demo_db
        with tracer.start_as_current_span("db.get.order") as span:
            span.set_attribute("db.system.name", "sqlite")
            span.set_attribute("db.operation.name", "SELECT")
            span.set_attribute("order.id", order_id)
            row = conn.execute(
                "SELECT id, product_id, quantity, total_cents, status FROM orders WHERE id = ?",
                (order_id,),
            ).fetchone()
            if row is None:
                err = HTTPException(status_code=404, detail="Order not found")
                span.record_exception(err)
                span.set_status(Status(StatusCode.ERROR, "Order not found"))
                raise err
            return OrderRead(**dict(row))

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_sample_app(enable_otlp=os.getenv("NEXUS_DEMO_ENABLE_OTLP", "true").lower() == "true")
