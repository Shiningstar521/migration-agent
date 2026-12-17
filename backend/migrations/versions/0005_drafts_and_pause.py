"""Add draft titles/descriptions, paused statuses and pause request columns.

Revision ID: 0005_drafts_and_pause
Revises: 0004_model_settings
Create Date: 2026-12-16

"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_drafts_and_pause"
down_revision: str | None = "0004_model_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TASK_STATUSES = (
    "pending",
    "queued",
    "running",
    "awaiting_confirmation",
    "paused",
    "interrupted",
    "succeeded",
    "failed",
    "cancelled",
)
RUN_STATUSES = (
    "queued",
    "running",
    "awaiting_confirmation",
    "paused",
    "interrupted",
    "succeeded",
    "failed",
    "cancelled",
)
OLD_TASK_STATUSES = (
    "pending",
    "queued",
    "running",
    "awaiting_confirmation",
    "interrupted",
    "succeeded",
    "failed",
    "cancelled",
)
OLD_RUN_STATUSES = (
    "queued",
    "running",
    "awaiting_confirmation",
    "interrupted",
    "succeeded",
    "failed",
    "cancelled",
)
ACTIVE_RUN_SQL = "status IN ('queued', 'running', 'awaiting_confirmation', 'paused')"
OLD_ACTIVE_RUN_SQL = "status IN ('queued', 'running', 'awaiting_confirmation')"


def _status_sql(column: str, values: tuple[str, ...]) -> str:
    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


def _derive_title(source_path: str) -> str:
    value = (source_path or "").rstrip("/\\")
    parts = [part for part in re.split(r"[\\/]+", value) if part]
    title = parts[-1] if parts else "未命名任务"
    return title[:120] or "未命名任务"


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.add_column(
            sa.Column(
                "title",
                sa.String(length=120),
                nullable=False,
                server_default=sa.text("''"),
            )
        )
        batch_op.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch_op.drop_constraint("ck_tasks_status", type_="check")
        batch_op.create_check_constraint("ck_tasks_status", _status_sql("status", TASK_STATUSES))

    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, source_path FROM tasks")).fetchall()
    for row_id, source_path in rows:
        connection.execute(
            sa.text("UPDATE tasks SET title = :title WHERE id = :task_id"),
            {"title": _derive_title(source_path or ""), "task_id": row_id},
        )

    with op.batch_alter_table("runs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "pause_requested",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column("pause_requested_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.drop_constraint("ck_runs_status", type_="check")
        batch_op.create_check_constraint("ck_runs_status", _status_sql("status", RUN_STATUSES))
        batch_op.drop_index("uq_runs_active_task")
        batch_op.create_index(
            "uq_runs_active_task",
            ["task_id"],
            unique=True,
            sqlite_where=sa.text(ACTIVE_RUN_SQL),
            postgresql_where=sa.text(ACTIVE_RUN_SQL),
        )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("UPDATE runs SET status = 'interrupted' WHERE status = 'paused'"))
    connection.execute(sa.text("UPDATE tasks SET status = 'interrupted' WHERE status = 'paused'"))

    with op.batch_alter_table("runs") as batch_op:
        batch_op.drop_index("uq_runs_active_task")
        batch_op.create_index(
            "uq_runs_active_task",
            ["task_id"],
            unique=True,
            sqlite_where=sa.text(OLD_ACTIVE_RUN_SQL),
            postgresql_where=sa.text(OLD_ACTIVE_RUN_SQL),
        )
        batch_op.drop_constraint("ck_runs_status", type_="check")
        batch_op.create_check_constraint("ck_runs_status", _status_sql("status", OLD_RUN_STATUSES))
        batch_op.drop_column("pause_requested_at")
        batch_op.drop_column("pause_requested")

    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_constraint("ck_tasks_status", type_="check")
        batch_op.create_check_constraint(
            "ck_tasks_status", _status_sql("status", OLD_TASK_STATUSES)
        )
        batch_op.drop_column("description")
        batch_op.drop_column("title")
