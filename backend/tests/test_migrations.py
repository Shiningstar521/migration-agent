"""Alembic migration tests on SQLite and a migrated PostgreSQL test database."""

from __future__ import annotations

import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from migration_agent.storage.database import create_database_engine

POSTGRES_URL = os.environ.get("MIGRATION_AGENT_TEST_DATABASE_URL")
HEAD_REVISION = "0006_chat_messages"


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
            "app_settings",
            "artifacts",
            "chat_messages",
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
        settings_columns = {
            column["name"]: column for column in inspector.get_columns("app_settings")
        }
        assert set(settings_columns) == {
            "id",
            "provider",
            "base_url",
            "model",
            "api_key",
            "timeout_seconds",
            "max_retries",
            "updated_at",
        }
        for name in ("provider", "base_url", "model", "api_key", "timeout_seconds", "max_retries"):
            assert settings_columns[name]["nullable"] is True
        assert settings_columns["updated_at"]["nullable"] is False
        task_columns = {column["name"]: column for column in inspector.get_columns("tasks")}
        assert "title" in task_columns
        assert task_columns["title"]["nullable"] is False
        assert "description" in task_columns
        assert task_columns["description"]["nullable"] is True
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
        for required in (
            "tasks",
            "runs",
            "events",
            "artifacts",
            "app_settings",
            "chat_messages",
            "alembic_version",
        ):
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


def test_draft_title_migration_backfills_existing_rows(tmp_path):
    url = f"sqlite+pysqlite:///{(tmp_path / 'backfill.db').as_posix()}"
    config = _config(url)
    command.upgrade(config, "0004_model_settings")
    engine = create_engine(url)
    long_name = "x" * 150
    rows = [
        ("a" * 32, "C:\\repos\\demo-project\\"),
        ("b" * 32, "/"),
        ("c" * 32, f"/tmp/{long_name}"),
    ]
    try:
        with engine.begin() as connection:
            for task_id, source_path in rows:
                connection.execute(
                    text(
                        "INSERT INTO tasks (id, status, source_path, acceptance_path, "
                        "validation_mode, workspace_root, scope_include, scope_exclude, "
                        "core_files, budget, run_config, created_at, updated_at) "
                        "VALUES (:id, 'pending', :source_path, '/contract.py', 'host', "
                        "'work', '[]', '[]', '[]', '{}', '{}', '2026-01-01', '2026-01-01')"
                    ),
                    {"id": task_id, "source_path": source_path},
                )
    finally:
        engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            titles = {
                row[0]: row[1]
                for row in connection.execute(text("SELECT id, title FROM tasks")).fetchall()
            }
        assert titles["a" * 32] == "demo-project"
        assert titles["b" * 32] == "未命名任务"
        assert titles["c" * 32] == "x" * 120
    finally:
        engine.dispose()
