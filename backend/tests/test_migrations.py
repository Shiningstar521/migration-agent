"""Alembic migration tests on SQLite and a migrated PostgreSQL test database."""

from __future__ import annotations

import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from migration_agent.storage.database import create_database_engine

POSTGRES_URL = os.environ.get("MIGRATION_AGENT_TEST_DATABASE_URL")
HEAD_REVISION = "0003_run_recovery"


def _config(url: str) -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    return config


def test_sqlite_upgrade_creates_schema_and_downgrade_removes_it(tmp_path):
    url = f"sqlite+pysqlite:///{(tmp_path / 'migration.db').as_posix()}"
    config = _config(url)

    command.upgrade(config, "head")
    command.upgrade(config, "head")

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) == {
            "alembic_version",
            "artifacts",
            "events",
            "runs",
            "tasks",
        }
        assert "uq_runs_active_task" in {index["name"] for index in inspector.get_indexes("runs")}
        assert "run_config" in {column["name"] for column in inspector.get_columns("tasks")}
        run_columns = {column["name"] for column in inspector.get_columns("runs")}
        assert {"recovery_attempts", "recovery_not_before"} <= run_columns
        assert "dedup_key" in {column["name"] for column in inspector.get_columns("events")}
        assert "uq_events_run_dedup" in {index["name"] for index in inspector.get_indexes("events")}
        with engine.connect() as connection:
            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        assert revision == HEAD_REVISION
    finally:
        engine.dispose()

    command.downgrade(config, "base")

    engine = create_engine(url)
    try:
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    finally:
        engine.dispose()


def test_postgres_schema_is_at_head():
    if not POSTGRES_URL:
        pytest.skip("MIGRATION_AGENT_TEST_DATABASE_URL is not set")
    engine = create_database_engine(POSTGRES_URL)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        for required in ("tasks", "runs", "events", "artifacts", "alembic_version"):
            assert required in tables
        assert "uq_runs_active_task" in {index["name"] for index in inspector.get_indexes("runs")}
        assert "run_config" in {column["name"] for column in inspector.get_columns("tasks")}
        run_columns = {column["name"] for column in inspector.get_columns("runs")}
        assert {"recovery_attempts", "recovery_not_before"} <= run_columns
        assert "dedup_key" in {column["name"] for column in inspector.get_columns("events")}
        assert "uq_events_run_dedup" in {index["name"] for index in inspector.get_indexes("events")}
        with engine.connect() as connection:
            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        assert revision == HEAD_REVISION
    finally:
        engine.dispose()
