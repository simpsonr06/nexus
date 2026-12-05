"""Clients for querying ClickHouse trace storage and Prometheus metrics."""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Any

from fastapi import Request
import httpx

from app.core.config import Settings
from app.core.exceptions import TelemetryStorageUnavailableError
from app.core.observability import MetricsRegistry

logger = logging.getLogger(__name__)

_TRACE_ID_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_RETRYABLE_STATUS_CODES = frozenset({502, 503, 504})

# Service-level request denominator: count incoming entry spans (Server/Consumer)
# or true root Internal/Unspecified spans, while excluding child Internal/Client/Producer
# spans and malformed records with missing identifiers or implausible (>=24h) durations.
_ENTRY_SPAN_PREDICATE = """
    ServiceName != ''
    AND SpanId != ''
    AND TraceId != ''
    AND Duration < 86400000000000
    AND (
        SpanKind IN ('Server', 'SPAN_KIND_SERVER', 'Consumer', 'SPAN_KIND_CONSUMER')
        OR (
            SpanKind IN ('Internal', 'Unspecified', 'SPAN_KIND_INTERNAL', 'SPAN_KIND_UNSPECIFIED', '')
            AND ParentSpanId = ''
        )
    )
"""

_ERROR_PREDICATE = """
    (
        StatusCode IN ('STATUS_CODE_ERROR', 'Error')
        OR toInt64OrZero(SpanAttributes['http.status_code']) >= 500
        OR toInt64OrZero(SpanAttributes['http.response.status_code']) >= 500
    )
"""


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    max_retries: int = 2,
    base_backoff: float = 0.1,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an idempotent HTTP request with bounded retry on transient failures."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = client.request(method, url, **kwargs)
            if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < max_retries:
                delay = base_backoff * (2**attempt) + random.uniform(0.0, 0.05)
                time.sleep(delay)
                continue
            return resp
        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.RemoteProtocolError,
        ) as exc:
            last_exc = exc
            if attempt < max_retries:
                delay = base_backoff * (2**attempt) + random.uniform(0.0, 0.05)
                time.sleep(delay)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def classify_telemetry_source(service_name: str) -> str:
    """Classify telemetry source strictly from observed service identity."""
    if service_name == "nexus-demo-store":
        return "sample_app"
    if service_name in {"nexus-api", "otelcol-contrib"}:
        return "nexus_platform"
    return "external_service"


