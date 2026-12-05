"""Tests for database session management and Alembic migrations."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect

from app.core.exceptions import DatabaseUnavailableError
from app.database.models.project import Project
from app.database.session import DatabaseManager


def test_database_manager_session_and_health(migrated_sqlite_url: str) -> None:
    manager = DatabaseManager(migrated_sqlite_url)
    try:
        assert manager.configured is True
        assert manager.check_health() == "ok"

        session = manager.create_session()
        try:
            project = Project(name="session-test-svc", environment="test")
            session.add(project)
            session.commit()
            assert session.get(Project, project.id) is not None
        finally:
            session.close()
    finally:
        manager.dispose()


def test_unconfigured_database_manager_raises_on_session() -> None:
    manager = DatabaseManager(None)
    assert manager.configured is False
    assert manager.check_health() == "not_configured"
    with pytest.raises(DatabaseUnavailableError):
        manager.create_session()


def test_alembic_upgrade_and_downgrade(sqlite_db_url: str) -> None:
    api_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", sqlite_db_url)

    command.upgrade(alembic_cfg, "head")
    manager = DatabaseManager(sqlite_db_url)
    try:
        assert manager.engine is not None
        assert "projects" in inspect(manager.engine).get_table_names()
    finally:
        manager.dispose()

    command.downgrade(alembic_cfg, "base")
    manager_after = DatabaseManager(sqlite_db_url)
    try:
        assert manager_after.engine is not None
        assert "projects" not in inspect(manager_after.engine).get_table_names()
    finally:
        manager_after.dispose()

