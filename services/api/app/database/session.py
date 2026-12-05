"""Database engine and session lifecycle management."""

from __future__ import annotations

from collections.abc import Generator
import logging
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import DatabaseUnavailableError

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Encapsulates SQLAlchemy engine and session factory without global mutable state."""

    def __init__(self, database_url: str | None, echo: bool = False) -> None:
        self.configured = database_url is not None
        self.engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None

        if database_url is not None:
            connect_args: dict[str, Any] = {}
            if database_url.startswith("sqlite"):
                connect_args["check_same_thread"] = False

            self.engine = create_engine(
                database_url,
                echo=echo,
                pool_pre_ping=True,
                connect_args=connect_args,
            )
            self._session_factory = sessionmaker(
                bind=self.engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )

    def create_session(self) -> Session:
        """Create a new SQLAlchemy session or raise DatabaseUnavailableError."""
        if self._session_factory is None:
            raise DatabaseUnavailableError("Database is not configured.")
        return self._session_factory()

    def check_health(self) -> str:
        """Execute a lightweight connectivity probe without exposing credentials."""
        if self.engine is None:
            return "not_configured"
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return "ok"
        except SQLAlchemyError:
            logger.warning("Database readiness check failed.")
            return "unavailable"

    def dispose(self) -> None:
        """Dispose the underlying SQLAlchemy engine pool."""
        if self.engine is not None:
            self.engine.dispose()


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session."""
    db_manager: DatabaseManager | None = getattr(request.app.state, "db", None)
    if db_manager is None or not db_manager.configured:
        raise DatabaseUnavailableError("Database is not configured.")

    session = db_manager.create_session()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

