"""Clean-DB and idempotent Alembic migration verification for Stage 7.7."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_clean_database_migration_and_idempotency(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db_path = tmp_path / "clean_mig.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    api_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(api_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # 1. Upgrade from completely empty database
    command.upgrade(cfg, "head")
    # 2. Re-running upgrade head must be idempotent
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()

    expected_tables = {
        "alembic_version",
        "projects",
        "deployments",
        "incidents",
        "alert_rules",
        "alert_events",
        "slo_definitions",
        "incident_events",
        "users",
        "refresh_tokens",
        "sli_hourly_buckets",
    }
    assert expected_tables.issubset(tables)

