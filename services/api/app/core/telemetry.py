"""OpenTelemetry self-instrumentation setup for the NEXUS FastAPI control plane."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter

from app.core.config import Settings

logger = logging.getLogger(__name__)


def configure_otel(
    app: FastAPI,
    settings: Settings,
    *,
    exporter: SpanExporter | None = None,
) -> TracerProvider | None:
    """Attach OpenTelemetry FastAPI instrumentation without recursive HTTP loops."""
    should_enable = exporter is not None or (
        settings.otel_enabled and settings.nexus_env.lower() != "test"
    )
    if not should_enable:
        return None

    resource = Resource.create(
        {
            "service.name": settings.otel_service_name,
            "deployment.environment": settings.nexus_env,
        }
    )
    provider = TracerProvider(resource=resource)

    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif settings.otel_exporter_otlp_endpoint:
        endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/")
        otlp_exporter = OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces", timeout=5.0)
        provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
        # Only set global TracerProvider in real OTLP mode, not when an isolated test exporter is passed
        trace.set_tracer_provider(provider)
    # Exclude /health, /ready, /metrics to avoid health/scrape noise; do NOT instrument httpx
    # globally so OTLP/ClickHouse/Prometheus calls cannot trigger recursive export loops.
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls=r"://[^/]+/health$,://[^/]+/ready$,://[^/]+/metrics$",
    )
    logger.info(
        "OpenTelemetry FastAPI instrumentation enabled.",
        extra={"event": "otel_configured"},
    )
    return provider


def shutdown_otel(provider: Any) -> None:
    """Flush and shut down the configured TracerProvider cleanly."""
    if provider is not None and hasattr(provider, "shutdown"):
        try:
            provider.shutdown()
        except Exception as exc:
            logger.warning(
                "OpenTelemetry provider shutdown failed: %s",
                type(exc).__name__,
                extra={"event": "otel_shutdown_error"},
            )


def current_traceparent() -> str | None:
    """Return W3C traceparent header for the active span if valid."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    if ctx is None or not ctx.is_valid or not ctx.trace_id or not ctx.span_id:
        return None
    flags = f"{int(ctx.trace_flags):02x}"
    return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-{flags}"
