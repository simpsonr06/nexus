"""Live integration test verifying NEXUS self-telemetry in ClickHouse, Prometheus, and Collector.

Run with:
    NEXUS_RUN_E2E=1 services/api/.venv/Scripts/python.exe -m pytest tests/e2e/test_self_observability_live.py -v -s
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time
import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
API_DIR = ROOT_DIR / "services" / "api"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.database.models.identity import User  # noqa: E402
from app.main import create_app  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_RUN_E2E") != "1",
    reason="Set NEXUS_RUN_E2E=1 to run live self-observability integration tests.",
)


def _ch_exec(settings: Settings, sql: str) -> list[dict[str, object]]:
    headers = {}
    if settings.clickhouse_user:
        headers["X-ClickHouse-User"] = settings.clickhouse_user
    if settings.clickhouse_password is not None:
        headers["X-ClickHouse-Key"] = settings.clickhouse_password
    resp = httpx.post(
        f"http://{settings.clickhouse_host}:{settings.clickhouse_port}",
        params={"database": settings.clickhouse_db, "default_format": "JSON"},
        content=sql.encode("utf-8"),
        headers=headers,
        timeout=10.0,
    )
    resp.raise_for_status()
    if resp.text.strip():
        return list(resp.json().get("data", []))
    return []


def test_live_nexus_self_telemetry_reaches_clickhouse_and_platform_health() -> None:
    svc_name = f"nexus-api-self-{uuid.uuid4().hex[:8]}"
    settings = Settings(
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
        NEXUS_JWT_SECRET="live-test-jwt-secret-key-at-least-32-chars",
        ALERT_EVALUATION_ENABLED=False,
        RATE_LIMIT_ENABLED=False,
        OTEL_ENABLED=True,
        OTEL_SERVICE_NAME=svc_name,
        OTEL_EXPORTER_OTLP_ENDPOINT="http://127.0.0.1:4318",
        OTEL_COLLECTOR_HEALTH_URL="http://127.0.0.1:13133",
    )

    app = create_app(settings)
    user_id: uuid.UUID | None = None
    try:
        with TestClient(app) as client:
            sess = app.state.db.create_session()
            user = User(
                email=f"selfobs-{uuid.uuid4().hex[:6]}@nexus.local",
                full_name="SelfObs Admin",
                password_hash=hash_password("AdminPass123!"),
                role="admin",
            )
            sess.add(user)
            sess.commit()
            user_id = user.id
            token = create_access_token(user=user, settings=settings)
            sess.close()

            # Hit /api/v1/platform/health with admin token (generates OTel span + checks real deps)
            r_health = client.get(
                "/api/v1/platform/health",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert r_health.status_code == 200
            data = r_health.json()
            assert data["postgres"]["status"] == "healthy"
            assert data["clickhouse_status"] == "healthy"
            assert data["prometheus_status"] == "healthy"
            assert data["otel_collector_status"] == "healthy"
            assert data["otel_enabled"] is True

            # Verify /metrics endpoint returns real Prometheus exposition
            r_metrics = client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
            assert r_metrics.status_code == 200
            assert "nexus_http_requests_total" in r_metrics.text

            # Force flush OTel spans to Collector -> ClickHouse
            if app.state.otel_provider is not None:
                app.state.otel_provider.force_flush()

        # Poll ClickHouse for up to 10s for the batch processor (2s) to flush our span
        found = 0
        for _ in range(10):
            rows = _ch_exec(
                settings,
                f"SELECT count() AS cnt FROM otel_traces WHERE ServiceName = '{svc_name}'",
            )
            found = int(rows[0]["cnt"]) if rows else 0
            if found > 0:
                break
            time.sleep(1.0)
        assert found > 0, f"Expected NEXUS self-telemetry spans for {svc_name} in ClickHouse"
    finally:
        if user_id is not None:
            cleanup_sess = app.state.db.create_session() if hasattr(app.state, "db") else None
            if cleanup_sess is not None:
                try:
                    u = cleanup_sess.get(User, user_id)
                    if u is not None:
                        cleanup_sess.delete(u)
                        cleanup_sess.commit()
                finally:
                    cleanup_sess.close()
        try:
            _ch_exec(
                settings,
                f"ALTER TABLE otel_traces DELETE WHERE ServiceName = '{svc_name}' SETTINGS mutations_sync = 1",
            )
        except Exception:
            pass
