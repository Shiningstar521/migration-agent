"""Initial task, run, event and artifact tables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-12

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
EVENT_ID_TYPE = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
ACTIVE_RUN_SQL = "status IN ('queued', 'running', 'awaiting_confirmation')"


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.Column("source_commit", sa.String(length=64), nullable=True),
        sa.Column("acceptance_path", sa.Text(), nullable=False),
        sa.Column("target_project", sa.Text(), nullable=True),
        sa.Column("validation_mode", sa.String(length=16), nullable=False),
        sa.Column("image", sa.String(length=128), nullable=True),
        sa.Column("workspace_root", sa.Text(), nullable=False),
        sa.Column("scope_include", JSON_TYPE, nullable=False),
        sa.Column("scope_exclude", JSON_TYPE, nullable=False),
        sa.Column("core_files", JSON_TYPE, nullable=False),
        sa.Column("budget", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'awaiting_confirmation', "
            "'interrupted', 'succeeded', 'failed', 'cancelled')",
            name="ck_tasks_status",
        ),
        sa.CheckConstraint(
            "validation_mode IN ('host', 'docker')",
            name="ck_tasks_validation_mode",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tasks_status", "tasks", ["status"], unique=False)

    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("thread_id", sa.String(length=128), nullable=False),
        sa.Column("workspace_path", sa.Text(), nullable=False),
        sa.Column("source_commit", sa.String(length=64), nullable=True),
        sa.Column("start_checkpoint", sa.String(length=64), nullable=True),
        sa.Column("result_checkpoint", sa.String(length=64), nullable=True),
        sa.Column("plan", JSON_TYPE, nullable=True),
        sa.Column("confirmation", sa.String(length=16), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_reason", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("usage", JSON_TYPE, nullable=True),
        sa.Column("source_unchanged", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'awaiting_confirmation', 'interrupted', "
            "'succeeded', 'failed', 'cancelled')",
            name="ck_runs_status",
        ),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "attempt", name="uq_runs_task_attempt"),
        sa.UniqueConstraint("thread_id"),
    )
    op.create_index("ix_runs_task_status", "runs", ["task_id", "status"], unique=False)
    op.create_index(
        "uq_runs_active_task",
        "runs",
        ["task_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_RUN_SQL),
        sqlite_where=sa.text(ACTIVE_RUN_SQL),
    )

    op.create_table(
        "events",
        sa.Column("id", EVENT_ID_TYPE, autoincrement=True, nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("payload", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_events_run_id_id", "events", ["run_id", "id"], unique=False)
    op.create_index("ix_events_task_id_id", "events", ["task_id", "id"], unique=False)

    op.create_table(
        "artifacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("byte_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "kind",
            "relative_path",
            name="uq_artifacts_run_kind_path",
        ),
    )


def downgrade() -> None:
    op.drop_table("artifacts")
    op.drop_index("ix_events_task_id_id", table_name="events")
    op.drop_index("ix_events_run_id_id", table_name="events")
    op.drop_table("events")
    op.drop_index("uq_runs_active_task", table_name="runs")
    op.drop_index("ix_runs_task_status", table_name="runs")
    op.drop_table("runs")
    op.drop_index("ix_tasks_status", table_name="tasks")
    op.drop_table("tasks")
