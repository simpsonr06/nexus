"""Pytest fixtures for isolated NEXUS API tests (SQLite)."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.main import create_app

TEST_JWT_SECRET = "test-only-jwt-signing-secret-at-least-32-bytes-long"


@pytest.fixture()
def sqlite_db_url(tmp_path: Path) -> str:
    """Return an isolated file-backed SQLite URL inside pytest's tmp_path."""
    db_file = tmp_path / "test_nexus.db"
    return f"sqlite:///{db_file.as_posix()}"


@pytest.fixture()
def migrated_sqlite_url(sqlite_db_url: str) -> str:
    """Apply Alembic migrations to a fresh isolated SQLite database."""
    api_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", sqlite_db_url)
    command.upgrade(alembic_cfg, "head")
    return sqlite_db_url


@pytest.fixture()
def anon_client(migrated_sqlite_url: str) -> Generator[TestClient, None, None]:
    """Provide an unauthenticated TestClient backed by an isolated migrated SQLite database."""
    settings = Settings(
        NEXUS_ENV="test",
        NEXUS_LOG_LEVEL="WARNING",
        DATABASE_URL=migrated_sqlite_url,
        NEXUS_JWT_SECRET=TEST_JWT_SECRET,
        RATE_LIMIT_ENABLED=False,
    )
    app = create_app(settings=settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def client(anon_client: TestClient) -> TestClient:
    """Provide an authenticated admin TestClient for functional API tests."""
    reg = anon_client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@nexus.local",
            "full_name": "NEXUS Admin",
            "password": "AdminPassword123!",
        },
    )
    assert reg.status_code == 201
    login = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@nexus.local", "password": "AdminPassword123!"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    anon_client.headers.update({"Authorization": f"Bearer {token}"})
    return anon_client
