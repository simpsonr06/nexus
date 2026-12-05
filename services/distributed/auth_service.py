"""Authentication Service (port 8102)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, HTTPException, Request, status
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel

from services.distributed.common import extract_correlation_id, init_service_tracer


class VerifyTokenRequest(BaseModel):
    """Token verification payload."""

    token: str


def create_auth_app(enable_otlp: bool = True) -> FastAPI:
    """Create the instrumented Auth Service FastAPI application."""
    provider = init_service_tracer("auth-service") if enable_otlp else None
    tracer = trace.get_tracer("nexus.distributed.auth")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if provider is not None:
                provider.force_flush()
                provider.shutdown()

    app = FastAPI(title="NEXUS Auth Service", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "auth-service"}

    @app.post("/auth/verify")
    def verify_token(payload: VerifyTokenRequest, request: Request) -> dict[str, object]:
        correlation_id = extract_correlation_id(request)
        with tracer.start_as_current_span("auth.verify_token") as span:
            span.set_attribute("nexus.correlation_id", correlation_id)
            is_valid = payload.token == "valid-demo-token"
            span.set_attribute("auth.valid", is_valid)
            if not is_valid:
                err = HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or missing token",
                )
                span.record_exception(err)
                span.set_status(Status(StatusCode.ERROR, "Invalid token"))
                raise err
            return {"authenticated": True, "role": "service_client"}

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_auth_app(
    enable_otlp=os.getenv("NEXUS_DEMO_ENABLE_OTLP", "true").lower() == "true"
)

