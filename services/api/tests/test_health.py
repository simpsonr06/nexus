"""Tests for /health, /ready, /api/v1, and /docs endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_health_endpoint_returns_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "nexus-api",
        "version": "0.1.0",
    }


def test_ready_endpoint_returns_ready_when_db_healthy(client: TestClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok"},
    }


def test_ready_endpoint_returns_503_when_db_not_configured() -> None:
    settings = Settings(
        NEXUS_ENV="test",
        DATABASE_URL=None,
        POSTGRES_HOST=None,
        POSTGRES_DB=None,
        POSTGRES_USER=None,
        POSTGRES_PASSWORD=None,
    )
    app = create_app(settings=settings)
    with TestClient(app) as unconfigured_client:
        response = unconfigured_client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "not_configured"},
    }


def test_api_v1_info_and_openapi_docs(client: TestClient) -> None:
    info_resp = client.get("/api/v1")
    assert info_resp.status_code == 200
    assert info_resp.json() == {
        "name": "NEXUS API",
        "version": "0.1.0",
        "environment": "test",
        "docs_url": "/docs",
    }

    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200
    assert "text/html" in docs_resp.headers["content-type"]

