"""Pure-helper tests for the PostgreSQL backup/restore verification script."""

import importlib.util
import sys
from pathlib import Path

import pytest


def load_backup_check():
    script = Path(__file__).resolve().parents[1] / "scripts" / "backup_restore_check.py"
    spec = importlib.util.spec_from_file_location("backup_restore_check", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_postgres_dsn_converts_sqlalchemy_driver_and_rejects_sqlite():
    module = load_backup_check()
    assert (
        module._postgres_dsn("postgresql+psycopg://user@host:5432/db")
        == "postgresql://user@host:5432/db"
    )
    with pytest.raises(ValueError):
        module._postgres_dsn("sqlite+pysqlite:///local.db")


def test_quote_escapes_identifiers():
    module = load_backup_check()
    assert module._quote("tasks") == '"tasks"'
    assert module._quote('weird"name') == '"weird""name"'
