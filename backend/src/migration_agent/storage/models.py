"""SQLAlchemy tables for tasks, runs, events and artifacts."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")
EVENT_ID_TYPE = BigInteger().with_variant(Integer(), "sqlite")
CHAT_MESSAGE_ID_TYPE = BigInteger().with_variant(Integer(), "sqlite")

TASK_STATUS_VALUES = (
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
RUN_STATUS_VALUES = (
    "queued",
    "running",
    "awaiting_confirmation",
    "paused",
    "interrupted",
    "succeeded",
    "failed",
    "cancelled",
)
ACTIVE_RUN_SQL = "status IN ('queued', 'running', 'awaiting_confirmation', 'paused')"


def _now() -> datetime:
    return datetime.now(UTC)


def _status_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    rendered = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class Base(DeclarativeBase):
    pass


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        _status_check("status", TASK_STATUS_VALUES, "ck_tasks_status"),
        CheckConstraint("validation_mode IN ('host', 'docker')", name="ck_tasks_validation_mode"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    title: Mapped[str] = mapped_column(
        String(120), nullable=False, default="", server_default=text("''")
    )
    description: Mapped[str | None] = mapped_column(Text)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_commit: Mapped[str | None] = mapped_column(String(64))
    acceptance_path: Mapped[str] = mapped_column(Text, nullable=False)
    target_project: Mapped[str | None] = mapped_column(Text)
    validation_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="host")
    image: Mapped[str | None] = mapped_column(String(128))
    workspace_root: Mapped[str] = mapped_column(Text, nullable=False)
    scope_include: Mapped[list[str]] = mapped_column(JSON_TYPE, nullable=False, default=list)
    scope_exclude: Mapped[list[str]] = mapped_column(JSON_TYPE, nullable=False, default=list)
    core_files: Mapped[list[str]] = mapped_column(JSON_TYPE, nullable=False, default=list)
    budget: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, nullable=False, default=dict)
    run_config: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("task_id", "attempt", name="uq_runs_task_attempt"),
        _status_check("status", RUN_STATUS_VALUES, "ck_runs_status"),
        Index("ix_runs_task_status", "task_id", "status"),
        Index(
            "uq_runs_active_task",
            "task_id",
            unique=True,
            postgresql_where=text(ACTIVE_RUN_SQL),
            sqlite_where=text(ACTIVE_RUN_SQL),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    worker_id: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    thread_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    workspace_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_commit: Mapped[str | None] = mapped_column(String(64))
    start_checkpoint: Mapped[str | None] = mapped_column(String(64))
    result_checkpoint: Mapped[str | None] = mapped_column(String(64))
    recovery_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recovery_not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pause_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    pause_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE)
    confirmation: Mapped[str | None] = mapped_column(String(16))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_reason: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE)
    source_unchanged: Mapped[bool | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_run_id_id", "run_id", "id"),
        Index("ix_events_task_id_id", "task_id", "id"),
        Index("uq_events_run_dedup", "run_id", "dedup_key", unique=True),
    )

    id: Mapped[int] = mapped_column(EVENT_ID_TYPE, primary_key=True, autoincrement=True)
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("runs.id", ondelete="CASCADE"),
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, nullable=False, default=dict)
    dedup_key: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "kind",
            "relative_path",
            name="uq_artifacts_run_kind_path",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class AppSettings(Base):
    """Single-row model override table; NULL means "inherit environment/default"."""

    __tablename__ = "app_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_app_settings_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    provider: Mapped[str | None] = mapped_column(String(32))
    base_url: Mapped[str | None] = mapped_column(String(512))
    model: Mapped[str | None] = mapped_column(String(128))
    api_key: Mapped[str | None] = mapped_column(Text)
    timeout_seconds: Mapped[float | None] = mapped_column(Float)
    max_retries: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class ChatMessage(Base):
    """One persisted task chat message."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
        Index("ix_chat_messages_task_id_id", "task_id", "id"),
    )

    id: Mapped[int] = mapped_column(CHAT_MESSAGE_ID_TYPE, primary_key=True, autoincrement=True)
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON_TYPE, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
