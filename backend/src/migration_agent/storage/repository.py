"""Transactional repository for task, run, event and artifact state."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from migration_agent.storage.errors import (
    ConflictError,
    InvalidTransitionError,
    NotFoundError,
    StorageError,
)
from migration_agent.storage.models import (
    AppSettings,
    Artifact,
    ChatMessage,
    Event,
    Run,
    Task,
)
from migration_agent.storage.state import (
    ACTIVE_RUN_STATUSES,
    RunStatus,
    TaskStatus,
    ensure_run_transition,
    ensure_task_transition,
    is_terminal,
)

TASK_LIST_DEFAULT_LIMIT = 50
TASK_LIST_MAX_LIMIT = 200


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _uuid(value: UUID | str) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def derive_task_title(source_path: str) -> str:
    """Single source of truth for default task titles (slash and backslash aware)."""
    value = (source_path or "").rstrip("/\\")
    parts = [part for part in re.split(r"[\\/]+", value) if part]
    title = parts[-1] if parts else "未命名任务"
    return title[:120] or "未命名任务"


def normalize_task_title(title: str | None, source_path: str) -> str:
    if title is not None:
        cleaned = title.strip()
        if cleaned:
            return cleaned[:120]
    return derive_task_title(source_path)


def normalize_task_description(description: str | None) -> str | None:
    if description is None:
        return None
    cleaned = description.strip()
    return cleaned or None


class TaskRepository:
    """Owns transactions and compare-and-set transitions for one task service."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    # ------------------------------------------------------------------ tasks

    def create_task(
        self,
        *,
        source_path: str,
        acceptance_path: str,
        workspace_root: str,
        source_commit: str | None = None,
        target_project: str | None = None,
        validation_mode: str = "host",
        image: str | None = None,
        scope_include: Sequence[str] = (),
        scope_exclude: Sequence[str] = (),
        core_files: Sequence[str] = (),
        budget: Mapping[str, Any] | None = None,
        run_config: Mapping[str, Any] | None = None,
        task_id: UUID | str | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> Task:
        with self._sessions.begin() as session:
            task = Task(
                id=_uuid(task_id) if task_id is not None else uuid4(),
                status=TaskStatus.PENDING.value,
                title=normalize_task_title(title, source_path),
                description=normalize_task_description(description),
                source_path=source_path,
                source_commit=source_commit,
                acceptance_path=acceptance_path,
                target_project=target_project,
                validation_mode=validation_mode,
                image=image,
                workspace_root=workspace_root,
                scope_include=list(scope_include),
                scope_exclude=list(scope_exclude),
                core_files=list(core_files),
                budget=dict(budget or {}),
                run_config=dict(run_config or {}),
            )
            session.add(task)
            session.flush()
            self._append_event(
                session,
                task.id,
                None,
                "task_created",
                {"source_path": source_path, "source_commit": source_commit},
            )
            return task

    def get_task(self, task_id: UUID | str) -> Task:
        with self._sessions() as session:
            task = session.get(Task, _uuid(task_id))
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            return task

    def raise_task_budget(
        self, task_id: UUID | str, increments: Mapping[str, int | float]
    ) -> dict[str, Any]:
        """Add amounts to selected budget fields of a running task's config."""
        identifier = _uuid(task_id)
        with self._sessions.begin() as session:
            task = session.get(Task, identifier, with_for_update=True)
            if task is None:
                raise NotFoundError(f"task not found: {task_id}")
            budget = dict(task.budget or {})
            for key, amount in increments.items():
                current = budget.get(key)
                if not isinstance(current, (int, float)) or isinstance(current, bool):
                    continue
                if current < 0:  # already unlimited
                    continue
                budget[key] = max(current + amount, 0)
            task.budget = budget
            task.updated_at = _now()
            session.flush()
            return budget

    def list_tasks(self, *, limit: int = TASK_LIST_DEFAULT_LIMIT, offset: int = 0) -> list[Task]:
        with self._sessions() as session:
            statement = (
                select(Task)
                .order_by(Task.created_at.desc(), Task.id)
                .offset(max(offset, 0))
                .limit(max(1, min(limit, TASK_LIST_MAX_LIMIT)))
            )
            return list(session.scalars(statement))

    # ---------------------------------------------------------- app settings

    @staticmethod
    def _app_settings_payload(row: AppSettings) -> dict[str, Any]:
        return {
            "provider": row.provider,
            "base_url": row.base_url,
            "model": row.model,
            "api_key": row.api_key,
            "timeout_seconds": row.timeout_seconds,
            "max_retries": row.max_retries,
            "updated_at": row.updated_at,
        }

    def get_app_settings(self) -> dict[str, Any] | None:
        with self._sessions() as session:
            row = session.get(AppSettings, 1)
            if row is None:
                return None
            return self._app_settings_payload(row)

    def upsert_app_settings(self, values: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {"provider", "base_url", "model", "api_key", "timeout_seconds", "max_retries"}
        with self._sessions.begin() as session:
            row = session.get(AppSettings, 1)
            if row is None:
                row = AppSettings(id=1, updated_at=_now())
                session.add(row)
            for key in allowed:
                if key in values:
                    setattr(row, key, values[key])
            row.updated_at = _now()
            session.flush()
            return self._app_settings_payload(row)

    def delete_app_settings(self) -> None:
        with self._sessions.begin() as session:
            row = session.get(AppSettings, 1)
            if row is not None:
                session.delete(row)

    # ----------------------------------------------------------------- drafts

    @staticmethod
    def _editable_draft_in_session(session: Session, task: Task) -> bool:
        if task.status != TaskStatus.PENDING.value:
            return False
        other_run = session.scalar(
            select(Run.id)
            .where(
                Run.task_id == task.id,
                Run.status != RunStatus.CANCELLED.value,
            )
            .limit(1)
        )
        return other_run is None

    def is_editable_draft(self, task_id: UUID | str) -> bool:
        with self._sessions() as session:
            task = session.get(Task, _uuid(task_id))
            if task is None:
                return False
            return self._editable_draft_in_session(session, task)

    def update_draft(
        self,
        task_id: UUID | str,
        *,
        title: str | None,
        description: str | None,
        source_path: str,
        source_commit: str | None,
        acceptance_path: str,
        target_project: str | None,
        validation_mode: str,
        image: str | None,
        workspace_root: str,
        scope_include: Sequence[str],
        scope_exclude: Sequence[str],
        core_files: Sequence[str],
        budget: Mapping[str, Any],
        run_config: Mapping[str, Any],
    ) -> Task:
        identifier = _uuid(task_id)
        with self._sessions.begin() as session:
            task = session.get(Task, identifier, with_for_update=True)
            if task is None:
                raise NotFoundError(f"task not found: {identifier}")
            if not self._editable_draft_in_session(session, task):
                raise ConflictError(
                    f"task {identifier} is not an editable draft",
                    code="task_not_editable",
                )
            task.title = normalize_task_title(title, source_path)
            task.description = normalize_task_description(description)
            task.source_path = source_path
            task.source_commit = source_commit
            task.acceptance_path = acceptance_path
            task.target_project = target_project
            task.validation_mode = validation_mode
            task.image = image
            task.workspace_root = workspace_root
            task.scope_include = list(scope_include)
            task.scope_exclude = list(scope_exclude)
            task.core_files = list(core_files)
            task.budget = dict(budget)
            task.run_config = dict(run_config)
            task.updated_at = _now()
            session.flush()
            return task

    def delete_draft(self, task_id: UUID | str) -> None:
        identifier = _uuid(task_id)
        with self._sessions.begin() as session:
            task = session.get(Task, identifier, with_for_update=True)
            if task is None:
                raise NotFoundError(f"task not found: {identifier}")
            if not self._editable_draft_in_session(session, task):
                raise ConflictError(
                    f"task {identifier} cannot be deleted",
                    code="task_not_deletable",
                )
            session.delete(task)
            session.flush()

    # ------------------------------------------------------------------- chat

    def create_chat_message(
        self,
        task_id: UUID | str,
        *,
        role: str,
        content: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> ChatMessage:
        identifier = _uuid(task_id)
        with self._sessions.begin() as session:
            task = session.get(Task, identifier)
            if task is None:
                raise NotFoundError(f"task not found: {identifier}")
            message = ChatMessage(
                task_id=identifier,
                role=role,
                content=content,
                message_metadata=dict(metadata or {}),
            )
            session.add(message)
            session.flush()
            session.refresh(message)
            return message

    def list_chat_messages(
        self,
        task_id: UUID | str,
        *,
        before_id: int | None = None,
        limit: int = 50,
    ) -> tuple[list[ChatMessage], bool]:
        """Return one page of messages ascending by id and a has_more flag.

        Without ``before_id`` the newest page is selected.  With ``before_id``
        the page contains messages with ``id < before_id``.
        """
        identifier = _uuid(task_id)
        bounded = max(1, min(limit, 200))
        with self._sessions() as session:
            statement = select(ChatMessage).where(ChatMessage.task_id == identifier)
            if before_id is not None:
                statement = statement.where(ChatMessage.id < before_id)
            statement = statement.order_by(ChatMessage.id.desc()).limit(bounded + 1)
            rows = list(session.scalars(statement))
        has_more = len(rows) > bounded
        page = rows[:bounded]
        page.reverse()
        return page, has_more

    # ------------------------------------------------------------------- runs

    def create_run(
        self,
        task_id: UUID | str,
        *,
        workspace_path: str,
        source_commit: str | None = None,
        thread_id: str | None = None,
        start_checkpoint: str | None = None,
    ) -> Run:
        identifier = _uuid(task_id)
        try:
            with self._sessions.begin() as session:
                task = session.get(Task, identifier, with_for_update=True)
                if task is None:
                    raise NotFoundError(f"task not found: {identifier}")
                if task.status != TaskStatus.PENDING.value:
                    active = session.scalar(
                        select(Run).where(
                            Run.task_id == identifier,
                            Run.status.in_(ACTIVE_RUN_STATUSES),
                        )
                    )
                    if active is not None:
                        raise ConflictError(
                            "the task already has an active run",
                            code="active_run_exists",
                        )
                    raise InvalidTransitionError(
                        f"task {identifier} is {task.status}, expected pending"
                    )
                attempt = (
                    session.scalar(select(func.max(Run.attempt)).where(Run.task_id == identifier))
                    or 0
                ) + 1
                run = Run(
                    task_id=identifier,
                    attempt=attempt,
                    status=RunStatus.QUEUED.value,
                    thread_id=thread_id or f"{identifier}:{attempt}",
                    workspace_path=workspace_path,
                    source_commit=source_commit,
                    start_checkpoint=start_checkpoint,
                )
                session.add(run)
                session.flush()
                self._set_task_status(
                    session,
                    identifier,
                    TaskStatus.QUEUED,
                    expected={TaskStatus.PENDING.value},
                )
                self._append_event(
                    session,
                    identifier,
                    run.id,
                    "run_created",
                    {"attempt": attempt, "thread_id": run.thread_id},
                )
                return run
        except IntegrityError as error:
            raise ConflictError(
                "the task already has an active run",
                code="active_run_exists",
            ) from error

    def get_run(self, run_id: UUID | str) -> Run:
        with self._sessions() as session:
            run = session.get(Run, _uuid(run_id))
            if run is None:
                raise NotFoundError(f"run not found: {run_id}")
            return run

    def get_active_run(self, task_id: UUID | str) -> Run | None:
        with self._sessions() as session:
            return session.scalar(
                select(Run).where(
                    Run.task_id == _uuid(task_id),
                    Run.status.in_(ACTIVE_RUN_STATUSES),
                )
            )

    def list_runs(self, task_id: UUID | str) -> list[Run]:
        with self._sessions() as session:
            statement = select(Run).where(Run.task_id == _uuid(task_id)).order_by(Run.attempt)
            return list(session.scalars(statement))

    def list_runs_by_status(
        self,
        status: RunStatus | str,
        *,
        limit: int = 100,
    ) -> list[Run]:
        try:
            target = RunStatus(status)
        except ValueError as error:
            raise InvalidTransitionError(f"unknown run status: {status!r}") from error
        with self._sessions() as session:
            statement = (
                select(Run)
                .where(Run.status == target.value)
                .order_by(Run.created_at, Run.id)
                .limit(max(1, min(limit, 1_000)))
            )
            return list(session.scalars(statement))

    def claim_run(
        self,
        run_id: UUID | str,
        *,
        worker_id: str,
        lease_seconds: float = 60.0,
    ) -> Run | None:
        if not worker_id.strip():
            raise StorageError("worker_id must not be empty", code="invalid_worker")
        if lease_seconds <= 0:
            raise StorageError("lease_seconds must be positive", code="invalid_lease")
        identifier = _uuid(run_id)
        now = _now()
        expires = now + timedelta(seconds=lease_seconds)
        with self._sessions.begin() as session:
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.QUEUED.value,
                )
                .values(
                    status=RunStatus.RUNNING.value,
                    worker_id=worker_id,
                    lease_expires_at=expires,
                    heartbeat_at=now,
                    started_at=func.coalesce(Run.started_at, now),
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                return None
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.RUNNING,
                expected={TaskStatus.QUEUED.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_claimed",
                {"worker_id": worker_id, "lease_expires_at": expires.isoformat()},
            )
            return run

    def heartbeat(
        self,
        run_id: UUID | str,
        *,
        worker_id: str,
        lease_seconds: float = 60.0,
    ) -> bool:
        if lease_seconds <= 0:
            raise StorageError("lease_seconds must be positive", code="invalid_lease")
        now = _now()
        expires = now + timedelta(seconds=lease_seconds)
        with self._sessions.begin() as session:
            result = session.execute(
                update(Run)
                .where(
                    Run.id == _uuid(run_id),
                    Run.worker_id == worker_id,
                    Run.status == RunStatus.RUNNING.value,
                )
                .values(heartbeat_at=now, lease_expires_at=expires)
                .execution_options(synchronize_session=False)
            )
            return result.rowcount == 1

    def set_run_start_checkpoint(
        self,
        run_id: UUID | str,
        *,
        checkpoint: str,
        worker_id: str | None = None,
    ) -> Run:
        identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.RUNNING.value:
                raise InvalidTransitionError(f"run {identifier} is {run.status}, expected running")
            conditions = [
                Run.id == identifier,
                Run.status == RunStatus.RUNNING.value,
            ]
            if worker_id is not None:
                self._ensure_worker_owns_run(run, worker_id=worker_id, now=now)
                conditions.append(Run.worker_id == worker_id)
            result = session.execute(
                update(Run)
                .where(*conditions)
                .values(start_checkpoint=checkpoint)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "run state changed while recording start checkpoint",
                    code="run_state_conflict",
                )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "start_checkpoint_recorded",
                {"checkpoint": checkpoint},
            )
            session.refresh(run)
            return run

    def request_pause(self, run_id: UUID | str) -> Run | None:
        """Request a cooperative pause for a running run (idempotent)."""
        identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status == RunStatus.PAUSED.value or (
                run.status == RunStatus.RUNNING.value and run.pause_requested
            ):
                return run
            if run.status != RunStatus.RUNNING.value:
                return None
            run.pause_requested = True
            run.pause_requested_at = now
            session.flush()
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_pause_requested",
                {"requested_at": now.isoformat()},
            )
            return run

    def release_run(
        self,
        run_id: UUID | str,
        *,
        worker_id: str,
        stop_reason: str | None = None,
    ) -> Run | None:
        """Return a running run to the queue when its current worker releases it."""

        if not worker_id.strip():
            raise StorageError("worker_id must not be empty", code="invalid_worker")
        identifier = _uuid(run_id)
        with self._sessions.begin() as session:
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.RUNNING.value or run.worker_id != worker_id:
                return None
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.RUNNING.value,
                    Run.worker_id == worker_id,
                )
                .values(
                    status=RunStatus.QUEUED.value,
                    worker_id=None,
                    lease_expires_at=None,
                    stop_reason=None,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                return None
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.QUEUED,
                expected={TaskStatus.RUNNING.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_released",
                {"worker_id": worker_id, "reason": stop_reason},
            )
            session.refresh(run)
            return run

    def mark_awaiting_confirmation(
        self,
        run_id: UUID | str,
        *,
        plan: Mapping[str, Any],
        usage: Mapping[str, Any] | None = None,
        worker_id: str | None = None,
    ) -> Run:
        identifier = _uuid(run_id)
        now = _now()
        values: dict[str, Any] = {
            "status": RunStatus.AWAITING_CONFIRMATION.value,
            "plan": dict(plan),
            "worker_id": None,
            "lease_expires_at": None,
            "heartbeat_at": now,
            "pause_requested": False,
            "pause_requested_at": None,
        }
        if usage is not None:
            values["usage"] = dict(usage)
        with self._sessions.begin() as session:
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.RUNNING.value:
                raise InvalidTransitionError(f"run {identifier} is {run.status}, expected running")
            conditions = [
                Run.id == identifier,
                Run.status == RunStatus.RUNNING.value,
            ]
            if worker_id is not None:
                self._ensure_worker_owns_run(run, worker_id=worker_id, now=now)
                conditions.append(Run.worker_id == worker_id)
            result = session.execute(
                update(Run)
                .where(*conditions)
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "run state changed while awaiting confirmation",
                    code="run_state_conflict",
                )
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.AWAITING_CONFIRMATION,
                expected={TaskStatus.RUNNING.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "plan_ready",
                {"plan": dict(plan)},
            )
            session.refresh(run)
            return run

    def record_confirmation(
        self,
        run_id: UUID | str,
        *,
        approved: bool,
    ) -> Run:
        identifier = _uuid(run_id)
        now = _now()
        target = RunStatus.QUEUED if approved else RunStatus.CANCELLED
        task_target = TaskStatus.QUEUED if approved else TaskStatus.CANCELLED
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.AWAITING_CONFIRMATION.value:
                raise InvalidTransitionError(
                    f"run {identifier} is {run.status}, expected awaiting_confirmation"
                )
            ensure_run_transition(run.status, target)
            ensure_task_transition(TaskStatus.AWAITING_CONFIRMATION, task_target)
            values: dict[str, Any] = {
                "status": target.value,
                "confirmation": "approved" if approved else "rejected",
                "confirmed_at": now,
                "worker_id": None,
                "lease_expires_at": None,
            }
            if approved:
                values["stop_reason"] = None
            else:
                values["finished_at"] = now
                values["stop_reason"] = "plan_rejected"
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.AWAITING_CONFIRMATION.value,
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "run state changed during confirmation",
                    code="run_state_conflict",
                )
            self._set_task_status(
                session,
                run.task_id,
                task_target,
                expected={TaskStatus.AWAITING_CONFIRMATION.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "plan_approved" if approved else "plan_rejected",
                {},
            )
            session.refresh(run)
            return run

    def set_run_plan(self, run_id: UUID | str, *, plan: Mapping[str, Any]) -> Run:
        identifier = _uuid(run_id)
        allowed = {
            RunStatus.AWAITING_CONFIRMATION.value,
            RunStatus.QUEUED.value,
        }
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status not in allowed:
                raise InvalidTransitionError(
                    f"run {identifier} is {run.status}, expected awaiting_confirmation or queued"
                )
            run.plan = dict(plan)
            session.flush()
            self._append_event(
                session,
                run.task_id,
                run.id,
                "plan_reconciled",
                {"plan": dict(plan)},
            )
            return run

    def requeue_run(
        self,
        run_id: UUID | str,
        *,
        recovery_backoff_seconds: float = 0.0,
        clear_pause_request: bool = False,
    ) -> Run:
        if recovery_backoff_seconds < 0:
            raise StorageError("recovery_backoff_seconds cannot be negative", code="invalid_lease")
        identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status == RunStatus.QUEUED.value:
                return run
            if run.status != RunStatus.INTERRUPTED.value:
                raise InvalidTransitionError(
                    f"run {identifier} is {run.status}, expected interrupted"
                )
            ensure_run_transition(run.status, RunStatus.QUEUED)
            attempts = (run.recovery_attempts or 0) + 1
            delay = recovery_backoff_seconds * (2 ** (attempts - 1))
            not_before = now + timedelta(seconds=delay) if delay > 0 else None
            values: dict[str, Any] = {
                "status": RunStatus.QUEUED.value,
                "worker_id": None,
                "lease_expires_at": None,
                "stop_reason": None,
                "recovery_attempts": attempts,
                "recovery_not_before": not_before,
            }
            if clear_pause_request:
                values["pause_requested"] = False
                values["pause_requested_at"] = None
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.INTERRUPTED.value,
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "run state changed during requeue",
                    code="run_state_conflict",
                )
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.QUEUED,
                expected={TaskStatus.INTERRUPTED.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_requeued",
                {
                    "recovery_attempts": attempts,
                    "not_before": not_before.isoformat() if not_before else None,
                },
            )
            session.refresh(run)
            return run

    def fail_interrupted_run(
        self,
        run_id: UUID | str,
        *,
        stop_reason: str = "recovery_exhausted",
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> Run | None:
        """Mark an interrupted run failed when it can no longer be recovered."""

        identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.INTERRUPTED.value:
                return None
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.INTERRUPTED.value,
                )
                .values(
                    status=RunStatus.FAILED.value,
                    stop_reason=stop_reason,
                    error_code=error_code or stop_reason,
                    error_message=error_message,
                    finished_at=now,
                    worker_id=None,
                    lease_expires_at=None,
                    pause_requested=False,
                    pause_requested_at=None,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                return None
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.FAILED,
                expected={TaskStatus.INTERRUPTED.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "recovery_failed",
                {"reason": stop_reason, "error": error_message},
            )
            session.refresh(run)
            return run

    def finish_run(
        self,
        run_id: UUID | str,
        status: RunStatus | str,
        *,
        stop_reason: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        usage: Mapping[str, Any] | None = None,
        source_unchanged: bool | None = None,
        result_checkpoint: str | None = None,
        worker_id: str | None = None,
    ) -> Run:
        try:
            target = RunStatus(status)
        except ValueError as error:
            raise InvalidTransitionError(f"unknown run status: {status!r}") from error
        if target not in {RunStatus.SUCCEEDED, RunStatus.FAILED}:
            raise InvalidTransitionError("finish_run only accepts succeeded or failed")
        identifier = _uuid(run_id)
        now = _now()
        task_target = TaskStatus.SUCCEEDED if target is RunStatus.SUCCEEDED else TaskStatus.FAILED
        with self._sessions.begin() as session:
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.RUNNING.value:
                raise InvalidTransitionError(f"run {identifier} is {run.status}, expected running")
            conditions = [
                Run.id == identifier,
                Run.status == RunStatus.RUNNING.value,
            ]
            if worker_id is not None:
                self._ensure_worker_owns_run(run, worker_id=worker_id, now=now)
                conditions.append(Run.worker_id == worker_id)
            ensure_run_transition(run.status, target)
            result = session.execute(
                update(Run)
                .where(*conditions)
                .values(
                    status=target.value,
                    stop_reason=stop_reason,
                    error_code=error_code,
                    error_message=error_message,
                    usage=dict(usage) if usage is not None else None,
                    source_unchanged=source_unchanged,
                    result_checkpoint=result_checkpoint,
                    finished_at=now,
                    worker_id=None,
                    lease_expires_at=None,
                    pause_requested=False,
                    pause_requested_at=None,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "run state changed during finish",
                    code="run_state_conflict",
                )
            self._set_task_status(
                session,
                run.task_id,
                task_target,
                expected={TaskStatus.RUNNING.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_finished",
                {
                    "status": target.value,
                    "stop_reason": stop_reason,
                    "source_unchanged": source_unchanged,
                },
            )
            session.refresh(run)
            return run

    def interrupt_expired_leases(
        self,
        *,
        now: datetime | None = None,
        run_id: UUID | str | None = None,
    ) -> list[UUID]:
        reference = now or _now()
        with self._sessions.begin() as session:
            conditions = [
                Run.status == RunStatus.RUNNING.value,
                Run.lease_expires_at.is_not(None),
                Run.lease_expires_at < reference,
            ]
            if run_id is not None:
                conditions.append(Run.id == _uuid(run_id))
            expired_ids = list(session.scalars(select(Run.id).where(*conditions)))
            interrupted: list[UUID] = []
            for run_id in expired_ids:
                run = session.get(Run, run_id)
                if run is None:
                    continue
                previous_worker = run.worker_id
                result = session.execute(
                    update(Run)
                    .where(
                        Run.id == run_id,
                        Run.status == RunStatus.RUNNING.value,
                        Run.lease_expires_at < reference,
                    )
                    .values(
                        status=RunStatus.INTERRUPTED.value,
                        worker_id=None,
                        lease_expires_at=None,
                        stop_reason="lease_expired",
                    )
                    .execution_options(synchronize_session=False)
                )
                if result.rowcount != 1:
                    continue
                self._set_task_status(
                    session,
                    run.task_id,
                    TaskStatus.INTERRUPTED,
                    expected={TaskStatus.RUNNING.value},
                )
                self._append_event(
                    session,
                    run.task_id,
                    run.id,
                    "lease_expired",
                    {"worker_id": previous_worker},
                )
                interrupted.append(run_id)
            return interrupted

    def revert_failed_start(self, task_id: UUID | str, run_id: UUID | str) -> None:
        """Compensate a draft start whose dispatch failed.

        The new run becomes cancelled (event ``run_cancelled``) and the task
        returns to pending (event ``start_dispatch_failed``) so it can be
        edited, deleted or started again.
        """
        identifier = _uuid(task_id)
        run_identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            task = session.get(Task, identifier, with_for_update=True)
            if task is None:
                raise NotFoundError(f"task not found: {identifier}")
            run = session.get(Run, run_identifier)
            if run is None or run.task_id != identifier:
                raise NotFoundError(f"run not found: {run_identifier}")
            if run.status != RunStatus.QUEUED.value or task.status != TaskStatus.QUEUED.value:
                raise ConflictError(
                    "task or run state changed while compensating start",
                    code="run_state_conflict",
                )
            ensure_run_transition(run.status, RunStatus.CANCELLED)
            ensure_task_transition(task.status, TaskStatus.PENDING)
            run.status = RunStatus.CANCELLED.value
            run.finished_at = now
            run.stop_reason = "dispatch_failed"
            run.worker_id = None
            run.lease_expires_at = None
            task.status = TaskStatus.PENDING.value
            task.updated_at = now
            self._append_event(
                session,
                identifier,
                run.id,
                "run_cancelled",
                {"reason": "dispatch_failed"},
            )
            self._append_event(
                session,
                identifier,
                run.id,
                "start_dispatch_failed",
                {},
            )

    def mark_paused(
        self,
        run_id: UUID | str,
        *,
        worker_id: str | None = None,
        usage: Mapping[str, Any] | None = None,
        source_unchanged: bool | None = None,
        result_checkpoint: str | None = None,
        stop_reason: str = "paused",
    ) -> Run | None:
        """CAS running -> paused while the worker still owns a valid lease."""
        identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.RUNNING.value:
                return None
            if worker_id is not None and run.worker_id != worker_id:
                return None
            if run.lease_expires_at is None or _as_utc(run.lease_expires_at) <= now:
                return None
            ensure_run_transition(run.status, RunStatus.PAUSED)
            ensure_task_transition(TaskStatus.RUNNING, TaskStatus.PAUSED)
            conditions = [
                Run.id == identifier,
                Run.status == RunStatus.RUNNING.value,
                Run.lease_expires_at.is_not(None),
                Run.lease_expires_at > now,
            ]
            if worker_id is not None:
                conditions.append(Run.worker_id == worker_id)
            result = session.execute(
                update(Run)
                .where(*conditions)
                .values(
                    status=RunStatus.PAUSED.value,
                    pause_requested=False,
                    pause_requested_at=None,
                    worker_id=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    usage=dict(usage) if usage is not None else run.usage,
                    source_unchanged=source_unchanged,
                    result_checkpoint=(
                        result_checkpoint
                        if result_checkpoint is not None
                        else run.result_checkpoint
                    ),
                    stop_reason=stop_reason,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                return None
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.PAUSED,
                expected={TaskStatus.RUNNING.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_paused_by_user",
                {"reason": "paused", "usage": dict(usage) if usage is not None else {}},
            )
            session.refresh(run)
            return run

    def requeue_paused(
        self,
        run_id: UUID | str,
        *,
        action: str = "resume",
        budget_increments: Mapping[str, int | float] | None = None,
    ) -> Run:
        identifier = _uuid(run_id)
        now = _now()
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            if run.status != RunStatus.PAUSED.value:
                raise InvalidTransitionError(f"run {identifier} is {run.status}, expected paused")
            ensure_run_transition(run.status, RunStatus.QUEUED)
            ensure_task_transition(TaskStatus.PAUSED, TaskStatus.QUEUED)
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.PAUSED.value,
                )
                .values(
                    status=RunStatus.QUEUED.value,
                    pause_requested=False,
                    pause_requested_at=None,
                    stop_reason=None,
                    error_code=None,
                    error_message=None,
                    worker_id=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise ConflictError(
                    "run state changed during paused requeue",
                    code="run_state_conflict",
                )
            if budget_increments:
                task = session.get(Task, run.task_id, with_for_update=True)
                if task is None:
                    raise NotFoundError(f"task not found: {run.task_id}")
                budget = dict(task.budget or {})
                for key, amount in budget_increments.items():
                    current = budget.get(key)
                    if not isinstance(current, (int, float)) or isinstance(current, bool):
                        continue
                    if current < 0:
                        continue
                    budget[key] = max(current + amount, 0)
                task.budget = budget
                task.updated_at = now
                session.flush()
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.QUEUED,
                expected={TaskStatus.PAUSED.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_resumed_by_user",
                {"resumed_at": now.isoformat(), "action": action},
            )
            session.refresh(run)
            return run

    def revert_paused_resume(self, run_id: UUID | str) -> bool:
        identifier = _uuid(run_id)
        with self._sessions.begin() as session:
            run = session.get(Run, identifier, with_for_update=True)
            if run is None:
                return False
            if run.status != RunStatus.QUEUED.value:
                return False
            task = session.get(Task, run.task_id, with_for_update=True)
            if task is None or task.status != TaskStatus.QUEUED.value:
                return False
            ensure_run_transition(run.status, RunStatus.PAUSED)
            ensure_task_transition(task.status, TaskStatus.PAUSED)
            result = session.execute(
                update(Run)
                .where(
                    Run.id == identifier,
                    Run.status == RunStatus.QUEUED.value,
                )
                .values(
                    status=RunStatus.PAUSED.value,
                    worker_id=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    pause_requested=False,
                    pause_requested_at=None,
                    stop_reason="paused",
                    error_code=None,
                    error_message=None,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                return False
            self._set_task_status(
                session,
                run.task_id,
                TaskStatus.PAUSED,
                expected={TaskStatus.QUEUED.value},
            )
            self._append_event(
                session,
                run.task_id,
                run.id,
                "run_resume_dispatch_failed",
                {},
            )
            return True

    def cancel_task(self, task_id: UUID | str) -> bool:
        identifier = _uuid(task_id)
        now = _now()
        try:
            with self._sessions.begin() as session:
                task = session.get(Task, identifier)
                if task is None:
                    raise NotFoundError(f"task not found: {identifier}")
                if is_terminal(task.status):
                    return False
                run = session.scalar(
                    select(Run)
                    .where(
                        Run.task_id == identifier,
                        Run.status.in_(ACTIVE_RUN_STATUSES | {RunStatus.INTERRUPTED.value}),
                    )
                    .order_by(Run.attempt.desc())
                    .limit(1)
                )
                if run is not None:
                    result = session.execute(
                        update(Run)
                        .where(
                            Run.id == run.id,
                            Run.status == run.status,
                        )
                        .values(
                            status=RunStatus.CANCELLED.value,
                            finished_at=now,
                            stop_reason="cancelled",
                            worker_id=None,
                            lease_expires_at=None,
                            pause_requested=False,
                            pause_requested_at=None,
                        )
                        .execution_options(synchronize_session=False)
                    )
                    if result.rowcount != 1:
                        return False
                    self._append_event(
                        session,
                        identifier,
                        run.id,
                        "run_cancelled",
                        {"previous_status": run.status, "worker_id": run.worker_id},
                    )
                self._set_task_status(
                    session,
                    identifier,
                    TaskStatus.CANCELLED,
                    expected={task.status},
                )
                self._append_event(
                    session,
                    identifier,
                    run.id if run is not None else None,
                    "task_cancelled",
                    {},
                )
                return True
        except ConflictError:
            # The run update and run_cancelled event must roll back with the task update.
            return False

    # ----------------------------------------------------------------- events

    def append_event(
        self,
        task_id: UUID | str,
        event_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        run_id: UUID | str | None = None,
    ) -> int:
        with self._sessions.begin() as session:
            event = self._append_event(
                session,
                _uuid(task_id),
                _uuid(run_id) if run_id is not None else None,
                event_type,
                dict(payload or {}),
            )
            return event.id

    def list_trace_events(self, run_id: UUID | str) -> list[Event]:
        with self._sessions() as session:
            statement = (
                select(Event)
                .where(
                    Event.run_id == _uuid(run_id),
                    Event.dedup_key.is_not(None),
                )
                .order_by(Event.id)
            )
            return list(session.scalars(statement))

    def append_trace_event(
        self,
        run_id: UUID | str,
        *,
        trace_seq: int,
        event: str,
        payload: Mapping[str, Any],
    ) -> int | None:
        """Project one trace event into ``events`` at most once per sequence."""

        if trace_seq < 1:
            raise StorageError("trace_seq must be positive", code="invalid_trace_seq")
        identifier = _uuid(run_id)
        dedup_key = f"trace:{trace_seq}"
        payload_dict = dict(payload)
        payload_dict["trace_seq"] = trace_seq
        try:
            with self._sessions.begin() as session:
                run = session.get(Run, identifier)
                if run is None:
                    raise NotFoundError(f"run not found: {identifier}")
                existing = session.scalar(
                    select(Event.id).where(
                        Event.run_id == identifier,
                        Event.dedup_key == dedup_key,
                    )
                )
                if existing is not None:
                    return existing
                event_row = Event(
                    task_id=run.task_id,
                    run_id=identifier,
                    type=event,
                    payload=payload_dict,
                    dedup_key=dedup_key,
                )
                session.add(event_row)
                session.flush()
                return event_row.id
        except IntegrityError:
            with self._sessions() as session:
                existing = session.scalar(
                    select(Event.id).where(
                        Event.run_id == identifier,
                        Event.dedup_key == dedup_key,
                    )
                )
            if existing is None:
                raise
            return existing

    def list_events(
        self,
        *,
        task_id: UUID | str | None = None,
        run_id: UUID | str | None = None,
        after_id: int = 0,
        limit: int = 200,
    ) -> list[Event]:
        with self._sessions() as session:
            statement = select(Event)
            if task_id is not None:
                statement = statement.where(Event.task_id == _uuid(task_id))
            if run_id is not None:
                statement = statement.where(Event.run_id == _uuid(run_id))
            if after_id > 0:
                statement = statement.where(Event.id > after_id)
            statement = statement.order_by(Event.id).limit(max(1, min(limit, 1000)))
            return list(session.scalars(statement))

    def aggregate_run_usage(self, run_id: UUID | str) -> dict[str, int]:
        """Aggregate live usage counters per run directly in SQL."""

        identifier = _uuid(run_id)
        model = Event.type == "model_response"
        payload = Event.payload
        model_calls = case((model, 1), else_=0)
        tool_calls = case((Event.type == "tool_call", 1), else_=0)
        prompt_tokens = case(
            (model, payload["usage"]["prompt_tokens"].as_integer()),
            else_=0,
        )
        completion_tokens = case(
            (model, payload["usage"]["completion_tokens"].as_integer()),
            else_=0,
        )
        total_tokens = case(
            (model, payload["usage"]["total_tokens"].as_integer()),
            else_=0,
        )
        with self._sessions() as session:
            row = session.execute(
                select(
                    func.coalesce(func.sum(model_calls), 0),
                    func.coalesce(func.sum(tool_calls), 0),
                    func.coalesce(func.sum(prompt_tokens), 0),
                    func.coalesce(func.sum(completion_tokens), 0),
                    func.coalesce(func.sum(total_tokens), 0),
                ).where(
                    Event.run_id == identifier,
                    Event.type.in_(("model_response", "tool_call")),
                )
            ).one()
        return {
            "model_calls": int(row[0] or 0),
            "tool_calls": int(row[1] or 0),
            "prompt_tokens": int(row[2] or 0),
            "completion_tokens": int(row[3] or 0),
            "total_tokens": int(row[4] or 0),
        }

    def list_recent_events(
        self,
        *,
        task_id: UUID | str | None = None,
        run_id: UUID | str | None = None,
        limit: int = 30,
    ) -> list[Event]:
        """Return the newest events in ascending id order."""
        bounded = max(1, min(limit, 1000))
        with self._sessions() as session:
            statement = select(Event)
            if task_id is not None:
                statement = statement.where(Event.task_id == _uuid(task_id))
            if run_id is not None:
                statement = statement.where(Event.run_id == _uuid(run_id))
            statement = statement.order_by(Event.id.desc()).limit(bounded)
            rows = list(session.scalars(statement))
        rows.reverse()
        return rows

    # -------------------------------------------------------------- artifacts

    def record_artifact(
        self,
        run_id: UUID | str,
        *,
        kind: str,
        relative_path: str,
        sha256: str,
        byte_count: int,
    ) -> Artifact:
        identifier = _uuid(run_id)
        try:
            with self._sessions.begin() as session:
                run = session.get(Run, identifier)
                if run is None:
                    raise NotFoundError(f"run not found: {identifier}")
                artifact = Artifact(
                    run_id=identifier,
                    kind=kind,
                    relative_path=relative_path,
                    sha256=sha256,
                    byte_count=byte_count,
                )
                session.add(artifact)
                session.flush()
                self._append_event(
                    session,
                    run.task_id,
                    identifier,
                    "artifact_recorded",
                    {"kind": kind, "path": relative_path, "sha256": sha256},
                )
                return artifact
        except IntegrityError as error:
            raise ConflictError(
                "artifact already recorded for this run, kind and path",
                code="artifact_exists",
            ) from error

    @staticmethod
    def _artifact_file_metadata(path: Path, root: Path) -> tuple[str, str, int]:
        resolved_root = root.expanduser().resolve()
        resolved_path = path.expanduser().resolve()
        if not resolved_path.is_relative_to(resolved_root):
            raise StorageError(
                "artifact path must stay inside the task root",
                code="artifact_path_escape",
            )
        try:
            payload = resolved_path.read_bytes()
        except OSError as error:
            raise StorageError(
                f"could not read artifact {resolved_path}: {error}",
                code="artifact_read_error",
            ) from error
        return (
            resolved_path.relative_to(resolved_root).as_posix(),
            hashlib.sha256(payload).hexdigest(),
            len(payload),
        )

    def record_artifact_file(
        self,
        run_id: UUID | str,
        *,
        kind: str,
        path: Path,
        root: Path,
    ) -> Artifact:
        relative_path, sha256, byte_count = self._artifact_file_metadata(path, root)
        return self.record_artifact(
            run_id,
            kind=kind,
            relative_path=relative_path,
            sha256=sha256,
            byte_count=byte_count,
        )

    def upsert_artifact_file(
        self,
        run_id: UUID | str,
        *,
        kind: str,
        path: Path,
        root: Path,
    ) -> Artifact:
        identifier = _uuid(run_id)
        relative_path, sha256, byte_count = self._artifact_file_metadata(path, root)
        with self._sessions.begin() as session:
            run = session.get(Run, identifier)
            if run is None:
                raise NotFoundError(f"run not found: {identifier}")
            artifact = session.scalar(
                select(Artifact).where(
                    Artifact.run_id == identifier,
                    Artifact.kind == kind,
                    Artifact.relative_path == relative_path,
                )
            )
            if artifact is None:
                artifact = Artifact(
                    run_id=identifier,
                    kind=kind,
                    relative_path=relative_path,
                    sha256=sha256,
                    byte_count=byte_count,
                )
                session.add(artifact)
                event_type = "artifact_recorded"
            else:
                artifact.sha256 = sha256
                artifact.byte_count = byte_count
                artifact.created_at = _now()
                event_type = "artifact_updated"
            session.flush()
            self._append_event(
                session,
                run.task_id,
                identifier,
                event_type,
                {"kind": kind, "path": relative_path, "sha256": sha256},
            )
            return artifact

    def list_artifacts(self, run_id: UUID | str) -> list[Artifact]:
        with self._sessions() as session:
            statement = (
                select(Artifact)
                .where(Artifact.run_id == _uuid(run_id))
                .order_by(Artifact.created_at, Artifact.id)
            )
            return list(session.scalars(statement))

    # --------------------------------------------------------------- helpers

    @staticmethod
    def _ensure_worker_owns_run(run: Run, *, worker_id: str, now: datetime) -> None:
        if run.worker_id != worker_id:
            raise ConflictError(
                f"run {run.id} is not owned by worker {worker_id}",
                code="run_not_owned",
            )
        lease = run.lease_expires_at
        if lease is None or _as_utc(lease) <= now:
            raise ConflictError(
                f"lease for run {run.id} has expired",
                code="lease_expired",
            )

    @staticmethod
    def _append_event(
        session: Session,
        task_id: UUID,
        run_id: UUID | None,
        event_type: str,
        payload: Mapping[str, Any] | None,
    ) -> Event:
        event = Event(
            task_id=task_id,
            run_id=run_id,
            type=event_type,
            payload=dict(payload or {}),
        )
        session.add(event)
        session.flush()
        return event

    @staticmethod
    def _set_task_status(
        session: Session,
        task_id: UUID,
        target: TaskStatus,
        *,
        expected: set[str] | frozenset[str],
    ) -> None:
        result = session.execute(
            update(Task)
            .where(
                Task.id == task_id,
                Task.status.in_(expected),
            )
            .values(status=target.value, updated_at=_now())
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise ConflictError(
                f"task {task_id} status changed concurrently",
                code="task_status_conflict",
            )
