"""Bounded-cardinality Prometheus metrics registry and background task health tracker."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any

_LATENCY_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
)

_ALLOWED_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"})
_ALLOWED_DB_OPS = frozenset({"select", "insert", "update", "delete", "other"})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "")


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    joined = ",".join(f'{k}="{_escape_label(v)}"' for k, v in labels)
    return f"{{{joined}}}"


class MetricsRegistry:
    """Thread-safe, bounded-cardinality Prometheus metrics store with optional multi-worker aggregation."""

    def __init__(self, metrics_dir: str | Path | None = None, worker_id: str | None = None) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._hist_counts: dict[tuple[str, tuple[tuple[str, str], ...]], list[int]] = {}
        self._hist_sums: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._hist_totals: dict[tuple[str, tuple[tuple[str, str], ...]], int] = {}
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._metrics_dir = Path(metrics_dir) if metrics_dir else None
        self._worker_id = worker_id or str(os.getpid())
        if self._metrics_dir is not None:
            self._metrics_dir.mkdir(parents=True, exist_ok=True)
            self._flush_shard_locked()

    def _encode_key(self, key: tuple[str, tuple[tuple[str, str], ...]]) -> str:
        return json.dumps([key[0], [list(pair) for pair in key[1]]], separators=(",", ":"))

    def _decode_key(self, raw: str) -> tuple[str, tuple[tuple[str, str], ...]]:
        name, pairs = json.loads(raw)
        return (str(name), tuple((str(k), str(v)) for k, v in pairs))

    def _flush_shard_locked(self) -> None:
        """Write this worker's current counters/histograms/gauges atomically to its shard file."""
        if self._metrics_dir is None:
            return
        payload = {
            "pid": os.getpid(),
            "updated_at": time.time(),
            "counters": {self._encode_key(k): v for k, v in self._counters.items()},
            "gauges": {self._encode_key(k): v for k, v in self._gauges.items()},
            "hist_counts": {self._encode_key(k): v for k, v in self._hist_counts.items()},
            "hist_sums": {self._encode_key(k): v for k, v in self._hist_sums.items()},
            "hist_totals": {self._encode_key(k): v for k, v in self._hist_totals.items()},
        }
        target = self._metrics_dir / f"worker_{self._worker_id}.json"
        tmp = self._metrics_dir / f".worker_{self._worker_id}.{threading.get_ident()}.tmp"
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, target)

    def _load_aggregated_state(
        self,
    ) -> tuple[
        dict[tuple[str, tuple[tuple[str, str], ...]], float],
        dict[tuple[str, tuple[tuple[str, str], ...]], float],
        dict[tuple[str, tuple[tuple[str, str], ...]], list[int]],
        dict[tuple[str, tuple[tuple[str, str], ...]], float],
        dict[tuple[str, tuple[tuple[str, str], ...]], int],
    ]:
        with self._lock:
            if self._metrics_dir is None:
                return (
                    dict(self._counters),
                    dict(self._gauges),
                    {k: list(v) for k, v in self._hist_counts.items()},
                    dict(self._hist_sums),
                    dict(self._hist_totals),
                )
            self._flush_shard_locked()

        counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        hist_counts: dict[tuple[str, tuple[tuple[str, str], ...]], list[int]] = {}
        hist_sums: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        hist_totals: dict[tuple[str, tuple[tuple[str, str], ...]], int] = {}

        for shard_path in sorted(self._metrics_dir.glob("worker_*.json")):
            try:
                data = json.loads(shard_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for raw_k, val in data.get("counters", {}).items():
                k = self._decode_key(raw_k)
                counters[k] = counters.get(k, 0.0) + float(val)
            for raw_k, val in data.get("gauges", {}).items():
                k = self._decode_key(raw_k)
                gauges[k] = max(gauges.get(k, float(val)), float(val))
            for raw_k, buckets in data.get("hist_counts", {}).items():
                k = self._decode_key(raw_k)
                if k not in hist_counts:
                    hist_counts[k] = [0] * len(_LATENCY_BUCKETS)
                for idx, count in enumerate(buckets[: len(_LATENCY_BUCKETS)]):
                    hist_counts[k][idx] += int(count)
            for raw_k, val in data.get("hist_sums", {}).items():
                k = self._decode_key(raw_k)
                hist_sums[k] = hist_sums.get(k, 0.0) + float(val)
            for raw_k, val in data.get("hist_totals", {}).items():
                k = self._decode_key(raw_k)
                hist_totals[k] = hist_totals.get(k, 0) + int(val)

        return counters, gauges, hist_counts, hist_sums, hist_totals

    def inc_counter(
        self,
        name: str,
        labels: dict[str, str] | None = None,
        amount: float = 1.0,
    ) -> None:
        key_labels = tuple(sorted((labels or {}).items()))
        with self._lock:
            key = (name, key_labels)
            self._counters[key] = self._counters.get(key, 0.0) + amount
            self._flush_shard_locked()

    def set_gauge(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
    ) -> None:
        key_labels = tuple(sorted((labels or {}).items()))
        with self._lock:
            self._gauges[(name, key_labels)] = float(value)
            self._flush_shard_locked()

    def observe_histogram(
        self,
        name: str,
        value_seconds: float,
        labels: dict[str, str] | None = None,
    ) -> None:
        key_labels = tuple(sorted((labels or {}).items()))
        val = max(0.0, float(value_seconds))
        with self._lock:
            key = (name, key_labels)
            if key not in self._hist_counts:
                self._hist_counts[key] = [0] * len(_LATENCY_BUCKETS)
                self._hist_sums[key] = 0.0
                self._hist_totals[key] = 0
            buckets = self._hist_counts[key]
            for idx, bound in enumerate(_LATENCY_BUCKETS):
                if val <= bound:
                    buckets[idx] += 1
            self._hist_sums[key] += val
            self._hist_totals[key] += 1
            self._flush_shard_locked()

    def record_http_request(
        self,
        method: str,
        route: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        safe_method = method.upper() if method.upper() in _ALLOWED_HTTP_METHODS else "OTHER"
        status_class = f"{status_code // 100}xx" if 100 <= status_code < 600 else "unknown"
        self.inc_counter(
            "nexus_http_requests_total",
            {"method": safe_method, "route": route, "status_class": status_class},
        )
        if status_code >= 500:
            self.inc_counter(
                "nexus_http_errors_total",
                {"method": safe_method, "route": route, "status_class": status_class},
            )
        self.observe_histogram(
            "nexus_http_request_duration_seconds",
            duration_seconds,
            {"method": safe_method, "route": route},
        )

    def record_db_query(self, operation: str, duration_seconds: float, ok: bool) -> None:
        op = operation if operation in _ALLOWED_DB_OPS else "other"
        outcome = "ok" if ok else "error"
        self.inc_counter("nexus_db_queries_total", {"operation": op, "outcome": outcome})
        self.observe_histogram("nexus_db_query_duration_seconds", duration_seconds, {"operation": op})
        if duration_seconds >= 0.25:
            self.inc_counter("nexus_db_slow_queries_total", {"operation": op})

    def record_clickhouse_query(
        self, operation: str, duration_seconds: float, outcome: str
    ) -> None:
        safe_op = operation if operation in {"query", "health"} else "query"
        safe_outcome = (
            outcome if outcome in {"ok", "error", "timeout", "unavailable"} else "error"
        )
        self.inc_counter(
            "nexus_clickhouse_queries_total",
            {"operation": safe_op, "outcome": safe_outcome},
        )
        self.observe_histogram(
            "nexus_clickhouse_query_duration_seconds",
            duration_seconds,
            {"operation": safe_op},
        )

    def snapshot_api_metrics(self) -> dict[str, Any]:
        """Return bounded aggregate HTTP metrics for the internal platform health view."""
        counters, _, _, hist_sums, hist_totals = self._load_aggregated_state()
        total = sum(
            v for (name, _), v in counters.items() if name == "nexus_http_requests_total"
        )
        errors = sum(
            v for (name, _), v in counters.items() if name == "nexus_http_errors_total"
        )
        dur_sum = sum(
            v
            for (name, _), v in hist_sums.items()
            if name == "nexus_http_request_duration_seconds"
        )
        dur_cnt = sum(
            v
            for (name, _), v in hist_totals.items()
            if name == "nexus_http_request_duration_seconds"
        )
        total_int = int(total)
        err_int = int(errors)
        return {
            "total_requests": total_int,
            "error_requests": err_int,
            "error_rate": round(err_int / total_int, 4) if total_int > 0 else 0.0,
            "avg_latency_ms": round((dur_sum / dur_cnt) * 1000.0, 3) if dur_cnt > 0 else 0.0,
        }

    def render_prometheus(self, extra_gauges: dict[str, float] | None = None) -> str:
        """Serialize all registered metrics in Prometheus text exposition format."""
        lines: list[str] = []
        counters, gauges, hist_counts, hist_sums, hist_totals = self._load_aggregated_state()

        if extra_gauges:
            for name, value in extra_gauges.items():
                gauges[(name, ())] = float(value)

        seen_headers: set[str] = set()
        for (name, labels), value in sorted(counters.items()):
            if name not in seen_headers:
                lines.append(f"# TYPE {name} counter")
                seen_headers.add(name)
            lines.append(f"{name}{_format_labels(labels)} {value}")

        for (name, labels), value in sorted(gauges.items()):
            if name not in seen_headers:
                lines.append(f"# TYPE {name} gauge")
                seen_headers.add(name)
            lines.append(f"{name}{_format_labels(labels)} {value}")

        for (name, labels), buckets in sorted(hist_counts.items()):
            if name not in seen_headers:
                lines.append(f"# TYPE {name} histogram")
                seen_headers.add(name)
            for idx, bound in enumerate(_LATENCY_BUCKETS):
                b_labels = tuple(sorted((*labels, ("le", str(bound)))))
                lines.append(f"{name}_bucket{_format_labels(b_labels)} {buckets[idx]}")
            inf_labels = tuple(sorted((*labels, ("le", "+Inf"))))
            lines.append(f"{name}_bucket{_format_labels(inf_labels)} {hist_totals[(name, labels)]}")
            lines.append(f"{name}_sum{_format_labels(labels)} {hist_sums[(name, labels)]:.6f}")
            lines.append(f"{name}_count{_format_labels(labels)} {hist_totals[(name, labels)]}")

        return "\n".join(lines) + ("\n" if lines else "")


class BackgroundTaskTracker:
    """Tracks lifecycle state, failures, duration, and lag for background tasks."""

    def __init__(self, task_names: tuple[str, ...] = ("alert_evaluator", "sli_aggregator")) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, Any]] = {
            name: {
                "name": name,
                "state": "stopped",
                "last_started_at": None,
                "last_success_at": None,
                "last_failure_at": None,
                "last_error_type": None,
                "consecutive_failures": 0,
                "last_duration_ms": None,
                "lag_seconds": None,
            }
            for name in task_names
        }

    def mark_running(self, name: str) -> None:
        with self._lock:
            entry = self._tasks.setdefault(name, {"name": name, "consecutive_failures": 0})
            if entry.get("consecutive_failures", 0) == 0:
                entry["state"] = "running"
            entry["last_started_at"] = _utc_now()

    def mark_stopped(self, name: str) -> None:
        with self._lock:
            if name in self._tasks:
                self._tasks[name]["state"] = "stopped"

    def record_success(
        self,
        name: str,
        duration_seconds: float,
        lag_seconds: float = 0.0,
    ) -> None:
        with self._lock:
            entry = self._tasks.setdefault(name, {"name": name})
            entry["state"] = "running"
            entry["last_success_at"] = _utc_now()
            entry["consecutive_failures"] = 0
            entry["last_error_type"] = None
            entry["last_duration_ms"] = round(duration_seconds * 1000.0, 3)
            entry["lag_seconds"] = round(max(0.0, lag_seconds), 3)

    def record_failure(
        self,
        name: str,
        duration_seconds: float,
        error_type: str,
    ) -> None:
        with self._lock:
            entry = self._tasks.setdefault(name, {"name": name, "consecutive_failures": 0})
            entry["state"] = "degraded"
            entry["last_failure_at"] = _utc_now()
            entry["last_error_type"] = error_type
            entry["consecutive_failures"] = int(entry.get("consecutive_failures", 0)) + 1
            entry["last_duration_ms"] = round(duration_seconds * 1000.0, 3)
            last_ok: datetime | None = entry.get("last_success_at")
            if last_ok is not None:
                entry["lag_seconds"] = round(
                    max(0.0, (_utc_now() - last_ok).total_seconds()), 3
                )

    def get_all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            now = _utc_now()
            result: dict[str, dict[str, Any]] = {}
            for name, entry in self._tasks.items():
                copy = dict(entry)
                last_ok: datetime | None = copy.get("last_success_at")
                if last_ok is not None and copy.get("state") in {"running", "degraded"}:
                    copy["lag_seconds"] = round(max(0.0, (now - last_ok).total_seconds()), 3)
                result[name] = copy
            return result


def monotonic_now() -> float:
    return time.monotonic()

