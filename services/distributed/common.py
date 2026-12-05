"""Shared OpenTelemetry, W3C Trace Context propagation, and correlation helpers."""

from __future__ import annotations

import os
from typing import Any
import uuid

from fastapi import Request
import httpx
from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode


def init_service_tracer(service_name: str) -> TracerProvider:
    """Initialize a service-scoped TracerProvider exporting via OTLP HTTP."""
    endpoint = os.getenv(
        "OTEL_EXPORTER_OTLP_HTTP_ENDPOINT", "http://127.0.0.1:4318"
    ).rstrip("/")
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.version": "0.1.0",
            "deployment.environment.name": os.getenv("NEXUS_ENV", "development"),
        }
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"),
            schedule_delay_millis=500,
        )
    )
    trace.set_tracer_provider(provider)
    return provider


def extract_correlation_id(request: Request) -> str:
    """Return incoming X-Correlation-ID or generate a new UUID."""
    return request.headers.get("x-correlation-id") or str(uuid.uuid4())


def fault_injection_enabled() -> bool:
    """Fault injection is disabled by default and restricted to local dev."""
    return os.getenv("NEXUS_ENABLE_FAULT_INJECTION", "false").lower() == "true"


async def traced_post(
    client: httpx.AsyncClient,
    tracer: trace.Tracer,
    target_service: str,
    url: str,
    json_body: dict[str, Any],
    correlation_id: str,
    extra_headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> httpx.Response:
    """Execute an HTTP POST with a CLIENT span and W3C Trace Context injection."""
    headers: dict[str, str] = {"X-Correlation-ID": correlation_id}
    if extra_headers:
        headers.update(extra_headers)

    with tracer.start_as_current_span(
        f"HTTP POST {target_service}",
        kind=SpanKind.CLIENT,
    ) as span:
        span.set_attribute("peer.service", target_service)
        span.set_attribute("http.request.method", "POST")
        span.set_attribute("url.full", url)
        span.set_attribute("nexus.correlation_id", correlation_id)
        propagate.inject(headers)
        try:
            resp = await client.post(url, json=json_body, headers=headers, timeout=timeout)
            span.set_attribute("http.response.status_code", resp.status_code)
            if resp.status_code >= 500:
                span.set_status(Status(StatusCode.ERROR, f"Downstream HTTP {resp.status_code}"))
            return resp
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise

