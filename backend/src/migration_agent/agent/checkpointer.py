"""Explicit factories for persistent LangGraph checkpointers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver

from migration_agent.storage.database import (
    DatabaseConfigError,
    database_url_from_env,
    normalize_database_url,
)


def postgres_dsn(url: str | None = None) -> str:
    """Convert the project's SQLAlchemy URL to a psycopg-compatible DSN."""

    normalized = normalize_database_url(url or database_url_from_env())
    prefix = "postgresql+psycopg://"
    if not normalized.startswith(prefix):
        raise DatabaseConfigError("PostgresSaver requires a PostgreSQL database URL")
    return "postgresql://" + normalized[len(prefix) :]


@contextmanager
def open_postgres_checkpointer(url: str | None = None) -> Iterator[PostgresSaver]:
    """Keep one saver connection open for the complete graph invocation."""

    with PostgresSaver.from_conn_string(postgres_dsn(url)) as saver:
        yield saver


def setup_postgres_checkpointer(url: str | None = None) -> None:
    """Create or update LangGraph checkpoint tables.

    LangGraph owns these tables; keep them out of the Alembic business schema.
    """

    with open_postgres_checkpointer(url) as saver:
        saver.setup()
