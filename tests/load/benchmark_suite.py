"""Repeatable baseline benchmark and staged load test harness for NEXUS Stage 7.5.

Run against live Docker PostgreSQL, ClickHouse, Prometheus, and OTel Collector:
    services/api/.venv/Scripts/python.exe tests/load/benchmark_suite.py
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import httpx

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.database.models.alerting import AlertRule, SloDefinition  # noqa: E402
from app.database.models.identity import User  # noqa: E402
from app.database.models.incident import Incident  # noqa: E402
from app.database.session import DatabaseManager  # noqa: E402


def _settings() -> Settings:
    return Settings(
        NEXUS_ENV="development",
        POSTGRES_HOST=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        POSTGRES_PORT=int(os.getenv("POSTGRES_PORT", "5432")),
        POSTGRES_DB=os.getenv("POSTGRES_DB", "nexus"),
        POSTGRES_USER=os.getenv("POSTGRES_USER", "nexus"),
        POSTGRES_PASSWORD=os.getenv("POSTGRES_PASSWORD", "change-me-postgres"),
        CLICKHOUSE_HOST=os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        CLICKHOUSE_PORT=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        CLICKHOUSE_DB=os.getenv("CLICKHOUSE_DB", "nexus_telemetry"),
        CLICKHOUSE_USER=os.getenv("CLICKHOUSE_USER", "nexus"),
        CLICKHOUSE_PASSWORD=os.getenv("CLICKHOUSE_PASSWORD", "change-me-clickhouse"),
        PROMETHEUS_URL=os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090"),
        NEXUS_JWT_SECRET="bench-jwt-secret-key-at-least-32-chars-long",
        RATE_LIMIT_ENABLED=False,
        ALERT_EVALUATION_ENABLED=False,
    )


def _ch_exec(settings: Settings, sql: str) -> None:
    headers = {}
    if settings.clickhouse_user:
        headers["X-ClickHouse-User"] = settings.clickhouse_user
    if settings.clickhouse_password is not None:
        headers["X-ClickHouse-Key"] = settings.clickhouse_password
    resp = httpx.post(
        f"http://{settings.clickhouse_host}:{settings.clickhouse_port}",
        params={"database": settings.clickhouse_db},
        content=sql.encode("utf-8"),
        headers=headers,
        timeout=15.0,
    )
    resp.raise_for_status()


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[lo], 3)
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo), 3)


def _summarize(name: str, latencies_ms: list[float], errors: int, total_sec: float) -> dict[str, object]:
    s = sorted(latencies_ms)
    total = len(latencies_ms)
    return {
        "endpoint": name,
        "requests": total,
        "errors": errors,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "rps": round(total / total_sec, 2) if total_sec > 0 else 0.0,
        "p50_ms": _percentile(s, 50),
        "p95_ms": _percentile(s, 95),
        "p99_ms": _percentile(s, 99),
    }


async def _bench_endpoint(
    client: httpx.AsyncClient,
    name: str,
    method: str,
    url: str,
    *,
    n: int = 40,
    headers: dict[str, str] | None = None,
    json_body: dict[str, object] | None = None,
) -> dict[str, object]:
    latencies: list[float] = []
    errors = 0
    t0 = time.perf_counter()
    for _ in range(n):
        s = time.perf_counter()
        try:
            resp = await client.request(method, url, headers=headers, json=json_body)
            if resp.status_code >= 400:
                errors += 1
        except Exception:
            errors += 1
        latencies.append((time.perf_counter() - s) * 1000.0)
    total_sec = time.perf_counter() - t0
    return _summarize(name, latencies, errors, total_sec)


async def _load_stage(
    client: httpx.AsyncClient,
    concurrency: int,
    requests_per_worker: int,
    headers: dict[str, str],
    slo_id: str,
    trace_id: str,
) -> dict[str, object]:
    latencies: list[float] = []
    errors = 0
    lock = asyncio.Lock()

    async def worker(worker_idx: int) -> None:
        nonlocal errors
        urls = [
            "/api/v1/telemetry/overview?window_minutes=60",
            "/api/v1/telemetry/services?window_minutes=60",
            "/api/v1/telemetry/traces?window_minutes=60&limit=20",
            f"/api/v1/telemetry/traces/{trace_id}",
            "/api/v1/telemetry/service-map?window_minutes=60",
            f"/api/v1/slos/{slo_id}/status",
            "/api/v1/platform/health",
        ]
        for i in range(requests_per_worker):
            url = urls[(worker_idx + i) % len(urls)]
            s = time.perf_counter()
            err = 0
            try:
                r = await client.get(url, headers=headers)
                if r.status_code >= 400:
                    err = 1
            except Exception:
                err = 1
            elapsed = (time.perf_counter() - s) * 1000.0
            async with lock:
                latencies.append(elapsed)
                errors += err

    t0 = time.perf_counter()
    await asyncio.gather(*(worker(i) for i in range(concurrency)))
    total_sec = time.perf_counter() - t0
    return {
        "concurrency": concurrency,
        **_summarize(f"mixed_dashboard_c{concurrency}", latencies, errors, total_sec),
    }


async def run_suite() -> dict[str, object]:
    settings = _settings()
    db_mgr = DatabaseManager(settings.resolve_database_url())
    suffix = uuid.uuid4().hex[:8]
    svc_gw = f"bench-gw-{suffix}"
    svc_ord = f"bench-ord-{suffix}"
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")

    # Seed 400 traces (1600 spans) in ClickHouse
    values: list[str] = []
    first_trace_id = ""
    for i in range(1, 401):
        tid = f"{uuid.uuid4().hex}"
        if i == 1:
            first_trace_id = tid
        s_gw = f"{i:016x}"
        s_cli = f"{(i * 10 + 1):016x}"
        s_ord = f"{(i * 10 + 2):016x}"
        s_int = f"{(i * 10 + 3):016x}"
        err = "Error" if i % 20 == 0 else "Unset"
        values.append(
            f"('{now_str}','{tid}','{s_gw}','','GET /checkout','Server','{svc_gw}',{(10 + i % 50) * 1_000_000},'{err}',{{}})"
        )
        values.append(
            f"('{now_str}','{tid}','{s_cli}','{s_gw}','HTTP POST orders','Client','{svc_gw}',5000000,'Unset',{{}})"
        )
        values.append(
            f"('{now_str}','{tid}','{s_ord}','{s_cli}','POST /orders','Server','{svc_ord}',{(5 + i % 30) * 1_000_000},'{err}',{{}})"
        )
        values.append(
            f"('{now_str}','{tid}','{s_int}','{s_ord}','orders.validate','Internal','{svc_ord}',500000,'Unset',{{}})"
        )
    _ch_exec(
        settings,
        "INSERT INTO otel_traces (Timestamp, TraceId, SpanId, ParentSpanId, SpanName, SpanKind, ServiceName, Duration, StatusCode, SpanAttributes) VALUES "
        + ",".join(values),
    )

    sess = db_mgr.create_session()
    email = f"bench-{suffix}@nexus.local"
    password = "BenchPassword123!"
    user = User(
        email=email,
        full_name="Benchmark Admin",
        password_hash=hash_password(password),
        role="admin",
    )
    sess.add(user)
    rule = AlertRule(
        name=f"Bench Rule {suffix}",
        service_name=svc_gw,
        metric_type="error_rate",
        threshold=0.20,
        window_minutes=60,
        severity="sev2",
        enabled=True,
        cooldown_minutes=15,
        min_samples=10,
    )
    slo = SloDefinition(
        name=f"Bench SLO {suffix}",
        service_name=svc_gw,
        sli_type="availability",
        target_percentage=99.0,
        window_days=1,
        min_samples=10,
    )
    inc = Incident(
        title=f"Bench Incident {suffix}",
        service_name=svc_gw,
        severity="sev2",
        status="open",
    )
    sess.add_all([rule, slo, inc])
    sess.commit()
    token = create_access_token(user=user, settings=settings)
    slo_id = str(slo.id)
    inc_id = str(inc.id)
    rule_id = rule.id
    user_id = user.id
    sess.close()

    # Start multi-worker Uvicorn process (2 workers) on 127.0.0.1:8011
    env = os.environ.copy()
    env.update(
        {
            "NEXUS_ENV": "development",
            "POSTGRES_HOST": settings.postgres_host or "127.0.0.1",
            "POSTGRES_PORT": str(settings.postgres_port),
            "POSTGRES_DB": settings.postgres_db or "nexus",
            "POSTGRES_USER": settings.postgres_user or "nexus",
            "POSTGRES_PASSWORD": settings.postgres_password or "change-me-postgres",
            "CLICKHOUSE_HOST": settings.clickhouse_host or "127.0.0.1",
            "CLICKHOUSE_PORT": str(settings.clickhouse_port),
            "CLICKHOUSE_DB": settings.clickhouse_db,
            "CLICKHOUSE_USER": settings.clickhouse_user or "nexus",
            "CLICKHOUSE_PASSWORD": settings.clickhouse_password or "change-me-clickhouse",
            "PROMETHEUS_URL": settings.prometheus_url or "http://127.0.0.1:9090",
            "NEXUS_JWT_SECRET": "bench-jwt-secret-key-at-least-32-chars-long",
            "RATE_LIMIT_ENABLED": "false",
            "ALERT_EVALUATION_ENABLED": "false",
            "OTEL_ENABLED": "false",
            "NEXUS_LOG_LEVEL": "WARNING",
        }
    )
    proc = subprocess.Popen(
        [
            str(API_DIR / ".venv" / "Scripts" / "python.exe"),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8011",
            "--workers",
            "2",
            "--log-level",
            "warning",
        ],
        cwd=str(API_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8011", timeout=15.0) as client:
            for _ in range(40):
                try:
                    r = await client.get("/health")
                    if r.status_code == 200:
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.25)

            auth_headers = {"Authorization": f"Bearer {token}"}
            # Warmup
            await client.get("/api/v1/telemetry/overview", headers=auth_headers)

            # Login + refresh benchmark (10 iterations since scrypt is intentionally CPU-bound)
            login_lat: list[float] = []
            refresh_lat: list[float] = []
            auth_errs = 0
            t_auth = time.perf_counter()
            for _ in range(10):
                s1 = time.perf_counter()
                lr = await client.post(
                    "/api/v1/auth/login", json={"email": email, "password": password}
                )
                login_lat.append((time.perf_counter() - s1) * 1000.0)
                if lr.status_code == 200:
                    rt = lr.json()["refresh_token"]
                    s2 = time.perf_counter()
                    rr = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt})
                    refresh_lat.append((time.perf_counter() - s2) * 1000.0)
                    if rr.status_code != 200:
                        auth_errs += 1
                else:
                    auth_errs += 1
            auth_total_sec = time.perf_counter() - t_auth

            baselines = [
                await _bench_endpoint(client, "GET /health", "GET", "/health", n=60),
                await _bench_endpoint(client, "GET /ready", "GET", "/ready", n=60),
                _summarize("POST /api/v1/auth/login", login_lat, auth_errs, auth_total_sec / 2),
                _summarize("POST /api/v1/auth/refresh", refresh_lat, auth_errs, auth_total_sec / 2),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/telemetry/overview",
                    "GET",
                    "/api/v1/telemetry/overview?window_minutes=60",
                    n=40,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/telemetry/services",
                    "GET",
                    "/api/v1/telemetry/services?window_minutes=60",
                    n=40,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/telemetry/traces",
                    "GET",
                    "/api/v1/telemetry/traces?window_minutes=60&limit=20",
                    n=40,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/telemetry/traces/{id}",
                    "GET",
                    f"/api/v1/telemetry/traces/{first_trace_id}",
                    n=40,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/telemetry/service-map",
                    "GET",
                    "/api/v1/telemetry/service-map?window_minutes=60",
                    n=40,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "POST /api/v1/alerts/evaluate",
                    "POST",
                    "/api/v1/alerts/evaluate",
                    n=20,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/incidents/{id}/investigation",
                    "GET",
                    f"/api/v1/incidents/{inc_id}/investigation",
                    n=30,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/slos/{id}/status",
                    "GET",
                    f"/api/v1/slos/{slo_id}/status",
                    n=30,
                    headers=auth_headers,
                ),
                await _bench_endpoint(
                    client,
                    "GET /api/v1/platform/health",
                    "GET",
                    "/api/v1/platform/health",
                    n=30,
                    headers=auth_headers,
                ),
            ]

            load_stages = [
                await _load_stage(client, 5, 10, auth_headers, slo_id, first_trace_id),
                await _load_stage(client, 15, 10, auth_headers, slo_id, first_trace_id),
                await _load_stage(client, 30, 10, auth_headers, slo_id, first_trace_id),
            ]

            health_snap = (
                await client.get("/api/v1/platform/health", headers=auth_headers)
            ).json()

        return {
            "baselines": baselines,
            "load_stages": load_stages,
            "platform_health_snapshot": health_snap,
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            _ch_exec(
                settings,
                f"ALTER TABLE otel_traces DELETE WHERE ServiceName IN ('{svc_gw}', '{svc_ord}') SETTINGS mutations_sync = 1",
            )
        except Exception:
            pass
        cleanup = db_mgr.create_session()
        try:
            for obj in [
                cleanup.get(Incident, inc_id),
                cleanup.get(AlertRule, rule_id),
                cleanup.get(SloDefinition, slo_id),
                cleanup.get(User, user_id),
            ]:
                if obj is not None:
                    cleanup.delete(obj)
            cleanup.commit()
        finally:
            cleanup.close()
        db_mgr.dispose()


if __name__ == "__main__":
    result = asyncio.run(run_suite())
    print(json.dumps(result, indent=2))