class ClickHouseTelemetryClient:
    """Parameterized HTTP client for ClickHouse otel_traces queries."""

    def __init__(
        self,
        host: str | None,
        port: int = 8123,
        database: str = "nexus_telemetry",
        user: str | None = None,
        password: str | None = None,
        timeout: float = 5.0,
        max_retries: int = 2,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.configured = bool(host)
        self.base_url = f"http://{host}:{port}" if host else None
        self.database = database
        self.user = user
        self.password = password
        self.timeout = timeout
        self.max_retries = max_retries
        self._metrics = metrics
        self._client: httpx.Client | None = (
            httpx.Client(
                timeout=httpx.Timeout(connect=2.0, read=timeout, write=5.0, pool=2.0),
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10,
                    keepalive_expiry=30.0,
                ),
            )
            if self.configured
            else None
        )

    def close(self) -> None:
        """Close the underlying pooled HTTP client."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def _auth_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.user:
            headers["X-ClickHouse-User"] = self.user
        if self.password is not None:
            headers["X-ClickHouse-Key"] = self.password
        return headers

    def check_health(self) -> str:
        """Probe ClickHouse /ping without exposing credentials."""
        if not self.configured or not self.base_url or self._client is None:
            return "not_configured"
        try:
            resp = self._client.get(f"{self.base_url}/ping", timeout=2.0)
            return "ok" if resp.status_code == 200 else "unavailable"
        except httpx.HTTPError:
            logger.warning("ClickHouse health check failed.")
            return "unavailable"

    def _query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Execute a parameterized ClickHouse SELECT query returning JSON rows."""
        if not self.configured or not self.base_url or self._client is None:
            raise TelemetryStorageUnavailableError("ClickHouse telemetry storage is not configured.")

        query_params: dict[str, Any] = {
            "database": self.database,
            "default_format": "JSON",
        }
        if params:
            for key, value in params.items():
                query_params[f"param_{key}"] = str(value)

        started = time.monotonic()
        try:
            resp = _request_with_retry(
                self._client,
                "POST",
                self.base_url,
                max_retries=self.max_retries,
                params=query_params,
                content=sql.encode("utf-8"),
                headers=self._auth_headers(),
            )
        except httpx.TimeoutException as exc:
            if self._metrics is not None:
                self._metrics.record_clickhouse_query("query", time.monotonic() - started, "timeout")
            logger.warning(
                "ClickHouse request timed out: %s",
                type(exc).__name__,
                extra={"event": "clickhouse_timeout"},
            )
            raise TelemetryStorageUnavailableError("ClickHouse telemetry storage timed out.") from exc
        except httpx.HTTPError as exc:
            if self._metrics is not None:
                self._metrics.record_clickhouse_query(
                    "query", time.monotonic() - started, "unavailable"
                )
            logger.warning(
                "ClickHouse request failed: %s",
                type(exc).__name__,
                extra={"event": "clickhouse_unavailable"},
            )
            raise TelemetryStorageUnavailableError("ClickHouse telemetry storage is unreachable.") from exc

        elapsed = time.monotonic() - started
        if resp.status_code != 200:
            body = resp.text
            if "UNKNOWN_TABLE" in body or "doesn't exist" in body:
                if self._metrics is not None:
                    self._metrics.record_clickhouse_query("query", elapsed, "ok")
                return []
            if self._metrics is not None:
                self._metrics.record_clickhouse_query("query", elapsed, "error")
            logger.warning(
                "ClickHouse query returned status %s",
                resp.status_code,
                extra={"event": "clickhouse_query_error"},
            )
            raise TelemetryStorageUnavailableError("ClickHouse telemetry query failed.")

        try:
            payload = resp.json()
        except ValueError as exc:
            if self._metrics is not None:
                self._metrics.record_clickhouse_query("query", elapsed, "error")
            logger.warning("ClickHouse returned malformed JSON.", extra={"event": "clickhouse_malformed_json"})
            raise TelemetryStorageUnavailableError("ClickHouse returned malformed telemetry response.") from exc
        if self._metrics is not None:
            self._metrics.record_clickhouse_query("query", elapsed, "ok")
        return list(payload.get("data", []))

    def get_overview(self, window_minutes: int) -> dict[str, Any]:
        """Return aggregated trace and span counts for the requested time window."""
        sql = """
            SELECT
                uniqExact(TraceId) AS total_traces,
                count() AS total_spans,
                countIf(StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS error_spans,
                uniqExact(ServiceName) AS services_count,
                round(ifNull(avg(Duration) / 1000000.0, 0), 3) AS avg_duration_ms
            FROM otel_traces
            WHERE Timestamp >= now() - INTERVAL {window_minutes:UInt32} MINUTE
        """
        rows = self._query(sql, {"window_minutes": window_minutes})
        if not rows:
            return {
                "window_minutes": window_minutes,
                "total_traces": 0,
                "total_spans": 0,
                "error_spans": 0,
                "services_count": 0,
                "avg_duration_ms": 0.0,
            }
        row = rows[0]
        return {
            "window_minutes": window_minutes,
            "total_traces": int(row.get("total_traces", 0)),
            "total_spans": int(row.get("total_spans", 0)),
            "error_spans": int(row.get("error_spans", 0)),
            "services_count": int(row.get("services_count", 0)),
            "avg_duration_ms": float(row.get("avg_duration_ms", 0.0)),
        }

    def list_services(self, window_minutes: int, limit: int) -> list[dict[str, Any]]:
        """List observed services with span/trace/error counts."""
        sql = """
            SELECT
                ServiceName AS service_name,
                uniqExact(TraceId) AS trace_count,
                count() AS span_count,
                countIf(StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS error_count,
                round(ifNull(avg(Duration) / 1000000.0, 0), 3) AS avg_duration_ms
            FROM otel_traces
            WHERE Timestamp >= now() - INTERVAL {window_minutes:UInt32} MINUTE
            GROUP BY ServiceName
            ORDER BY span_count DESC
            LIMIT {limit:UInt32}
        """
        rows = self._query(sql, {"window_minutes": window_minutes, "limit": limit})
        return [
            {
                "service_name": row["service_name"],
                "telemetry_source": classify_telemetry_source(str(row["service_name"])),
                "trace_count": int(row["trace_count"]),
                "span_count": int(row["span_count"]),
                "error_count": int(row["error_count"]),
                "avg_duration_ms": float(row["avg_duration_ms"]),
            }
            for row in rows
        ]

    def list_traces(
        self,
        window_minutes: int,
        limit: int,
        offset: int,
        service_name: str | None = None,
        status_code: str | None = None,
    ) -> list[dict[str, Any]]:
        """List recent traces with bounded pagination and optional filters."""
        filters = ["Timestamp >= now() - INTERVAL {window_minutes:UInt32} MINUTE"]
        params: dict[str, Any] = {
            "window_minutes": window_minutes,
            "limit": limit,
            "offset": offset,
        }
        if service_name:
            filters.append("ServiceName = {service_name:String}")
            params["service_name"] = service_name

        having_clause = ""
        if status_code == "ERROR":
            having_clause = "HAVING error_count > 0"
        elif status_code == "OK":
            having_clause = "HAVING error_count = 0"

        where_sql = " AND ".join(filters)
        sql = f"""
            SELECT
                TraceId AS trace_id,
                any(ServiceName) AS service_name,
                argMin(SpanName, Timestamp) AS root_span_name,
                min(Timestamp) AS start_time,
                round(max(Duration) / 1000000.0, 3) AS duration_ms,
                count() AS span_count,
                countIf(StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS error_count
            FROM otel_traces
            WHERE {where_sql}
            GROUP BY TraceId
            {having_clause}
            ORDER BY start_time DESC
            LIMIT {{limit:UInt32}} OFFSET {{offset:UInt32}}
        """
        rows = self._query(sql, params)
        return [
            {
                "trace_id": row["trace_id"],
                "service_name": row["service_name"],
                "telemetry_source": classify_telemetry_source(str(row["service_name"])),
                "root_span_name": row["root_span_name"],
                "start_time": row["start_time"],
                "duration_ms": float(row["duration_ms"]),
                "span_count": int(row["span_count"]),
                "error_count": int(row["error_count"]),
                "status": "ERROR" if int(row["error_count"]) > 0 else "OK",
            }
            for row in rows
        ]

    def get_trace(self, trace_id: str) -> dict[str, Any] | None:
        """Fetch all spans for a specific 32-hex trace ID."""
        if not _TRACE_ID_RE.match(trace_id):
            return None

        sql = """
            SELECT
                TraceId AS trace_id,
                SpanId AS span_id,
                ParentSpanId AS parent_span_id,
                ServiceName AS service_name,
                SpanName AS span_name,
                SpanKind AS span_kind,
                Timestamp AS start_time,
                round(Duration / 1000000.0, 3) AS duration_ms,
                StatusCode AS status_code,
                StatusMessage AS status_message,
                SpanAttributes AS span_attributes,
                ResourceAttributes AS resource_attributes
            FROM otel_traces
            WHERE TraceId = {trace_id:String}
            ORDER BY Timestamp ASC
            LIMIT 500
        """
        rows = self._query(sql, {"trace_id": trace_id})
        if not rows:
            return None

        services = sorted({str(r["service_name"]) for r in rows})
        spans = [
            {
                "trace_id": row["trace_id"],
                "span_id": row["span_id"],
                "parent_span_id": row["parent_span_id"],
                "service_name": row["service_name"],
                "span_name": row["span_name"],
                "span_kind": row["span_kind"],
                "start_time": row["start_time"],
                "duration_ms": float(row["duration_ms"]),
                "status_code": row["status_code"],
                "status_message": row["status_message"],
                "span_attributes": dict(row.get("span_attributes") or {}),
                "resource_attributes": dict(row.get("resource_attributes") or {}),
            }
            for row in rows
        ]
        return {
            "trace_id": trace_id,
            "span_count": len(spans),
            "services": services,
            "spans": spans,
        }

    def get_service_map(self, window_minutes: int) -> dict[str, Any]:
        """Derive service nodes and directed parent-child edges from otel_traces."""
        node_sql = """
            SELECT
                ServiceName AS service_name,
                count() AS span_count,
                countIf(StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS error_count,
                round(ifNull(avg(Duration) / 1000000.0, 0), 3) AS avg_duration_ms,
                max(Timestamp) AS last_seen
            FROM otel_traces
            WHERE Timestamp >= now() - INTERVAL {window_minutes:UInt32} MINUTE
            GROUP BY ServiceName
            ORDER BY span_count DESC
            LIMIT 50
        """
        node_rows = self._query(node_sql, {"window_minutes": window_minutes})

        edge_sql = """
            SELECT
                p.ServiceName AS source,
                c.ServiceName AS target,
                count() AS call_count,
                countIf(c.StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS error_count,
                round(ifNull(avg(c.Duration) / 1000000.0, 0), 3) AS avg_duration_ms,
                max(c.Timestamp) AS last_seen
            FROM otel_traces AS c
            INNER JOIN otel_traces AS p
                ON c.TraceId = p.TraceId AND c.ParentSpanId = p.SpanId
            WHERE c.Timestamp >= now() - INTERVAL {window_minutes:UInt32} MINUTE
              AND c.ParentSpanId != ''
              AND c.ServiceName != p.ServiceName
            GROUP BY source, target
            ORDER BY call_count DESC
            LIMIT 100
        """
        edge_rows = self._query(edge_sql, {"window_minutes": window_minutes})
        edges = []
        for row in edge_rows:
            calls = int(row["call_count"])
            errs = int(row["error_count"])
            edges.append(
                {
                    "source": row["source"],
                    "target": row["target"],
                    "call_count": calls,
                    "error_count": errs,
                    "error_ratio": round(errs / calls, 4) if calls > 0 else 0.0,
                    "avg_duration_ms": float(row["avg_duration_ms"]),
                    "last_seen": row.get("last_seen"),
                }
            )
        return {
            "window_minutes": window_minutes,
            "nodes": [
                {
                    "service_name": n["service_name"],
                    "telemetry_source": classify_telemetry_source(str(n["service_name"])),
                    "span_count": int(n["span_count"]),
                    "error_count": int(n["error_count"]),
                    "avg_duration_ms": float(n["avg_duration_ms"]),
                    "last_seen": n.get("last_seen"),
                }
                for n in node_rows
            ],
            "edges": edges,
        }

    def get_deployment_window(
        self,
        service_name: str,
        deployed_at_iso: str,
        window_minutes: int,
    ) -> dict[str, Any]:
        """Compare telemetry counts before and after a deployment timestamp."""
        sql = """
            SELECT
                countIf(Timestamp >= parseDateTime64BestEffort({deployed_at:String}) - INTERVAL {window_minutes:UInt32} MINUTE AND Timestamp < parseDateTime64BestEffort({deployed_at:String})) AS before_spans,
                countIf(Timestamp >= parseDateTime64BestEffort({deployed_at:String}) - INTERVAL {window_minutes:UInt32} MINUTE AND Timestamp < parseDateTime64BestEffort({deployed_at:String}) AND StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS before_errors,
                round(ifNull(avgIf(Duration, Timestamp >= parseDateTime64BestEffort({deployed_at:String}) - INTERVAL {window_minutes:UInt32} MINUTE AND Timestamp < parseDateTime64BestEffort({deployed_at:String})) / 1000000.0, 0), 3) AS before_avg_ms,
                countIf(Timestamp >= parseDateTime64BestEffort({deployed_at:String}) AND Timestamp <= parseDateTime64BestEffort({deployed_at:String}) + INTERVAL {window_minutes:UInt32} MINUTE) AS after_spans,
                countIf(Timestamp >= parseDateTime64BestEffort({deployed_at:String}) AND Timestamp <= parseDateTime64BestEffort({deployed_at:String}) + INTERVAL {window_minutes:UInt32} MINUTE AND StatusCode IN ('STATUS_CODE_ERROR', 'Error')) AS after_errors,
                round(ifNull(avgIf(Duration, Timestamp >= parseDateTime64BestEffort({deployed_at:String}) AND Timestamp <= parseDateTime64BestEffort({deployed_at:String}) + INTERVAL {window_minutes:UInt32} MINUTE) / 1000000.0, 0), 3) AS after_avg_ms
            FROM otel_traces
            WHERE ServiceName = {service_name:String}
              AND Timestamp >= parseDateTime64BestEffort({deployed_at:String}) - INTERVAL {window_minutes:UInt32} MINUTE
              AND Timestamp <= parseDateTime64BestEffort({deployed_at:String}) + INTERVAL {window_minutes:UInt32} MINUTE
        """
        rows = self._query(
            sql,
            {
                "service_name": service_name,
                "deployed_at": deployed_at_iso,
                "window_minutes": window_minutes,
            },
        )
        row = rows[0] if rows else {}
        return {
            "before": {
                "span_count": int(row.get("before_spans") or 0),
                "error_count": int(row.get("before_errors") or 0),
                "avg_duration_ms": float(row.get("before_avg_ms") or 0.0),
            },
            "after": {
                "span_count": int(row.get("after_spans") or 0),
                "error_count": int(row.get("after_errors") or 0),
                "avg_duration_ms": float(row.get("after_avg_ms") or 0.0),
            },
        }

    def get_service_sli_metrics(
        self,
        service_name: str,
        window_minutes: int,
        latency_threshold_ms: float | None = None,
    ) -> dict[str, Any]:
        """Compute service-level request SLI metrics over valid entry spans."""
        threshold = latency_threshold_ms if latency_threshold_ms is not None else 0.0
        sql = f"""
            SELECT
                count() AS total_requests,
                countIf({_ERROR_PREDICATE}) AS error_requests,
                round(ifNull(avg(Duration) / 1000000.0, 0), 3) AS avg_latency_ms,
                round(ifNull(quantileExact(0.50)(Duration) / 1000000.0, 0), 3) AS p50_latency_ms,
                round(ifNull(quantileExact(0.95)(Duration) / 1000000.0, 0), 3) AS p95_latency_ms,
                round(ifNull(quantileExact(0.99)(Duration) / 1000000.0, 0), 3) AS p99_latency_ms,
                countIf((Duration / 1000000.0) <= {{latency_threshold_ms:Float64}}) AS latency_compliant_requests
            FROM otel_traces
            WHERE ServiceName = {{service_name:String}}
              AND Timestamp >= now() - INTERVAL {{window_minutes:UInt32}} MINUTE
              AND {_ENTRY_SPAN_PREDICATE}
        """
        rows = self._query(
            sql,
            {
                "service_name": service_name,
                "window_minutes": window_minutes,
                "latency_threshold_ms": threshold,
            },
        )
        row = rows[0] if rows else {}
        total = int(row.get("total_requests") or 0)
        errors = int(row.get("error_requests") or 0)
        compliant = int(row.get("latency_compliant_requests") or 0)

        sample_rows: list[dict[str, Any]] = []
        if errors > 0:
            sample_sql = f"""
                SELECT DISTINCT TraceId AS trace_id
                FROM otel_traces
                WHERE ServiceName = {{service_name:String}}
                  AND Timestamp >= now() - INTERVAL {{window_minutes:UInt32}} MINUTE
                  AND {_ENTRY_SPAN_PREDICATE}
                  AND {_ERROR_PREDICATE}
                ORDER BY Timestamp DESC
                LIMIT 10
            """
            sample_rows = self._query(
                sample_sql,
                {"service_name": service_name, "window_minutes": window_minutes},
            )
        return {
            "total_requests": total,
            "error_requests": errors,
            "total_spans": total,
            "error_spans": errors,
            "error_rate": round(errors / total, 6) if total > 0 else 0.0,
            "avg_latency_ms": float(row.get("avg_latency_ms") or 0.0),
            "p50_latency_ms": float(row.get("p50_latency_ms") or 0.0),
            "p95_latency_ms": float(row.get("p95_latency_ms") or 0.0),
            "p99_latency_ms": float(row.get("p99_latency_ms") or 0.0),
            "latency_compliant_requests": compliant,
            "latency_compliant_spans": compliant,
            "sample_error_trace_ids": [str(r["trace_id"]) for r in sample_rows],
        }

    def get_hourly_sli_buckets(self, lookback_hours: int = 72) -> list[dict[str, Any]]:
        """Aggregate valid entry spans into deterministic UTC hourly SLI + histogram buckets."""
        sql = f"""
            SELECT
                ServiceName AS service_name,
                formatDateTime(toStartOfHour(Timestamp), '%Y-%m-%dT%H:00:00Z') AS bucket_start,
                count() AS total_requests,
                countIf({_ERROR_PREDICATE}) AS error_requests,
                round(ifNull(sum(Duration) / 1000000.0, 0), 6) AS latency_sum_ms,
                count() AS latency_count,
                countIf((Duration / 1000000.0) <= 5.0) AS le_5,
                countIf((Duration / 1000000.0) > 5.0 AND (Duration / 1000000.0) <= 10.0) AS le_10,
                countIf((Duration / 1000000.0) > 10.0 AND (Duration / 1000000.0) <= 25.0) AS le_25,
                countIf((Duration / 1000000.0) > 25.0 AND (Duration / 1000000.0) <= 50.0) AS le_50,
                countIf((Duration / 1000000.0) > 50.0 AND (Duration / 1000000.0) <= 100.0) AS le_100,
                countIf((Duration / 1000000.0) > 100.0 AND (Duration / 1000000.0) <= 250.0) AS le_250,
                countIf((Duration / 1000000.0) > 250.0 AND (Duration / 1000000.0) <= 500.0) AS le_500,
                countIf((Duration / 1000000.0) > 500.0 AND (Duration / 1000000.0) <= 1000.0) AS le_1000,
                countIf((Duration / 1000000.0) > 1000.0 AND (Duration / 1000000.0) <= 2500.0) AS le_2500,
                countIf((Duration / 1000000.0) > 2500.0 AND (Duration / 1000000.0) <= 5000.0) AS le_5000,
                countIf((Duration / 1000000.0) > 5000.0 AND (Duration / 1000000.0) <= 10000.0) AS le_10000,
                countIf((Duration / 1000000.0) > 10000.0) AS gt_10000
            FROM otel_traces
            WHERE Timestamp >= toStartOfHour(now() - INTERVAL {{lookback_hours:UInt32}} HOUR)
              AND {_ENTRY_SPAN_PREDICATE}
            GROUP BY service_name, bucket_start
            ORDER BY bucket_start ASC, service_name ASC
        """
        rows = self._query(sql, {"lookback_hours": lookback_hours})
        buckets: list[dict[str, Any]] = []
        for row in rows:
            buckets.append(
                {
                    "service_name": str(row["service_name"]),
                    "bucket_start": str(row["bucket_start"]),
                    "total_requests": int(row.get("total_requests") or 0),
                    "error_requests": int(row.get("error_requests") or 0),
                    "latency_sum_ms": float(row.get("latency_sum_ms") or 0.0),
                    "latency_count": int(row.get("latency_count") or 0),
                    "latency_histogram": {
                        "le_5": int(row.get("le_5") or 0),
                        "le_10": int(row.get("le_10") or 0),
                        "le_25": int(row.get("le_25") or 0),
                        "le_50": int(row.get("le_50") or 0),
                        "le_100": int(row.get("le_100") or 0),
                        "le_250": int(row.get("le_250") or 0),
                        "le_500": int(row.get("le_500") or 0),
                        "le_1000": int(row.get("le_1000") or 0),
                        "le_2500": int(row.get("le_2500") or 0),
                        "le_5000": int(row.get("le_5000") or 0),
                        "le_10000": int(row.get("le_10000") or 0),
                        "gt_10000": int(row.get("gt_10000") or 0),
                    },
                }
            )
        return buckets

    def get_incident_evidence(
        self,
        service_name: str,
        anchor_time_iso: str,
        window_minutes: int = 30,
    ) -> dict[str, Any]:
        """Retrieve real failing spans and impacted services around an incident timestamp."""
        failing_sql = """
            SELECT
                TraceId AS trace_id,
                SpanId AS span_id,
                ServiceName AS service_name,
                SpanName AS span_name,
                Timestamp AS start_time,
                round(Duration / 1000000.0, 3) AS duration_ms,
                StatusMessage AS status_message
            FROM otel_traces
            WHERE Timestamp >= parseDateTime64BestEffort({anchor_time:String}) - INTERVAL {window_minutes:UInt32} MINUTE
              AND Timestamp <= parseDateTime64BestEffort({anchor_time:String}) + INTERVAL {window_minutes:UInt32} MINUTE
              AND StatusCode IN ('STATUS_CODE_ERROR', 'Error')
              AND TraceId IN (
                  SELECT DISTINCT TraceId
                  FROM otel_traces
                  WHERE ServiceName = {service_name:String}
                    AND Timestamp >= parseDateTime64BestEffort({anchor_time:String}) - INTERVAL {window_minutes:UInt32} MINUTE
                    AND Timestamp <= parseDateTime64BestEffort({anchor_time:String}) + INTERVAL {window_minutes:UInt32} MINUTE
              )
            ORDER BY Timestamp DESC
            LIMIT 15
        """
        failing_rows = self._query(
            failing_sql,
            {
                "service_name": service_name,
                "anchor_time": anchor_time_iso,
                "window_minutes": window_minutes,
            },
        )

        slow_sql = """
            SELECT
                TraceId AS trace_id,
                SpanId AS span_id,
                ServiceName AS service_name,
                SpanName AS span_name,
                Timestamp AS start_time,
                round(Duration / 1000000.0, 3) AS duration_ms,
                StatusMessage AS status_message
            FROM otel_traces
            WHERE ServiceName = {service_name:String}
              AND Timestamp >= parseDateTime64BestEffort({anchor_time:String}) - INTERVAL {window_minutes:UInt32} MINUTE
              AND Timestamp <= parseDateTime64BestEffort({anchor_time:String}) + INTERVAL {window_minutes:UInt32} MINUTE
            ORDER BY Duration DESC
            LIMIT 10
        """
        slow_rows = self._query(
            slow_sql,
            {
                "service_name": service_name,
                "anchor_time": anchor_time_iso,
                "window_minutes": window_minutes,
            },
        )

        impacted_services = sorted({str(r["service_name"]) for r in failing_rows})
        return {
            "failing_spans": [
                {
                    "trace_id": str(r["trace_id"]),
                    "span_id": str(r["span_id"]),
                    "service_name": str(r["service_name"]),
                    "span_name": str(r["span_name"]),
                    "start_time": str(r["start_time"]),
                    "duration_ms": float(r["duration_ms"]),
                    "status_message": str(r.get("status_message") or ""),
                }
                for r in failing_rows
            ],
            "slowest_spans": [
                {
                    "trace_id": str(r["trace_id"]),
                    "span_id": str(r["span_id"]),
                    "service_name": str(r["service_name"]),
                    "span_name": str(r["span_name"]),
                    "start_time": str(r["start_time"]),
                    "duration_ms": float(r["duration_ms"]),
                    "status_message": str(r.get("status_message") or ""),
                }
                for r in slow_rows
            ],
            "impacted_services": impacted_services,
        }


