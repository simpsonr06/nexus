"""Order Service (port 8103): validates order and calls Inventory Service."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
import uuid

from fastapi import FastAPI, Header, HTTPException, Request, status
import httpx
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field

from services.distributed.common import (
    extract_correlation_id,
    fault_injection_enabled,
    init_service_tracer,
    traced_post,
)


class OrderCreateRequest(BaseModel):
    """Order creation request."""

    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=50)


def create_order_app(enable_otlp: bool = True) -> FastAPI:
    """Create the instrumented Order Service FastAPI application."""
    provider = init_service_tracer("order-service") if enable_otlp else None
    tracer = trace.get_tracer("nexus.distributed.order")

    inventory_url = os.getenv("NEXUS_INVENTORY_SERVICE_URL", "http://127.0.0.1:8104")
    downstream_timeout = float(os.getenv("NEXUS_INVENTORY_TIMEOUT_SEC", "1.5"))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.http = httpx.AsyncClient()
        try:
            yield
        finally:
            await app.state.http.aclose()
            if provider is not None:
                provider.force_flush()
                provider.shutdown()

    app = FastAPI(title="NEXUS Order Service", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "order-service"}

    @app.post("/orders", status_code=status.HTTP_201_CREATED)
    async def create_order(
        payload: OrderCreateRequest,
        request: Request,
        x_fault_mode: str | None = Header(default=None),
    ) -> dict[str, object]:
        correlation_id = extract_correlation_id(request)
        http_client: httpx.AsyncClient = request.app.state.http

        with tracer.start_as_current_span("orders.process") as span:
            span.set_attribute("nexus.correlation_id", correlation_id)
            span.set_attribute("order.product_id", payload.product_id)
            span.set_attribute("order.quantity", payload.quantity)

            extra_headers: dict[str, str] = {}
            if x_fault_mode and fault_injection_enabled():
                extra_headers["X-Fault-Mode"] = x_fault_mode

            try:
                inv_resp = await traced_post(
                    http_client,
                    tracer,
                    "inventory-service",
                    f"{inventory_url}/inventory/reserve",
                    {"product_id": payload.product_id, "quantity": payload.quantity},
                    correlation_id,
                    extra_headers=extra_headers,
                    timeout=downstream_timeout,
                )
            except httpx.TimeoutException as exc:
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR, "Inventory service timeout"))
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="Inventory service timed out",
                ) from exc

            if inv_resp.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR, "Inventory service failure"))
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Inventory service failed",
                )

            order_id = str(uuid.uuid4())
            span.set_attribute("order.id", order_id)
            return {
                "order_id": order_id,
                "product_id": payload.product_id,
                "quantity": payload.quantity,
                "status": "confirmed",
                "inventory": inv_resp.json(),
            }

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_order_app(
    enable_otlp=os.getenv("NEXUS_DEMO_ENABLE_OTLP", "true").lower() == "true"
)

