"""Database engine configuration and session factories."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

DATABASE_URL_ENV = "MIGRATION_AGENT_DATABASE_URL"


class DatabaseConfigError(ValueError):
    """Raised when the database URL is missing or unsupported."""


def normalize_database_url(url: str) -> str:
    value = url.strip()
    if value.startswith("postgres://"):
        value = "postgresql+psycopg://" + value[len("postgres://") :]
    elif value.startswith("postgresql://"):
        value = "postgresql+psycopg://" + value[len("postgresql://") :]
    if value.startswith("postgresql+") and not value.startswith("postgresql+psycopg://"):
        raise DatabaseConfigError(
            "only the psycopg 3 driver is supported; use postgresql+psycopg://"
        )
    if value.startswith("sqlite") and not value.startswith(("sqlite://", "sqlite+pysqlite://")):
        raise DatabaseConfigError("only sqlite:// and sqlite+pysqlite:// are supported")
    if not (
        value.startswith("postgresql+psycopg://")
        or value.startswith("sqlite://")
        or value.startswith("sqlite+pysqlite://")
    ):
        raise DatabaseConfigError(f"unsupported database URL scheme: {value.split(':', 1)[0]}")
    return value


def database_url_from_env(name: str = DATABASE_URL_ENV) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise DatabaseConfigError(f"{name} is not set")
    return normalize_database_url(value)


def create_database_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    resolved = normalize_database_url(url) if url is not None else database_url_from_env()
    options: dict[str, Any] = {"echo": echo}
    if resolved.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
        if ":memory:" in resolved:
            options["poolclass"] = StaticPool
    else:
        options["pool_pre_ping"] = True
    engine = create_engine(resolved, **options)

    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


@dataclass(frozen=True)
class Database:
    engine: Engine
    sessions: sessionmaker[Session]

    @property
    def safe_url(self) -> str:
        return self.engine.url.render_as_string(hide_password=True)


def open_database(url: str | None = None, *, echo: bool = False) -> Database:
    engine = create_database_engine(url, echo=echo)
    sessions = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    return Database(engine=engine, sessions=sessions)
