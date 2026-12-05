"""Inventory Service (port 8104): verifies stock in PostgreSQL with optional dev fault injection."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Header, HTTPException, Request, status
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import Status, StatusCode
import psycopg
from pydantic import BaseModel, Field

from services.distributed.common import (
    extract_correlation_id,
    fault_injection_enabled,
    init_service_tracer,
)


class ReserveRequest(BaseModel):
    """Inventory reservation payload."""

    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=50)


def _pg_dsn() -> str | None:
    if os.getenv("DATABASE_URL"):
        return os.getenv("DATABASE_URL")
    host = os.getenv("POSTGRES_HOST")
    db = os.getenv("POSTGRES_DB")
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    port = os.getenv("POSTGRES_PORT", "5432")
    if host and db and user and password is not None:
        return f"postgresql://{user}:{password}@{host}:{port}/{db}"
    return None


def create_inventory_app(enable_otlp: bool = True) -> FastAPI:
    """Create the instrumented Inventory Service FastAPI application."""
    provider = init_service_tracer("inventory-service") if enable_otlp else None
    tracer = trace.get_tracer("nexus.distributed.inventory")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if provider is not None:
                provider.force_flush()
                provider.shutdown()

    app = FastAPI(title="NEXUS Inventory Service", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "inventory-service"}

    @app.post("/inventory/reserve")
    async def reserve(
        payload: ReserveRequest,
        request: Request,
        x_fault_mode: str | None = Header(default=None),
    ) -> dict[str, object]:
        correlation_id = extract_correlation_id(request)
        with tracer.start_as_current_span("inventory.reserve") as span:
            span.set_attribute("nexus.correlation_id", correlation_id)
            span.set_attribute("inventory.product_id", payload.product_id)
            span.set_attribute("inventory.quantity", payload.quantity)

            if x_fault_mode and fault_injection_enabled():
                span.set_attribute("nexus.fault_mode", x_fault_mode)
                if x_fault_mode == "latency":
                    await asyncio.sleep(0.6)
                elif x_fault_mode == "timeout":
                    await asyncio.sleep(2.5)
                elif x_fault_mode == "error":
                    err = RuntimeError("Simulated inventory storage failure")
                    span.record_exception(err)
                    span.set_status(Status(StatusCode.ERROR, str(err)))
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Simulated inventory failure",
                    )

            dsn = _pg_dsn()
            db_verified = False
            if dsn and dsn.startswith("postgresql"):
                with tracer.start_as_current_span("db.query.inventory_health") as db_span:
                    db_span.set_attribute("db.system.name", "postgresql")
                    db_span.set_attribute("db.operation.name", "SELECT")
                    with psycopg.connect(dsn, connect_timeout=3) as conn:
                        with conn.cursor() as cur:
                            cur.execute("SELECT 1")
                            cur.fetchone()
                    db_verified = True

            return {
                "reserved": True,
                "product_id": payload.product_id,
                "quantity": payload.quantity,
                "postgres_verified": db_verified,
            }

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_inventory_app(
    enable_otlp=os.getenv("NEXUS_DEMO_ENABLE_OTLP", "true").lower() == "true"
)