class PrometheusClient:
    """Pooled HTTP client for Prometheus instant queries and target health."""

    def __init__(
        self,
        base_url: str | None,
        timeout: float = 5.0,
        max_retries: int = 2,
    ) -> None:
        self.configured = bool(base_url)
        self.base_url = base_url.rstrip("/") if base_url else None
        self.timeout = timeout
        self.max_retries = max_retries
        self._client: httpx.Client | None = (
            httpx.Client(
                timeout=httpx.Timeout(connect=2.0, read=timeout, write=5.0, pool=2.0),
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10,
                    keepalive_expiry=30.0,
                ),
            )
            if self.configured
            else None
        )

    def close(self) -> None:
        """Close the underlying pooled HTTP client."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def check_health(self) -> str:
        """Probe Prometheus /-/healthy."""
        if not self.configured or not self.base_url or self._client is None:
            return "not_configured"
        try:
            resp = self._client.get(f"{self.base_url}/-/healthy", timeout=2.0)
            return "ok" if resp.status_code == 200 else "unavailable"
        except httpx.HTTPError:
            logger.warning("Prometheus health check failed.")
            return "unavailable"

    def _instant_query(self, promql: str) -> list[dict[str, Any]]:
        if not self.configured or not self.base_url or self._client is None:
            raise TelemetryStorageUnavailableError("Prometheus is not configured.")
        try:
            resp = _request_with_retry(
                self._client,
                "GET",
                f"{self.base_url}/api/v1/query",
                max_retries=self.max_retries,
                params={"query": promql},
            )
            resp.raise_for_status()
            payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Prometheus query failed: %s", type(exc).__name__)
            raise TelemetryStorageUnavailableError("Prometheus is unreachable.") from exc

        return list(payload.get("data", {}).get("result", []))

    def get_pipeline_metrics(self, window_minutes: int = 60) -> dict[str, Any]:
        """Return real collector pipeline and application metrics from Prometheus."""
        if not self.configured or not self.base_url or self._client is None:
            raise TelemetryStorageUnavailableError("Prometheus is not configured.")

        try:
            targets_resp = _request_with_retry(
                self._client,
                "GET",
                f"{self.base_url}/api/v1/targets",
                max_retries=self.max_retries,
            )
            targets_resp.raise_for_status()
            active_targets = targets_resp.json().get("data", {}).get("activeTargets", [])
        except (httpx.HTTPError, ValueError) as exc:
            raise TelemetryStorageUnavailableError("Prometheus is unreachable.") from exc

        targets_total = len(active_targets)
        targets_up = sum(1 for t in active_targets if t.get("health") == "up")

        collector_queries = [
            ("otelcol_receiver_accepted_spans", "otelcol_receiver_accepted_spans"),
            ("otelcol_exporter_sent_spans", "otelcol_exporter_sent_spans"),
            ("otelcol_exporter_send_failed_spans", "otelcol_exporter_send_failed_spans"),
            ("otelcol_exporter_queue_size", "otelcol_exporter_queue_size"),
        ]
        app_queries = [
            (
                "nexus_demo_http_requests_total",
                f"last_over_time(nexus_demo_http_requests_total[{window_minutes}m])",
            ),
            (
                "nexus_demo_http_request_duration_ms_milliseconds_count",
                f"last_over_time(nexus_demo_http_request_duration_ms_milliseconds_count[{window_minutes}m])",
            ),
        ]

        collector_metrics = self._collect_samples(collector_queries)
        application_metrics = self._collect_samples(app_queries)

        return {
            "prometheus_url": self.base_url,
            "targets_up": targets_up,
            "targets_total": targets_total,
            "collector_metrics": collector_metrics,
            "application_metrics": application_metrics,
        }

    def _collect_samples(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        samples: list[dict[str, Any]] = []
        for metric_name, promql in queries:
            for item in self._instant_query(promql):
                metric_labels = dict(item.get("metric", {}))
                name = metric_labels.pop("__name__", metric_name)
                raw_val = item.get("value", [0, "0"])[1]
                samples.append(
                    {
                        "metric_name": name,
                        "labels": metric_labels,
                        "value": float(raw_val),
                    }
                )
        return samples


    def get_collector_health_and_pipeline(
        self, collector_health_url: str | None = None
    ) -> dict[str, Any]:
        """Probe OTel Collector health endpoint and read real pipeline counters from Prometheus."""
        collector_status = "unknown"
        if collector_health_url and self._client is not None:
            try:
                resp = self._client.get(collector_health_url.rstrip("/"), timeout=2.0)
                collector_status = "healthy" if resp.status_code == 200 else "unavailable"
            except httpx.HTTPError:
                collector_status = "unavailable"
        elif collector_health_url:
            try:
                resp = httpx.get(collector_health_url.rstrip("/"), timeout=2.0)
                collector_status = "healthy" if resp.status_code == 200 else "unavailable"
            except httpx.HTTPError:
                collector_status = "unavailable"

        accepted_spans: float | None = None
        exported_spans: float | None = None
        failed_exports: float | None = None
        dropped_spans: float | None = None
        queue_size: float | None = None
        queue_capacity: float | None = None

        if self.configured and self.base_url and self._client is not None:
            promql = (
                '{__name__=~"otelcol_receiver_accepted_spans|otelcol_exporter_sent_spans|'
                'otelcol_exporter_send_failed_spans|otelcol_receiver_refused_spans|'
                'otelcol_exporter_queue_size|otelcol_exporter_queue_capacity"}'
            )
            totals: dict[str, float] = {}
            try:
                rows = self._instant_query(promql)
                for item in rows:
                    mname = str(item.get("metric", {}).get("__name__", ""))
                    val = float(item.get("value", [0, "0"])[1])
                    totals[mname] = totals.get(mname, 0.0) + val
                accepted_spans = totals.get("otelcol_receiver_accepted_spans")
                exported_spans = totals.get("otelcol_exporter_sent_spans")
                failed_exports = totals.get("otelcol_exporter_send_failed_spans")
                dropped_spans = totals.get("otelcol_receiver_refused_spans")
                queue_size = totals.get("otelcol_exporter_queue_size")
                queue_capacity = totals.get("otelcol_exporter_queue_capacity")
            except TelemetryStorageUnavailableError:
                pass

        ingestion_status = "unknown"
        if collector_status == "unavailable":
            ingestion_status = "unavailable"
        elif collector_status == "healthy":
            if (failed_exports or 0.0) > 0.0 or (dropped_spans or 0.0) > 0.0:
                ingestion_status = "degraded"
            elif queue_capacity and queue_size is not None and queue_size >= 0.8 * queue_capacity:
                ingestion_status = "degraded"
            else:
                ingestion_status = "healthy"

        return {
            "collector_status": collector_status,
            "ingestion_status": ingestion_status,
            "accepted_spans": accepted_spans,
            "exported_spans": exported_spans,
            "failed_exports": failed_exports,
            "dropped_spans": dropped_spans,
            "queue_size": queue_size,
            "queue_capacity": queue_capacity,
        }


class TelemetryManager:
    """Encapsulates ClickHouse and Prometheus clients on app.state."""

    def __init__(
        self,
        settings: Settings,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.clickhouse = ClickHouseTelemetryClient(
            host=settings.clickhouse_host,
            port=settings.clickhouse_port,
            database=settings.clickhouse_db,
            user=settings.clickhouse_user,
            password=settings.clickhouse_password,
            metrics=metrics,
        )
        self.prometheus = PrometheusClient(base_url=settings.prometheus_url)

    def close(self) -> None:
        """Close underlying ClickHouse and Prometheus HTTP connection pools."""
        self.clickhouse.close()
        self.prometheus.close()


def get_telemetry_manager(request: Request) -> TelemetryManager:
    """FastAPI dependency returning the configured TelemetryManager."""
    manager: TelemetryManager | None = getattr(request.app.state, "telemetry", None)
    if manager is None:
        raise TelemetryStorageUnavailableError("Telemetry manager is not initialized.")
    return manager

