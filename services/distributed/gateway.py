"""API Gateway service (port 8101): Client -> Auth -> Order."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os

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


class CheckoutRequest(BaseModel):
    """Checkout request payload (no PII)."""

    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=50)


def create_gateway_app(enable_otlp: bool = True) -> FastAPI:
    """Create the instrumented API Gateway FastAPI application."""
    provider = init_service_tracer("api-gateway") if enable_otlp else None
    tracer = trace.get_tracer("nexus.distributed.gateway")

    auth_url = os.getenv("NEXUS_AUTH_SERVICE_URL", "http://127.0.0.1:8102")
    order_url = os.getenv("NEXUS_ORDER_SERVICE_URL", "http://127.0.0.1:8103")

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

    app = FastAPI(title="NEXUS API Gateway", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "api-gateway"}

    @app.post("/gateway/checkout", status_code=status.HTTP_201_CREATED)
    async def checkout(
        payload: CheckoutRequest,
        request: Request,
        x_demo_token: str | None = Header(default="valid-demo-token"),
        x_fault_mode: str | None = Header(default=None),
    ) -> dict[str, object]:
        correlation_id = extract_correlation_id(request)
        http_client: httpx.AsyncClient = request.app.state.http
        current_span = trace.get_current_span()
        current_span.set_attribute("nexus.correlation_id", correlation_id)

        # 1. Authenticate via auth-service (never attach token value to span)
        auth_resp = await traced_post(
            http_client,
            tracer,
            "auth-service",
            f"{auth_url}/auth/verify",
            {"token": x_demo_token or ""},
            correlation_id,
        )
        if auth_resp.status_code != 200:
            current_span.set_status(Status(StatusCode.ERROR, "Authentication rejected"))
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication rejected by auth-service",
            )

        # 2. Forward checkout to order-service
        extra_headers: dict[str, str] = {}
        if x_fault_mode and fault_injection_enabled():
            extra_headers["X-Fault-Mode"] = x_fault_mode

        order_resp = await traced_post(
            http_client,
            tracer,
            "order-service",
            f"{order_url}/orders",
            {"product_id": payload.product_id, "quantity": payload.quantity},
            correlation_id,
            extra_headers=extra_headers,
            timeout=4.0,
        )
        if order_resp.status_code >= 400:
            current_span.set_status(
                Status(StatusCode.ERROR, f"Order service returned {order_resp.status_code}")
            )
            raise HTTPException(
                status_code=order_resp.status_code,
                detail=order_resp.json().get("detail", "Order processing failed"),
            )

        data = order_resp.json()
        data["correlation_id"] = correlation_id
        return data

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_gateway_app(
    enable_otlp=os.getenv("NEXUS_DEMO_ENABLE_OTLP", "true").lower() == "true"
)

