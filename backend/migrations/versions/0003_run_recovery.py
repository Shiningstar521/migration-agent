"""Add recovery tracking to runs and deduplication keys to events.

Revision ID: 0003_run_recovery
Revises: 0002_run_config
Create Date: 2026-12-15

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_run_recovery"
down_revision: str | None = "0002_run_config"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column(
            "recovery_attempts",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "runs",
        sa.Column("recovery_not_before", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("events", sa.Column("dedup_key", sa.String(length=64), nullable=True))
    op.create_index(
        "uq_events_run_dedup",
        "events",
        ["run_id", "dedup_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_events_run_dedup", table_name="events")
    op.drop_column("events", "dedup_key")
    op.drop_column("runs", "recovery_not_before")
    op.drop_column("runs", "recovery_attempts")
