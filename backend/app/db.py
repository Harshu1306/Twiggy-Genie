import os
from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import get_settings, normalize_database_url


def is_serverless_or_pooled_postgres(url: str) -> bool:
    """Return True when SQLAlchemy should use NullPool (Vercel/Lambda or Neon PgBouncer pooler)."""
    if url.startswith("sqlite"):
        return False
    settings = get_settings()
    if settings.db_use_null_pool is not None:
        return settings.db_use_null_pool
    return bool(
        os.environ.get("VERCEL") == "1"
        or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
        or "-pooler." in url.lower()
    )


def build_engine(database_url: str | None = None) -> Engine:
    url = normalize_database_url(database_url or get_settings().database_url)
    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {"pool_pre_ping": True}

    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    elif is_serverless_or_pooled_postgres(url):
        # Avoid double-pooling on top of Neon's PgBouncer pooler in serverless runtimes.
        engine_kwargs["poolclass"] = NullPool
        if url.startswith("postgresql+psycopg"):
            # Transaction-mode PgBouncer does not support client-side prepared statements.
            connect_args["prepare_threshold"] = None

    engine = create_engine(
        url,
        connect_args=connect_args,
        **engine_kwargs,
    )
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_fks(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _session_factory


def reset_engine(database_url: str | None = None) -> Engine:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = build_engine(database_url)
    _session_factory = sessionmaker(
        bind=_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return _engine


def dispose_engine() -> None:
    """Release pooled connections cleanly on ASGI lifespan shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
        _engine = None
        _session_factory = None


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
