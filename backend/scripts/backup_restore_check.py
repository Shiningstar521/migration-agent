"""Create a PostgreSQL logical data backup and verify restoring it in a scratch schema.

This is a self-contained verification helper for environments without local pg_dump:
it exports every public table with COPY, checks manifest hashes, restores into a
temporary schema, and compares row counts plus order-independent content checksums.
The public schema is never modified. Production backups should additionally use
pg_dump/pg_restore as documented in docs/阶段8/部署与运维.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import psycopg


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _postgres_dsn(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"postgresql", "postgres", "postgresql+psycopg"}:
        raise ValueError("MIGRATION_AGENT_DATABASE_URL must be a PostgreSQL URL")
    return urlunparse(parsed._replace(scheme="postgresql"))


def _tables(conn: psycopg.Connection) -> list[str]:
    query = """
        SELECT tablename
        FROM pg_tables
        WHERE schemaname = 'public'
        ORDER BY tablename
    """
    return [row[0] for row in conn.execute(query)]


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    query = """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
          AND is_generated = 'NEVER'
        ORDER BY ordinal_position
    """
    return [row[0] for row in conn.execute(query, (table,))]


def _checksum(conn: psycopg.Connection, schema: str, table: str) -> str:
    # Sorting row hashes makes the checksum independent of physical row order.
    query = f"""
        SELECT md5(
            COALESCE(
                string_agg(row_hash, '' ORDER BY row_hash),
                ''
            )
        )
        FROM (
            SELECT md5(row_to_json(t)::text) AS row_hash
            FROM {_quote(schema)}.{_quote(table)} AS t
        ) AS hashed
    """
    value = conn.execute(query).fetchone()
    return str(value[0]) if value and value[0] is not None else ""


def _export_table(
    conn: psycopg.Connection,
    table: str,
    columns: list[str],
    destination: Path,
) -> tuple[int, str]:
    column_sql = ", ".join(_quote(column) for column in columns)
    statement = f"COPY (SELECT {column_sql} FROM public.{_quote(table)}) TO STDOUT"
    digest = hashlib.sha256()
    with destination.open("wb") as handle:
        with conn.cursor().copy(statement) as copy:
            for block in copy:
                data = bytes(block)
                handle.write(data)
                digest.update(data)
    count = conn.execute(f"SELECT count(*) FROM public.{_quote(table)}").fetchone()
    return int(count[0]) if count else 0, digest.hexdigest()


def _restore_table(
    conn: psycopg.Connection,
    schema: str,
    table: str,
    columns: list[str],
    source: Path,
) -> int:
    column_sql = ", ".join(_quote(column) for column in columns)
    statement = f"COPY {_quote(schema)}.{_quote(table)} ({column_sql}) FROM STDIN"
    with source.open("rb") as handle:
        with conn.cursor().copy(statement) as copy:
            while True:
                block = handle.read(1 << 16)
                if not block:
                    break
                copy.write(block)
    count = conn.execute(f"SELECT count(*) FROM {_quote(schema)}.{_quote(table)}").fetchone()
    return int(count[0]) if count else 0


def backup_and_verify(dsn: str, output_dir: Path) -> dict[str, Any]:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    backup_dir = output_dir / run_id
    backup_dir.mkdir(parents=True)
    schema = f"migration_agent_restore_verify_{uuid.uuid4().hex[:8]}"
    manifest_tables: list[dict[str, Any]] = []
    restore_checks: list[dict[str, Any]] = []
    with psycopg.connect(dsn) as conn:
        # Export every table from one consistent read-only snapshot.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tables = _tables(conn)
        if not tables:
            raise RuntimeError("no public tables found")
        for table in tables:
            columns = _columns(conn, table)
            if not columns:
                continue
            source_file = backup_dir / f"{table}.copy"
            count, file_hash = _export_table(conn, table, columns, source_file)
            source_checksum = _checksum(conn, "public", table)
            manifest_tables.append(
                {
                    "table": table,
                    "columns": columns,
                    "rows": count,
                    "file": source_file.name,
                    "file_sha256": file_hash,
                    "content_checksum": source_checksum,
                }
            )
        manifest = {
            "schema_version": 1,
            "created_at": datetime.now(UTC).isoformat(),
            "database": urlparse(dsn).path.lstrip("/"),
            "tables": manifest_tables,
        }
        (backup_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        loaded = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
        manifest_errors = [
            entry["table"]
            for entry in loaded["tables"]
            if hashlib.sha256((backup_dir / entry["file"]).read_bytes()).hexdigest()
            != entry["file_sha256"]
        ]
        if manifest_errors:
            raise RuntimeError(f"backup file hash mismatch: {manifest_errors}")
        conn.commit()
        try:
            conn.execute(f"CREATE SCHEMA {_quote(schema)}")
            for entry in manifest_tables:
                table = entry["table"]
                columns = entry["columns"]
                conn.execute(
                    f"CREATE TABLE {_quote(schema)}.{_quote(table)} "
                    f"(LIKE public.{_quote(table)} INCLUDING ALL)"
                )
                source_file = backup_dir / entry["file"]
                restored_rows = _restore_table(conn, schema, table, entry["columns"], source_file)
                restored_checksum = _checksum(conn, schema, table)
                matches = (
                    restored_rows == entry["rows"]
                    and restored_checksum == entry["content_checksum"]
                )
                restore_checks.append(
                    {
                        "table": table,
                        "rows": restored_rows,
                        "content_checksum": restored_checksum,
                        "matches_backup": matches,
                    }
                )
        finally:
            conn.rollback()
            conn.execute(f"DROP SCHEMA IF EXISTS {_quote(schema)} CASCADE")
            conn.commit()
    failed = [item["table"] for item in restore_checks if not item["matches_backup"]]
    report = {
        "schema_version": 1,
        "run_id": run_id,
        "status": "passed" if not failed else "mismatch",
        "backup_dir": backup_dir.relative_to(output_dir).as_posix(),
        "tables": len(manifest_tables),
        "restore_schema": schema,
        "restore_checks": restore_checks,
        "failed_tables": failed,
    }
    (backup_dir / "restore-check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "work" / "backups",
    )
    args = parser.parse_args(argv)
    url = os.environ.get("MIGRATION_AGENT_DATABASE_URL", "").strip()
    if not url:
        parser.error("MIGRATION_AGENT_DATABASE_URL is not set")
    try:
        dsn = _postgres_dsn(url)
    except ValueError as error:
        parser.error(str(error))
    report = backup_and_verify(dsn, args.output_dir.expanduser().resolve())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
