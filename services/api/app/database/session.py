"""Database engine and session lifecycle management."""

from __future__ import annotations

from collections.abc import Generator
import logging
import time
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import DatabaseUnavailableError
from app.core.observability import MetricsRegistry

logger = logging.getLogger(__name__)


def _classify_sql_operation(statement: str) -> str:
    """Classify SQL verb without recording query text or parameters."""
    verb = statement.lstrip().split(None, 1)[0].lower() if statement.strip() else "other"
    if verb in {"select", "insert", "update", "delete"}:
        return verb
    return "other"


class DatabaseManager:
    """Encapsulates SQLAlchemy engine and session factory without global mutable state."""

    def __init__(
        self,
        database_url: str | None,
        echo: bool = False,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self.configured = database_url is not None
        self.engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None
        self._metrics = metrics

        if database_url is not None:
            connect_args: dict[str, Any] = {}
            engine_kwargs: dict[str, Any] = {
                "echo": echo,
                "pool_pre_ping": True,
            }
            if database_url.startswith("sqlite"):
                connect_args["check_same_thread"] = False
            else:
                connect_args["connect_timeout"] = 3
                engine_kwargs.update(
                    {
                        "pool_size": 10,
                        "max_overflow": 20,
                        "pool_timeout": 10.0,
                        "pool_recycle": 1800,
                    }
                )

            self.engine = create_engine(
                database_url,
                connect_args=connect_args,
                **engine_kwargs,
            )
            self._attach_engine_instrumentation(self.engine)
            self._session_factory = sessionmaker(
                bind=self.engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )

    def _attach_engine_instrumentation(self, engine: Engine) -> None:
        """Record query duration, slow queries, and DB errors without logging params."""

        @event.listens_for(engine, "before_cursor_execute")
        def _before_execute(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
            conn.info.setdefault("_nexus_query_start", []).append(time.monotonic())

        @event.listens_for(engine, "after_cursor_execute")
        def _after_execute(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
            starts = conn.info.get("_nexus_query_start")
            if not starts:
                return
            elapsed = max(0.0, time.monotonic() - starts.pop())
            op = _classify_sql_operation(statement)
            if self._metrics is not None:
                self._metrics.record_db_query(op, elapsed, ok=True)
            if elapsed >= 0.25:
                logger.warning(
                    "Slow database query detected (op=%s, duration_ms=%.2f).",
                    op,
                    elapsed * 1000.0,
                    extra={"event": "db_slow_query"},
                )

        @event.listens_for(engine, "handle_error")
        def _on_error(exception_context):  # type: ignore[no-untyped-def]
            stmt = getattr(exception_context, "statement", "") or ""
            op = _classify_sql_operation(stmt)
            if self._metrics is not None:
                self._metrics.record_db_query(op, 0.0, ok=False)
            exc_name = (
                type(exception_context.original_exception).__name__
                if getattr(exception_context, "original_exception", None) is not None
                else "SQLAlchemyError"
            )
            logger.warning(
                "Database query/connection error (op=%s, error=%s).",
                op,
                exc_name,
                extra={"event": "db_query_error"},
            )

    def get_pool_stats(self) -> dict[str, int]:
        """Return safe connection pool utilization metrics."""
        if self.engine is None:
            return {"pool_size": 0, "checked_out": 0, "overflow": 0}
        pool = self.engine.pool
        size = pool.size() if hasattr(pool, "size") else 0
        checked_out = pool.checkedout() if hasattr(pool, "checkedout") else 0
        overflow = pool.overflow() if hasattr(pool, "overflow") else 0
        return {
            "pool_size": max(0, int(size)),
            "checked_out": max(0, int(checked_out)),
            "overflow": max(0, int(overflow)),
        }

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

