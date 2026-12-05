"""Structured JSON logging with trace context, correlation IDs, and secret redaction."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any

from opentelemetry import trace

correlation_id_ctx: ContextVar[str | None] = ContextVar("nexus_correlation_id", default=None)

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"((?:password|passwd|secret|token|api_key|apikey|access_token|refresh_token)"
            r"\s*[=:]\s*)([^\s,;\"']+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (re.compile(r"(://[^:\s/]+:)([^@\s/]+)(@)"), r"\1[REDACTED]\3"),
)


def redact_sensitive(text: str) -> str:
    """Scrub credentials, bearer tokens, and URL passwords from log strings."""
    result = text
    for pattern, replacement in _REDACT_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class StructuredJsonFormatter(logging.Formatter):
    """Single-line JSON formatter with OTel trace/span IDs and correlation ID."""

    def __init__(self, service_name: str = "nexus-api", environment: str = "development") -> None:
        super().__init__()
        self.service_name = service_name
        self.environment = environment

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        span = trace.get_current_span()
        ctx = span.get_span_context() if span is not None else None
        trace_id = (
            f"{ctx.trace_id:032x}" if ctx is not None and ctx.is_valid and ctx.trace_id else None
        )
        span_id = (
            f"{ctx.span_id:016x}" if ctx is not None and ctx.is_valid and ctx.span_id else None
        )

        payload: dict[str, Any] = {
            "timestamp": ts,
            "severity": record.levelname,
            "service_name": self.service_name,
            "environment": self.environment,
            "logger": record.name,
            "event": getattr(record, "event", None) or "log",
            "message": redact_sensitive(record.getMessage()),
            "trace_id": trace_id,
            "span_id": span_id,
            "correlation_id": correlation_id_ctx.get(),
        }

        if record.exc_info and record.exc_info[0] is not None:
            exc_type = record.exc_info[0].__name__
            exc_msg = redact_sensitive(str(record.exc_info[1] or ""))
            payload["exception"] = {"type": exc_type, "message": exc_msg}

        return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


def configure_logging(
    level: str = "INFO",
    service_name: str = "nexus-api",
    environment: str = "development",
) -> None:
    """Configure root logger with structured JSON output."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter(service_name=service_name, environment=environment))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(numeric_level)
