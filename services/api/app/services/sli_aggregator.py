"""Historical SLI hourly rollup aggregation and mergeable latency histogram utilities."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.exceptions import TelemetryStorageUnavailableError
from app.database.models.alerting import SliHourlyBucket
from app.services.telemetry_client import ClickHouseTelemetryClient

logger = logging.getLogger(__name__)

# Fixed-edge latency histogram buckets in milliseconds: (key, lower_bound_ms, upper_bound_ms)
HISTOGRAM_BUCKETS: tuple[tuple[str, float, float | None], ...] = (
    ("le_5", 0.0, 5.0),
    ("le_10", 5.0, 10.0),
    ("le_25", 10.0, 25.0),
    ("le_50", 25.0, 50.0),
    ("le_100", 50.0, 100.0),
    ("le_250", 100.0, 250.0),
    ("le_500", 250.0, 500.0),
    ("le_1000", 500.0, 1000.0),
    ("le_2500", 1000.0, 2500.0),
    ("le_5000", 2500.0, 5000.0),
    ("le_10000", 5000.0, 10000.0),
    ("gt_10000", 10000.0, None),
)
HISTOGRAM_KEYS: tuple[str, ...] = tuple(b[0] for b in HISTOGRAM_BUCKETS)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_utc_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def empty_histogram() -> dict[str, int]:
    """Return a zero-initialized latency histogram."""
    return {key: 0 for key in HISTOGRAM_KEYS}


def merge_histograms(histograms: list[dict[str, int]]) -> dict[str, int]:
    """Associatively merge multiple fixed-edge latency histograms."""
    merged = empty_histogram()
    for hist in histograms:
        if not hist:
            continue
        for key in HISTOGRAM_KEYS:
            merged[key] += max(0, int(hist.get(key, 0) or 0))
    return merged


def estimate_percentile_from_histogram(histogram: dict[str, int], quantile: float) -> float:
    """Estimate a latency percentile (0..1) via linear interpolation on a merged histogram."""
    total = sum(max(0, int(histogram.get(k, 0) or 0)) for k in HISTOGRAM_KEYS)
    if total <= 0:
        return 0.0

    target_rank = max(0.0, min(1.0, quantile)) * total
    cumulative = 0
    for key, lower, upper in HISTOGRAM_BUCKETS:
        count = max(0, int(histogram.get(key, 0) or 0))
        if count == 0:
            continue
        if cumulative + count >= target_rank:
            if upper is None:
                return lower
            fraction = (target_rank - cumulative) / count
            return round(lower + fraction * (upper - lower), 3)
        cumulative += count
    return 10000.0


def estimate_latency_compliant_from_histogram(
    histogram: dict[str, int], threshold_ms: float
) -> int:
    """Estimate count of requests <= threshold_ms from a merged histogram."""
    if threshold_ms <= 0:
        return 0
    compliant = 0.0
    for key, lower, upper in HISTOGRAM_BUCKETS:
        count = max(0, int(histogram.get(key, 0) or 0))
        if count == 0:
            continue
        if upper is not None and threshold_ms >= upper:
            compliant += count
        elif threshold_ms <= lower:
            break
        elif upper is not None:
            fraction = (threshold_ms - lower) / (upper - lower)
            compliant += count * fraction
            break
    return int(round(compliant))


def aggregate_hourly_sli_buckets(
    db: Session,
    ch_client: ClickHouseTelemetryClient,
    lookback_hours: int = 72,
) -> dict[str, Any]:
    """Idempotently aggregate ClickHouse entry spans into PostgreSQL hourly SLI buckets."""
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": "nexus:sli_hourly_rollup"},
        )

    raw_buckets = ch_client.get_hourly_sli_buckets(lookback_hours=lookback_hours)
    now = _utc_now()
    upserted = 0

    for item in raw_buckets:
        bucket_dt = _parse_utc_iso(str(item["bucket_start"]))
        service_name = str(item["service_name"])
        total_requests = int(item["total_requests"])
        error_requests = int(item["error_requests"])
        latency_sum_ms = float(item["latency_sum_ms"])
        latency_count = int(item["latency_count"])
        histogram = dict(item["latency_histogram"])

        if dialect == "postgresql":
            stmt = pg_insert(SliHourlyBucket).values(
                service_name=service_name,
                bucket_start=bucket_dt,
                total_requests=total_requests,
                error_requests=error_requests,
                latency_sum_ms=latency_sum_ms,
                latency_count=latency_count,
                latency_histogram=histogram,
                aggregated_at=now,
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_sli_hourly_bucket_service_start",
                set_={
                    "total_requests": total_requests,
                    "error_requests": error_requests,
                    "latency_sum_ms": latency_sum_ms,
                    "latency_count": latency_count,
                    "latency_histogram": histogram,
                    "aggregated_at": now,
                },
            )
            db.execute(stmt)
        else:
            existing = db.scalar(
                select(SliHourlyBucket).where(
                    SliHourlyBucket.service_name == service_name,
                    SliHourlyBucket.bucket_start == bucket_dt,
                )
            )
            if existing is None:
                db.add(
                    SliHourlyBucket(
                        service_name=service_name,
                        bucket_start=bucket_dt,
                        total_requests=total_requests,
                        error_requests=error_requests,
                        latency_sum_ms=latency_sum_ms,
                        latency_count=latency_count,
                        latency_histogram=histogram,
                        aggregated_at=now,
                    )
                )
            else:
                existing.total_requests = total_requests
                existing.error_requests = error_requests
                existing.latency_sum_ms = latency_sum_ms
                existing.latency_count = latency_count
                existing.latency_histogram = histogram
                existing.aggregated_at = now
        upserted += 1

    db.commit()
    return {"buckets_upserted": upserted, "lookback_hours": lookback_hours}


def query_slo_window_metrics(
    db: Session | None,
    ch_client: ClickHouseTelemetryClient,
    service_name: str,
    window_days: int,
    latency_threshold_ms: float | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Query SLO metrics across raw ClickHouse (<=3d) and durable hourly rollups (>3d)."""
    current = now or _utc_now()
    if window_days <= 3 or db is None:
        raw = ch_client.get_service_sli_metrics(
            service_name=service_name,
            window_minutes=window_days * 1440,
            latency_threshold_ms=latency_threshold_ms,
        )
        return {
            **raw,
            "data_source": "raw_clickhouse",
            "historical_buckets_used": 0,
        }

    # Partition cleanly at an hour boundary <=72h ago so raw and rollup never overlap
    raw_cutoff = (current - timedelta(hours=72)).replace(minute=0, second=0, microsecond=0)
    window_start = current - timedelta(days=window_days)
    raw_minutes = max(1, int((current - raw_cutoff).total_seconds() // 60))

    raw: dict[str, Any] | None = None
    try:
        raw = ch_client.get_service_sli_metrics(
            service_name=service_name,
            window_minutes=raw_minutes,
            latency_threshold_ms=latency_threshold_ms,
        )
    except TelemetryStorageUnavailableError:
        raw = None

    hist_rows = list(
        db.scalars(
            select(SliHourlyBucket)
            .where(
                SliHourlyBucket.service_name == service_name,
                SliHourlyBucket.bucket_start >= window_start,
                SliHourlyBucket.bucket_start < raw_cutoff,
            )
            .order_by(SliHourlyBucket.bucket_start.asc())
        ).all()
    )

    if raw is None and not hist_rows:
        raise TelemetryStorageUnavailableError("ClickHouse telemetry storage is unreachable.")

    hist_total = sum(b.total_requests for b in hist_rows)
    hist_errors = sum(b.error_requests for b in hist_rows)
    hist_lat_sum = sum(b.latency_sum_ms for b in hist_rows)
    hist_lat_count = sum(b.latency_count for b in hist_rows)
    merged_hist = merge_histograms([b.latency_histogram for b in hist_rows])
    hist_compliant = (
        estimate_latency_compliant_from_histogram(merged_hist, latency_threshold_ms)
        if latency_threshold_ms is not None
        else hist_total
    )

    raw_total = int(raw.get("total_requests", raw.get("total_spans", 0))) if raw else 0
    raw_errors = int(raw.get("error_requests", raw.get("error_spans", 0))) if raw else 0
    raw_compliant = (
        int(raw.get("latency_compliant_requests", raw.get("latency_compliant_spans", 0)))
        if raw
        else 0
    )

    total_requests = hist_total + raw_total
    error_requests = hist_errors + raw_errors
    compliant_requests = hist_compliant + raw_compliant

    if hist_rows and raw is not None and raw_total > 0:
        data_source = "hybrid"
    elif hist_rows and raw_total == 0:
        data_source = "historical_rollup"
    else:
        data_source = "raw_clickhouse"

    raw_lat_sum = (float(raw.get("avg_latency_ms", 0.0)) * raw_total) if raw else 0.0
    combined_lat_count = hist_lat_count + raw_total
    avg_latency_ms = (
        round((hist_lat_sum + raw_lat_sum) / combined_lat_count, 3)
        if combined_lat_count > 0
        else 0.0
    )

    return {
        "total_requests": total_requests,
        "error_requests": error_requests,
        "total_spans": total_requests,
        "error_spans": error_requests,
        "error_rate": round(error_requests / total_requests, 6) if total_requests > 0 else 0.0,
        "avg_latency_ms": avg_latency_ms,
        "p50_latency_ms": (
            float(raw.get("p50_latency_ms", 0.0))
            if data_source == "raw_clickhouse" and raw is not None
            else estimate_percentile_from_histogram(merged_hist, 0.50)
        ),
        "p95_latency_ms": (
            float(raw.get("p95_latency_ms", 0.0))
            if data_source == "raw_clickhouse" and raw is not None
            else estimate_percentile_from_histogram(merged_hist, 0.95)
        ),
        "p99_latency_ms": (
            float(raw.get("p99_latency_ms", 0.0))
            if data_source == "raw_clickhouse" and raw is not None
            else estimate_percentile_from_histogram(merged_hist, 0.99)
        ),
        "latency_compliant_requests": compliant_requests,
        "latency_compliant_spans": compliant_requests,
        "sample_error_trace_ids": list(raw.get("sample_error_trace_ids") or []) if raw else [],
        "data_source": data_source,
        "historical_buckets_used": len(hist_rows),
    }

