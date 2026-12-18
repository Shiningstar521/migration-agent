"""Database-backed service for starting, confirming and resuming one Agent run."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import shutil
import stat
import subprocess
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from langgraph.types import Command

from migration_agent.agent.budget import AgentBudget, BudgetTracker
from migration_agent.agent.checkpointer import open_postgres_checkpointer
from migration_agent.agent.control import RunStopped, is_retryable_database_error
from migration_agent.agent.graph import AgentDependencies, build_graph, initial_state
from migration_agent.agent.lease import LeaseHeartbeat
from migration_agent.agent.model import ChatModel, DeepSeekChatModel, ModelError
from migration_agent.agent.model_settings import resolve_model_config
from migration_agent.agent.runner import (
    AgentRunConfig,
    _source_fingerprint,
    initial_messages,
    run_config_payload,
    save_result,
)
from migration_agent.agent.toolbox import Toolbox
from migration_agent.agent.trace import TraceRecorder
from migration_agent.agent.validation import (
    ValidationConfig,
    ValidationRunner,
    run_acceptance,
    validation_environment_issue,
)
from migration_agent.analysis import analyze_directory
from migration_agent.context import select_context
from migration_agent.scope import TaskScope
from migration_agent.storage import (
    ConflictError,
    InvalidTransitionError,
    RunStatus,
    TaskRepository,
    TaskStatus,
)
from migration_agent.timeutil import iso_utc
from migration_agent.tools import (
    capture_snapshot,
    create_task_workspace,
    generate_diff,
    load_snapshot,
    restore_checkpoint,
    save_snapshot,
)

logger = logging.getLogger(__name__)


class ServiceError(Exception):
    """A task-service request that cannot be completed."""

    code = "service_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or type(self).code


_OWNERSHIP_CONFLICT_CODES = frozenset({"run_not_owned", "lease_expired", "run_state_conflict"})


def _is_ownership_conflict(error: Exception) -> bool:
    if isinstance(error, ConflictError):
        return error.code in _OWNERSHIP_CONFLICT_CODES
    return isinstance(error, InvalidTransitionError)


def _json_write(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _json_read(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ServiceError(
            f"could not read {path}: {error}",
            code="invalid_artifact",
        ) from error
    if not isinstance(payload, dict):
        raise ServiceError(f"{path} is not a JSON object", code="invalid_artifact")
    return payload


class AgentService:
    """Synchronous service boundary used by the CLI, API adapter and workers."""

    def __init__(
        self,
        repository: TaskRepository,
        *,
        checkpointer_url: str | None = None,
        checkpointer_factory: Callable[[str | None], AbstractContextManager[Any]] | None = None,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
        lease_seconds: float = 3_600.0,
        heartbeat_interval_seconds: float | None = None,
        heartbeat_enabled: bool = True,
        recovery_max_attempts: int = 3,
        recovery_backoff_seconds: float = 30.0,
    ) -> None:
        self.repository = repository
        self.checkpointer_url = checkpointer_url
        self.checkpointer_factory = checkpointer_factory
        self.model = model
        self.validation_runner = validation_runner
        self.lease_seconds = lease_seconds
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.heartbeat_enabled = heartbeat_enabled
        self.recovery_max_attempts = recovery_max_attempts
        self.recovery_backoff_seconds = recovery_backoff_seconds

    def _open_checkpointer(self) -> AbstractContextManager[Any]:
        factory = self.checkpointer_factory or open_postgres_checkpointer
        return factory(self.checkpointer_url)

    def model_configured(self) -> bool:
        """Return whether a model is available for the next run or chat turn."""
        if self.model is not None:
            return True
        return resolve_model_config(self.repository).configured

    # ------------------------------------------------------------------ start

    def prepare_start(self, config: AgentRunConfig) -> dict[str, Any]:
        """Persist a task and its first queued run without executing the agent."""

        source = config.source.expanduser().resolve()
        workspace_root = config.workspace_root.expanduser().resolve()
        self._validate_workspace_root(source, workspace_root)
        issue = validation_environment_issue(
            config.validation_mode, config.image, config.target_project
        )
        if issue is not None:
            raise ServiceError(issue, code="validation_environment_unavailable")
        task = self.repository.create_task(
            source_path=str(source),
            acceptance_path=str(config.acceptance.expanduser().resolve()),
            workspace_root=str(workspace_root),
            source_commit=config.source_commit,
            target_project=(
                str(config.target_project.expanduser().resolve())
                if config.target_project is not None
                else None
            ),
            validation_mode=config.validation_mode,
            image=config.image,
            scope_include=config.scope_include,
            scope_exclude=config.scope_exclude,
            core_files=config.core_files,
            budget=dataclasses.asdict(config.budget),
            run_config=run_config_payload(config),
        )
        try:
            planned_repository = workspace_root / str(task.id) / "repo"
            run = self.repository.create_run(
                task.id,
                workspace_path=str(planned_repository),
                source_commit=config.source_commit,
                start_checkpoint=None,
            )
        except Exception:
            self._cancel_if_open(task.id)
            raise
        return {
            "task_id": str(task.id),
            "run_id": str(run.id),
            "thread_id": run.thread_id,
            "status": run.status,
            "workspace_path": run.workspace_path,
        }

    def start_draft(self, task_id) -> dict[str, Any]:
        """Validate and create the first run for an editable draft task."""
        task = self.repository.get_task(task_id)
        if task.status != TaskStatus.PENDING.value or not self.repository.is_editable_draft(
            task.id
        ):
            raise ServiceError("task has already started", code="task_already_started")
        config = self._config_from_task(task)
        source = config.source.expanduser().resolve()
        acceptance = config.acceptance.expanduser().resolve()
        if not source.is_dir():
            raise ValueError(f"source directory does not exist: {source}")
        if not acceptance.is_file():
            raise ValueError(f"acceptance contract does not exist: {acceptance}")
        if not self.model_configured():
            raise ServiceError("model is not configured", code="model_not_configured")
        workspace_root = config.workspace_root.expanduser().resolve()
        self._validate_workspace_root(source, workspace_root)
        issue = validation_environment_issue(
            config.validation_mode, config.image, config.target_project
        )
        if issue is not None:
            raise ServiceError(issue, code="validation_environment_unavailable")
        planned_repository = workspace_root / str(task.id) / "repo"
        run = self.repository.create_run(
            task.id,
            workspace_path=str(planned_repository),
            source_commit=task.source_commit,
            start_checkpoint=None,
        )
        return {
            "task_id": str(task.id),
            "run_id": str(run.id),
            "thread_id": run.thread_id,
            "status": run.status,
            "workspace_path": run.workspace_path,
        }

    def execute_start(
        self,
        run_id,
        *,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        """Claim a queued run, create/reuse its workspace, and execute to confirmation/finish."""

        run = self.repository.get_run(run_id)
        if run.status != RunStatus.QUEUED.value:
            return self._not_claimed(run)
        claimed = self.repository.claim_run(
            run.id,
            worker_id=self._worker_id(),
            lease_seconds=self.lease_seconds,
        )
        if claimed is None:
            return self._not_claimed(self.repository.get_run(run.id))
        guard = self._start_heartbeat(claimed)
        try:
            return self._execute_claimed_start(
                claimed,
                model=model,
                validation_runner=validation_runner,
                guard=guard,
            )
        finally:
            self._stop_heartbeat(guard)

    def _execute_claimed_start(
        self,
        claimed,
        *,
        model: ChatModel | None,
        validation_runner: ValidationRunner | None,
        guard: LeaseHeartbeat | None,
    ) -> dict[str, Any]:
        workspace_path = Path(claimed.workspace_path)
        task_directory = workspace_path.parent
        artifacts_dir = task_directory / "artifacts"
        task = None
        source = workspace_path
        trace = TraceRecorder()
        budget = BudgetTracker(AgentBudget())
        config: AgentRunConfig | None = None
        try:
            task = self.repository.get_task(claimed.task_id)
            from migration_agent.api.security import validate_allowed_task

            validate_allowed_task(task)
            source = Path(task.source_path)
            trace = self._trace_for_run(claimed, artifacts_dir)
            config = self._config_from_task(task)
            budget = self._restore_budget(config, claimed, trace)
            repository = self._ensure_workspace(claimed, task, config)
            recovered = any(
                event.get("event") in {"run_start", "run_recovered"} for event in trace.events
            )
            if recovered:
                trace.record(
                    "run_recovered",
                    run_id=str(claimed.id),
                    thread_id=claimed.thread_id,
                    start_checkpoint=claimed.start_checkpoint,
                    mode="start",
                )
            else:
                trace.record(
                    "run_start",
                    run_id=str(claimed.id),
                    thread_id=claimed.thread_id,
                    start_checkpoint=claimed.start_checkpoint,
                )
            return self._start_in_workspace(
                task,
                claimed,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                trace,
                budget,
                model=model,
                validation_runner=validation_runner,
                guard=guard,
            )
        except RunStopped as stopped:
            return self._stopped_result(
                task,
                claimed,
                config,
                source,
                task_directory,
                workspace_path,
                artifacts_dir,
                None,
                trace,
                budget,
                stopped.reason,
                guard=guard,
                detail=stopped.detail,
            )
        except Exception as error:
            return self._handle_claimed_error(
                claimed,
                error,
                config=config,
                source=source,
                task_directory=task_directory,
                repository=workspace_path,
                artifacts_dir=artifacts_dir,
                trace=trace,
                budget=budget,
            )

    def _ensure_workspace(self, run, task, config: AgentRunConfig) -> Path:
        workspace_path = Path(run.workspace_path)
        task_directory = workspace_path.parent
        workspace_root = config.workspace_root.expanduser().resolve()
        expected = workspace_root / str(task.id) / "repo"
        if workspace_path.expanduser().resolve() != expected:
            raise ServiceError(
                "workspace path does not match the persisted run",
                code="workspace_error",
            )
        if run.start_checkpoint:
            if (
                not workspace_path.is_dir()
                or not (workspace_path / ".git").exists()
                or not (task_directory / "task.json").is_file()
            ):
                raise ServiceError(
                    "workspace for the recorded start checkpoint is missing",
                    code="workspace_error",
                )
            checkpoint_ok, _detail = self._check_start_checkpoint(
                workspace_path,
                run.start_checkpoint,
            )
            if not checkpoint_ok:
                raise ServiceError(
                    "workspace does not contain the recorded start checkpoint",
                    code="workspace_error",
                )
            return workspace_path
        if task_directory.exists():
            self._remove_tree(task_directory)
        scope = (
            TaskScope(config.scope_include, config.scope_exclude)
            if config.scope_include or config.scope_exclude
            else None
        )
        created = create_task_workspace(
            Path(task.source_path),
            config.workspace_root,
            scope=scope,
            source_commit=config.source_commit,
            core_files=config.core_files,
            task_id=str(task.id),
        )
        if not created.ok or created.data is None:
            raise ServiceError(
                f"workspace creation failed: {created.error}",
                code="workspace_error",
            )
        repository_path = Path(str(created.data["repository"]))
        created_task_directory = Path(str(created.data["task_directory"]))
        if (
            repository_path.expanduser().resolve() != workspace_path.expanduser().resolve()
            or created_task_directory.expanduser().resolve()
            != task_directory.expanduser().resolve()
        ):
            raise ServiceError(
                "workspace path does not match the persisted run",
                code="workspace_error",
            )
        checkpoint = str(created.data.get("initial_checkpoint") or "")
        if not checkpoint:
            raise ServiceError(
                "workspace creation returned no initial checkpoint",
                code="workspace_error",
            )
        run = self.repository.set_run_start_checkpoint(
            run.id,
            checkpoint=checkpoint,
            worker_id=run.worker_id,
        )
        return repository_path

    def start(
        self,
        config: AgentRunConfig,
        *,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        """Compatibility wrapper that persists and executes a start in this process."""

        prepared = self.prepare_start(config)
        return self.execute_start(
            prepared["run_id"],
            model=model,
            validation_runner=validation_runner,
        )

    def _start_in_workspace(
        self,
        task,
        run,
        config: AgentRunConfig,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        trace: TraceRecorder,
        budget: BudgetTracker,
        *,
        model: ChatModel | None,
        validation_runner: ValidationRunner | None,
        guard: LeaseHeartbeat | None,
    ) -> dict[str, Any]:
        scope = (
            TaskScope(config.scope_include, config.scope_exclude)
            if config.scope_include or config.scope_exclude
            else None
        )
        report = analyze_directory(repository)
        bundle = select_context(
            repository,
            report,
            max_files=config.max_context_files,
            max_bytes=config.max_context_bytes,
            scope=scope,
            core_files=config.core_files,
        )
        _json_write(artifacts_dir / "analysis.json", report.to_dict())
        _json_write(artifacts_dir / "context.json", bundle.to_dict())

        snapshot_path = artifacts_dir / "initial-snapshot.json"
        if snapshot_path.is_file():
            snapshot = load_snapshot(snapshot_path)
        else:
            snapshot = capture_snapshot(repository)
            save_snapshot(snapshot_path, snapshot)
        source_fingerprint_path = artifacts_dir / "source-fingerprint.json"
        if not source_fingerprint_path.is_file():
            _json_write(
                source_fingerprint_path,
                self._source_fingerprint_payload(source),
            )

        deps = self._dependencies(
            config,
            repository,
            artifacts_dir,
            snapshot,
            budget,
            trace,
            model=model,
            validation_runner=validation_runner,
            stop_check=self._stop_check(run, guard),
        )
        graph_config = {"configurable": {"thread_id": run.thread_id}}
        with self._open_checkpointer() as saver:
            graph = build_graph(deps, checkpointer=saver)
            state = graph.get_state(graph_config)
            has_checkpoint = bool(
                ((state.config or {}).get("configurable") or {}).get("checkpoint_id")
            )
            if has_checkpoint:
                values = dict(state.values) if isinstance(state.values, dict) else {}
                expected = str(values.get("workspace_checkpoint") or run.start_checkpoint or "")
                if expected and self._align_workspace_to_checkpoint(repository, expected):
                    trace.record("workspace_restored", checkpoint=expected)
                interrupts = tuple(getattr(state, "interrupts", ()) or ())
                next_nodes = tuple(state.next or ())
                if interrupts and next_nodes == ("confirm",):
                    final = {**values, "__interrupt__": list(interrupts)}
                elif self._graph_has_pending_work(state):
                    final = graph.invoke(None, graph_config)
                else:
                    final = values
            else:
                final = graph.invoke(
                    initial_state(initial_messages(report, bundle, repository, scope)),
                    graph_config,
                )
        return self._finalize(
            task,
            run,
            config,
            source,
            task_directory,
            repository,
            artifacts_dir,
            snapshot,
            trace,
            budget,
            final,
            source_fingerprint_path,
            resume=False,
            worker_id=run.worker_id,
        )

    # -------------------------------------------------------------- confirm/resume

    def request_confirmation(self, run_id, *, approved: bool) -> dict[str, Any]:
        """Record approval/rejection; approval leaves the run queued for a worker."""

        run = self.repository.get_run(run_id)
        if run.status != RunStatus.AWAITING_CONFIRMATION.value:
            raise ServiceError(
                f"run {run.id} is {run.status}, expected awaiting_confirmation",
                code="run_not_awaiting_confirmation",
            )
        if approved:
            if not self.model_configured():
                raise ServiceError("model is not configured", code="model_not_configured")
            preflight = self.preflight_resume(run.id)
            self._require_preflight(preflight, "confirm")
            self._apply_preflight_repairs(run.id, preflight)
        updated = self.repository.record_confirmation(run.id, approved=approved)
        if not approved:
            return self._rejected_result(updated)
        return {
            "run_id": str(updated.id),
            "task_id": str(updated.task_id),
            "thread_id": updated.thread_id,
            "status": updated.status,
        }

    def request_resume(
        self,
        run_id,
        *,
        budget_increments: Mapping[str, int | float] | None = None,
    ) -> dict[str, Any]:
        """Validate and requeue a queued or interrupted run for a worker.

        The caller dispatches the returned ``enqueued`` action (``start`` or
        ``resume``) and the worker claims the queued run through the normal
        CAS path.  Terminal, running and awaiting-confirmation runs are
        rejected; interrupted runs follow the same recovery decision as
        :meth:`recover_interrupted_runs`.
        """

        run = self.repository.get_run(run_id)
        if budget_increments is not None and (
            run.status != RunStatus.PAUSED.value
            or not str(run.stop_reason or "").startswith("budget_topup")
        ):
            raise ServiceError(
                f"run {run.id} is not paused for a budget topup",
                code="run_not_budget_paused",
            )
        if run.status == RunStatus.QUEUED.value:
            if run.confirmation == "approved":
                if not self.model_configured():
                    raise ServiceError("model is not configured", code="model_not_configured")
                if not run.start_checkpoint:
                    raise ServiceError(
                        f"run {run.id} is approved but has no start checkpoint",
                        code="preflight_failed",
                    )
                preflight = self.preflight_resume(run.id)
                self._require_preflight(preflight, "resume")
                self._apply_preflight_repairs(run.id, preflight)
                action = "resume"
            else:
                action = "start"
        elif run.status == RunStatus.PAUSED.value:
            preflight = self.preflight_resume(run.id)
            action = preflight.get("required_action")
            if action not in {"start", "resume"} or not preflight.get("resumable"):
                detail = next(
                    (
                        check.get("detail")
                        for check in preflight.get("checks", [])
                        if check.get("name") == "paused_recoverable"
                    ),
                    None,
                )
                raise ServiceError(
                    f"run {run.id} cannot be resumed from paused state: "
                    f"{preflight.get('errors', []) or action} ({detail})",
                    code="preflight_failed",
                )
            if not self.model_configured():
                raise ServiceError("model is not configured", code="model_not_configured")
            self._require_preflight(preflight, action)
            self._apply_preflight_repairs(run.id, preflight)
            run = self.repository.requeue_paused(
                run.id,
                action=action,
                budget_increments=budget_increments,
            )
        elif run.status == RunStatus.INTERRUPTED.value:
            attempts = run.recovery_attempts or 0
            if attempts >= self.recovery_max_attempts:
                raise ServiceError(
                    f"run {run.id} exhausted recovery attempts",
                    code="recovery_exhausted",
                )
            decision = self._recovery_decision(run)
            if decision is None:
                raise ServiceError(
                    f"run {run.id} recovery state cannot be inspected",
                    code="preflight_failed",
                )
            if decision == "failed":
                self.repository.fail_interrupted_run(
                    run.id,
                    stop_reason="recovery_unavailable",
                    error_message="workspace or graph state cannot be recovered",
                )
                raise ServiceError(
                    f"run {run.id} workspace or graph state cannot be recovered",
                    code="recovery_unavailable",
                )
            run = self.repository.requeue_run(
                run.id,
                recovery_backoff_seconds=0.0,
                clear_pause_request=True,
            )
            action = decision
        else:
            raise ServiceError(
                f"run {run.id} is {run.status}; only queued, interrupted or paused runs can be resumed",
                code="run_not_resumable",
            )
        return {
            "run_id": str(run.id),
            "task_id": str(run.task_id),
            "thread_id": run.thread_id,
            "status": run.status,
            "enqueued": action,
        }

    def confirm(
        self,
        run_id,
        *,
        approved: bool,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        """Compatibility wrapper that records confirmation and resumes inline."""

        outcome = self.request_confirmation(run_id, approved=approved)
        if not approved:
            return outcome
        return self.resume(
            outcome["run_id"],
            model=model,
            validation_runner=validation_runner,
        )

    def resume(
        self,
        run_id,
        *,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        run = self.repository.get_run(run_id)
        if run.status != RunStatus.QUEUED.value:
            raise ServiceError(
                f"run {run.id} is {run.status}, expected queued",
                code="run_not_queued",
            )
        preflight = self.preflight_resume(run.id)
        self._require_preflight(preflight, "resume")
        self._apply_preflight_repairs(run.id, preflight)
        claimed = self.repository.claim_run(
            run.id,
            worker_id=self._worker_id(),
            lease_seconds=self.lease_seconds,
        )
        if claimed is None:
            raise ServiceError(f"run {run.id} could not be claimed", code="run_not_claimable")
        guard = self._start_heartbeat(claimed)
        try:
            return self._execute_claimed_resume(
                claimed,
                model=model,
                validation_runner=validation_runner,
                guard=guard,
            )
        finally:
            self._stop_heartbeat(guard)

    def _execute_claimed_resume(
        self,
        claimed,
        *,
        model: ChatModel | None,
        validation_runner: ValidationRunner | None,
        guard: LeaseHeartbeat | None,
    ) -> dict[str, Any]:
        repository = Path(claimed.workspace_path)
        task_directory = repository.parent
        artifacts_dir = task_directory / "artifacts"
        task = None
        source = repository
        trace = TraceRecorder()
        budget = BudgetTracker(AgentBudget())
        config: AgentRunConfig | None = None
        snapshot = None
        try:
            task = self.repository.get_task(claimed.task_id)
            from migration_agent.api.security import validate_allowed_task

            validate_allowed_task(task)
            if claimed.confirmation != "approved" or claimed.confirmed_at is None:
                raise ServiceError(
                    "run is not approved for resume",
                    code="confirmation_required",
                )
            source = Path(task.source_path)
            trace = self._trace_for_run(claimed, artifacts_dir)
            config = self._config_from_task(task)
            snapshot = load_snapshot(artifacts_dir / "initial-snapshot.json")
            budget = self._restore_budget(config, claimed, trace)
            deps = self._dependencies(
                config,
                repository,
                artifacts_dir,
                snapshot,
                budget,
                trace,
                model=model,
                validation_runner=validation_runner,
                stop_check=self._stop_check(claimed, guard),
            )
            graph_config = {"configurable": {"thread_id": claimed.thread_id}}
            with self._open_checkpointer() as saver:
                graph = build_graph(deps, checkpointer=saver)
                state = graph.get_state(graph_config)
                has_checkpoint = bool(
                    ((state.config or {}).get("configurable") or {}).get("checkpoint_id")
                )
                if not has_checkpoint:
                    raise ServiceError(
                        "graph checkpoint is missing for resume",
                        code="preflight_failed",
                    )
                values = dict(state.values) if isinstance(state.values, dict) else {}
                expected = str(values.get("workspace_checkpoint") or claimed.start_checkpoint or "")
                if expected and self._align_workspace_to_checkpoint(repository, expected):
                    trace.record("workspace_restored", checkpoint=expected)
                interrupts = tuple(getattr(state, "interrupts", ()) or ())
                next_nodes = tuple(state.next or ())
                if interrupts and next_nodes == ("confirm",):
                    final = graph.invoke(
                        Command(resume={"approved": True}),
                        graph_config,
                    )
                elif interrupts and next_nodes == ("resume_model",):
                    final = graph.invoke(Command(resume=True), graph_config)
                elif self._graph_has_pending_work(state):
                    final = graph.invoke(None, graph_config)
                else:
                    final = values
            if final.get("status") == "model_unavailable":
                raise RunStopped("model_unavailable")
            return self._finalize(
                task,
                claimed,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                snapshot,
                trace,
                budget,
                final,
                artifacts_dir / "source-fingerprint.json",
                resume=True,
                worker_id=claimed.worker_id,
            )
        except RunStopped as stopped:
            return self._stopped_result(
                task,
                claimed,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                snapshot,
                trace,
                budget,
                stopped.reason,
                guard=guard,
                detail=stopped.detail,
            )
        except Exception as error:
            return self._handle_claimed_error(
                claimed,
                error,
                config=config,
                source=source,
                task_directory=task_directory,
                repository=repository,
                artifacts_dir=artifacts_dir,
                trace=trace,
                budget=budget,
            )

    def execute_resume(
        self,
        run_id,
        *,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        """Claim and resume a queued run; duplicate deliveries are no-ops."""

        run = self.repository.get_run(run_id)
        if run.status != RunStatus.QUEUED.value:
            return self._not_claimed(run)
        try:
            return self.resume(
                run.id,
                model=model,
                validation_runner=validation_runner,
            )
        except ServiceError as error:
            if error.code in {"run_not_queued", "run_not_claimable"}:
                return self._not_claimed(self.repository.get_run(run.id))
            if error.code == "preflight_failed":
                claimed = self.repository.claim_run(
                    run.id,
                    worker_id=self._worker_id(),
                    lease_seconds=self.lease_seconds,
                )
                if claimed is None:
                    return self._not_claimed(self.repository.get_run(run.id))
                failed = self.repository.finish_run(
                    claimed.id,
                    RunStatus.FAILED,
                    stop_reason="preflight_failed",
                    error_code="preflight_failed",
                    error_message=str(error),
                    worker_id=claimed.worker_id,
                )
                return {
                    "run_id": str(failed.id),
                    "task_id": str(failed.task_id),
                    "thread_id": failed.thread_id,
                    "status": failed.status,
                    "claimed": True,
                    "stop_reason": failed.stop_reason,
                }
            raise

    def _start_heartbeat(self, run) -> LeaseHeartbeat | None:
        if not self.heartbeat_enabled:
            return None
        guard = LeaseHeartbeat(
            self.repository,
            str(run.id),
            run.worker_id,
            lease_seconds=self.lease_seconds,
            interval_seconds=self.heartbeat_interval_seconds,
        )
        guard.start()
        return guard

    @staticmethod
    def _stop_heartbeat(guard: LeaseHeartbeat | None) -> None:
        if guard is not None:
            guard.stop()

    def _stop_check(self, run, guard: LeaseHeartbeat | None) -> Callable[[], str | None]:
        def check() -> str | None:
            if guard is not None and guard.lost:
                return "lease_lost"
            current = self.repository.get_run(run.id)
            if current.status == RunStatus.CANCELLED.value:
                return "cancelled"
            if (
                current.pause_requested
                and current.status == RunStatus.RUNNING.value
                and current.worker_id == run.worker_id
            ):
                return "paused"
            if current.status != RunStatus.RUNNING.value or current.worker_id != run.worker_id:
                return "lease_lost"
            return None

        return check

    def _trace_for_run(self, run, artifacts_dir: Path) -> TraceRecorder:
        trace_path = artifacts_dir / "agent-trace.json"
        try:
            trace = TraceRecorder.load(trace_path) if trace_path.is_file() else TraceRecorder()
        except ValueError:
            logger.warning("could not load existing trace for run %s", run.id)
            trace = TraceRecorder()
        run_id = str(run.id)

        def sink(seq: int, event: str, payload: dict[str, Any]) -> None:
            try:
                self.repository.append_trace_event(
                    run_id,
                    trace_seq=seq,
                    event=event,
                    payload=payload,
                )
            except Exception:
                logger.exception(
                    "failed to project trace event %s for run %s",
                    event,
                    run_id,
                )

        projected_available = True
        try:
            projected = self.repository.list_trace_events(run.id)
        except Exception:
            projected = []
            projected_available = False
        merged: dict[int, dict[str, Any]] = {}
        trace_seqs: set[int] = set()
        for event in trace.events:
            seq = event.get("trace_seq")
            if isinstance(seq, int) and not isinstance(seq, bool) and seq > 0:
                merged[seq] = event
                trace_seqs.add(seq)
        projected_seqs: set[int] = set()
        for event in projected:
            payload = dict(event.payload or {})
            seq = payload.get("trace_seq")
            if isinstance(seq, int) and not isinstance(seq, bool) and seq > 0:
                merged.setdefault(seq, payload)
                projected_seqs.add(seq)
        if merged:
            trace.events = [merged[seq] for seq in sorted(merged)]
            trace.reserve_sequence(max(merged))
        if projected_available:
            # Backfill trace events whose earlier projection failed or was lost.
            for seq in sorted(trace_seqs - projected_seqs):
                entry = merged[seq]
                event_name = entry.get("event")
                if isinstance(event_name, str):
                    sink(seq, event_name, dict(entry))
        trace.set_sink(sink)
        return trace

    def _release_for_retry(self, run, error: Exception) -> None:
        reason = getattr(error, "code", None) or "infrastructure_error"
        try:
            released = self.repository.release_run(
                run.id,
                worker_id=run.worker_id,
                stop_reason=reason,
            )
        except Exception:
            logger.exception("failed to release run %s after infrastructure error", run.id)
            return
        if released is None:
            logger.warning("run %s was no longer owned when releasing after error", run.id)
        else:
            logger.warning(
                "released run %s back to queue after infrastructure error: %s",
                run.id,
                reason,
            )

    def _handle_claimed_error(
        self,
        run,
        error: Exception,
        *,
        config: AgentRunConfig | None,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        trace: TraceRecorder,
        budget: BudgetTracker,
    ) -> dict[str, Any]:
        if is_retryable_database_error(error):
            self._release_for_retry(run, error)
            raise
        if _is_ownership_conflict(error):
            logger.warning("worker lost ownership of run %s during execution", run.id)
            return self._lease_lost_result(run)
        return self._fail_run(
            run,
            config,
            source,
            task_directory,
            repository,
            artifacts_dir,
            trace,
            budget,
            error,
        )

    def _cancelled_for_worker(self, run) -> bool:
        """Confirm a cancellation belongs to this worker before writing artifacts."""

        worker_id = getattr(run, "worker_id", None)
        if worker_id is None:
            return True
        try:
            events = self.repository.list_recent_events(run_id=run.id, limit=100)
        except Exception:
            return False
        for event in reversed(events):
            if event.type == "run_cancelled":
                payload = event.payload or {}
                if "worker_id" not in payload:
                    return True
                return payload.get("worker_id") == worker_id
        return True

    def _lease_lost_result(self, run) -> dict[str, Any]:
        try:
            current = self.repository.get_run(run.id)
        except Exception:
            current = run
        return {
            "run_id": str(current.id),
            "task_id": str(current.task_id),
            "thread_id": current.thread_id,
            "status": current.status,
            "claimed": False,
            "stop_reason": "lease_lost",
        }

    def _run_owned_by(self, run, worker_id: str | None) -> bool | None:
        try:
            current = self.repository.get_run(run.id)
        except Exception:
            return None
        if worker_id is None:
            return current.status == RunStatus.RUNNING.value
        return current.status == RunStatus.RUNNING.value and current.worker_id == worker_id

    def _stopped_result(
        self,
        task,
        run,
        config: AgentRunConfig | None,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        snapshot,
        trace: TraceRecorder,
        budget: BudgetTracker,
        reason: str,
        *,
        guard: LeaseHeartbeat | None = None,
        detail: str | None = None,
    ) -> dict[str, Any]:
        if reason == "lease_lost":
            return self._lease_lost_result(run)
        pause_reason = reason
        if reason == "budget_topup" and detail:
            pause_reason = f"budget_topup:{detail}"
        try:
            current = self.repository.get_run(run.id)
        except Exception:
            current = run
        if pause_reason in {"paused", "model_unavailable"} or pause_reason.startswith(
            "budget_topup"
        ):
            if snapshot is None:
                snapshot_path = artifacts_dir / "initial-snapshot.json"
                if snapshot_path.is_file():
                    try:
                        snapshot = load_snapshot(snapshot_path)
                    except Exception:
                        snapshot = None
            changed_files: list[str] = []
            patch: str | None = None
            if snapshot is not None and repository.is_dir():
                diff_result = generate_diff(repository, snapshot)
                if diff_result.ok and diff_result.data is not None:
                    changed_files = list(diff_result.data.get("changed_files", []))
                    patch = str(diff_result.data.get("patch", "")) or None
            source_fingerprint_path = artifacts_dir / "source-fingerprint.json"
            source_unchanged = self._source_unchanged(source, source_fingerprint_path)
            usage = budget.snapshot()
            result_checkpoint = current.result_checkpoint
            try:
                graph_info, _graph_error = self._inspect_graph(current, task_directory)
                if graph_info:
                    result_checkpoint = (
                        graph_info.get("workspace_checkpoint") or current.result_checkpoint
                    )
            except Exception:
                logger.warning("could not inspect graph checkpoint while pausing run %s", run.id)
            self._stop_heartbeat(guard)
            if guard is not None and guard.lost:
                return self._lease_lost_result(run)
            paused_run = self.repository.mark_paused(
                current.id,
                worker_id=run.worker_id,
                usage=usage,
                source_unchanged=source_unchanged,
                result_checkpoint=result_checkpoint,
                stop_reason=pause_reason,
            )
            if paused_run is None:
                return self._lease_lost_result(run)
            final = {"status": "paused", "stop_reason": pause_reason}
            return self._write_summary(
                task,
                paused_run,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                snapshot,
                trace,
                budget,
                final,
                source_fingerprint_path,
                status_override="paused",
                stop_reason_override=pause_reason,
                precomputed_diff=(changed_files, patch),
                precomputed_source_unchanged=source_unchanged,
            )
        if snapshot is None:
            snapshot_path = artifacts_dir / "initial-snapshot.json"
            if snapshot_path.is_file():
                try:
                    snapshot = load_snapshot(snapshot_path)
                except Exception:
                    snapshot = None
        self._stop_heartbeat(guard)
        if (guard is not None and guard.lost) or not self._cancelled_for_worker(run):
            return self._lease_lost_result(run)
        changed_files: list[str] = []
        patch: str | None = None
        if snapshot is not None and repository.is_dir():
            diff_result = generate_diff(repository, snapshot)
            if diff_result.ok and diff_result.data is not None:
                changed_files = list(diff_result.data.get("changed_files", []))
                patch = str(diff_result.data.get("patch", "")) or None
        source_unchanged = self._source_unchanged(
            source,
            artifacts_dir / "source-fingerprint.json",
        )
        trace.record(
            "run_end",
            status="cancelled",
            stop_reason="cancelled",
            source_unchanged=source_unchanged,
            usage=budget.snapshot(),
        )
        final = {"status": "cancelled", "stop_reason": "cancelled"}
        summary = self._summary(
            task,
            current,
            config,
            source,
            task_directory,
            repository,
            final,
            patch,
            changed_files,
            budget.snapshot(),
            source_unchanged,
        )
        summary["status"] = "cancelled"
        summary["stop_reason"] = "cancelled"
        trace_path, result_path = save_result(artifacts_dir, trace, summary, patch)
        summary["trace"] = str(trace_path)
        summary["result"] = str(result_path)
        try:
            self._record_artifacts(current, task_directory, artifacts_dir, trace_path, result_path)
        except Exception:
            logger.exception("failed to record cancellation artifacts for run %s", run.id)
        return summary

    def _rejected_result(self, run) -> dict[str, Any]:
        task = self.repository.get_task(run.task_id)
        repository = Path(run.workspace_path)
        task_directory = repository.parent
        artifacts_dir = task_directory / "artifacts"
        trace_path = artifacts_dir / "agent-trace.json"
        trace = self._trace_for_run(run, artifacts_dir)
        trace.record("confirmation", approved=False)
        trace.record(
            "run_end",
            status="plan_rejected",
            stop_reason="plan_rejected",
            usage=run.usage or {},
        )
        summary = self._summary(
            task,
            run,
            config=None,
            source=Path(task.source_path),
            task_directory=task_directory,
            repository=repository,
            final={"status": "plan_rejected", "stop_reason": "plan_rejected"},
            patch=None,
            changed_files=[],
            usage=run.usage or {},
            source_unchanged=None,
        )
        trace_path, result_path = save_result(artifacts_dir, trace, summary, None)
        summary["trace"] = str(trace_path)
        summary["result"] = str(result_path)
        self._record_artifacts(run, task_directory, artifacts_dir, trace_path, result_path)
        return summary

    # ---------------------------------------------------------------- preflight

    def preflight_resume(self, run_id, *, check_graph: bool = True) -> dict[str, Any]:
        """Inspect DB, graph and workspace without changing any state."""

        run = self.repository.get_run(run_id)
        checks: list[dict[str, Any]] = []
        errors: list[str] = []
        repairs: list[str] = []

        def record(name: str, ok: bool, detail: Any) -> None:
            checks.append({"name": name, "ok": bool(ok), "detail": detail})
            if not ok:
                errors.append(name)

        terminal = run.status in {
            RunStatus.SUCCEEDED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELLED.value,
        }
        record("db_status", not terminal, {"status": run.status, "terminal": terminal})
        if terminal:
            return self._preflight_result(
                run,
                checks,
                errors,
                repairs,
                required_action="none",
                graph=None,
            )

        if run.status == RunStatus.RUNNING.value:
            lease = run.lease_expires_at
            if lease is not None and lease.tzinfo is None:
                lease = lease.replace(tzinfo=UTC)
            expired = lease is not None and lease < datetime.now(UTC)
            record(
                "lease",
                not expired,
                {
                    "expires_at": self._iso(run.lease_expires_at),
                    "expired": expired,
                },
            )
            required_action = "reconcile" if expired else "wait"
        elif run.status == RunStatus.AWAITING_CONFIRMATION.value:
            required_action = "confirm"
        elif run.status == RunStatus.QUEUED.value:
            required_action = "start" if not run.start_checkpoint else "resume"
        elif run.status == RunStatus.PAUSED.value:
            action, reason = self._pause_resume_decision(run)
            detail: dict[str, Any] = {"action": action}
            if reason:
                detail["reason"] = reason
            record("paused_recoverable", action is not None, detail)
            if action is None:
                return self._preflight_result(
                    run,
                    checks,
                    errors,
                    repairs,
                    required_action="none",
                    graph=None,
                )
            required_action = action
        elif run.status == RunStatus.INTERRUPTED.value:
            attempts = run.recovery_attempts or 0
            if attempts >= self.recovery_max_attempts:
                record(
                    "recovery_attempts",
                    False,
                    {"attempts": attempts, "max_attempts": self.recovery_max_attempts},
                )
                return self._preflight_result(
                    run,
                    checks,
                    errors,
                    repairs,
                    required_action="exhausted",
                    graph=None,
                )
            decision = self._recovery_decision(run)
            if decision is None:
                record(
                    "recovery",
                    False,
                    {"action": "failed", "reason": "graph_inspect_error"},
                )
                return self._preflight_result(
                    run,
                    checks,
                    errors,
                    repairs,
                    required_action="failed",
                    graph=None,
                )
            record("recovery", decision != "failed", {"action": decision})
            return self._preflight_result(
                run,
                checks,
                errors,
                repairs,
                required_action=decision,
                graph=None,
            )
        else:
            record("db_status_action", False, {"status": run.status})
            required_action = "none"

        if required_action == "start" and run.status != RunStatus.PAUSED.value:
            record(
                "start_pending",
                True,
                {"status": run.status, "start_checkpoint": run.start_checkpoint},
            )
            return self._preflight_result(
                run,
                checks,
                errors,
                repairs,
                required_action="start",
                graph=None,
            )

        workspace = Path(run.workspace_path).expanduser().resolve()
        task_directory = workspace.parent
        workspace_ok = (
            workspace.is_dir()
            and (workspace / ".git").exists()
            and (task_directory / "task.json").is_file()
        )
        record("workspace", workspace_ok, {"path": str(workspace)})

        snapshot_path = task_directory / "artifacts" / "initial-snapshot.json"
        source_path = task_directory / "artifacts" / "source-fingerprint.json"
        record("initial_snapshot", snapshot_path.is_file(), {"path": str(snapshot_path)})
        record(
            "source_fingerprint",
            source_path.is_file(),
            {"path": str(source_path)},
        )

        if run.start_checkpoint:
            start_ok, start_detail = self._check_start_checkpoint(
                workspace,
                run.start_checkpoint,
            )
        else:
            start_ok, start_detail = False, {"reason": "missing_start_checkpoint"}
        record("start_checkpoint", start_ok, start_detail)

        graph_info: dict[str, Any] | None = None
        skip_graph = run.status == RunStatus.PAUSED.value and required_action == "start"
        if check_graph and not skip_graph:
            graph_info, graph_error = self._inspect_graph(run, task_directory)
            if graph_error:
                record("graph", False, {"error": graph_error})
            else:
                assert graph_info is not None
                record(
                    "graph_thread",
                    graph_info["has_checkpoint"],
                    {
                        "thread_id": run.thread_id,
                        "next": graph_info["next"],
                    },
                )
                if required_action == "confirm":
                    record(
                        "graph_interrupt",
                        graph_info["next"] == ["confirm"] and graph_info["interrupts"] > 0,
                        {
                            "next": graph_info["next"],
                            "interrupts": graph_info["interrupts"],
                        },
                    )
                elif required_action == "resume":
                    record(
                        "graph_resume",
                        graph_info["has_checkpoint"],
                        {
                            "next": graph_info["next"],
                            "interrupts": graph_info["interrupts"],
                        },
                    )
                if graph_info["has_checkpoint"]:
                    plan_ok, plan_detail, repair = self._check_plan(
                        run.plan,
                        graph_info.get("plan"),
                    )
                    record("plan", plan_ok, plan_detail)
                    if repair:
                        repairs.append(repair)
                else:
                    record("plan", False, {"reason": "graph_checkpoint_missing"})
        else:
            checks.append(
                {
                    "name": "graph_check",
                    "ok": True,
                    "detail": {"skipped": True},
                }
            )

        return self._preflight_result(
            run,
            checks,
            errors,
            repairs,
            required_action=required_action,
            graph=graph_info,
        )

    def reconcile_expired_leases(self) -> list[str]:
        """Mark expired active runs as interrupted and return their ids."""

        return [str(run_id) for run_id in self.repository.interrupt_expired_leases()]

    def recover_interrupted_runs(self, *, now: datetime | None = None) -> list[dict[str, str]]:
        """Interrupt expired leases, requeue recoverable runs and return dispatch actions.

        The caller (worker maintenance task or CLI) dispatches each returned
        ``start``/``resume`` action through the normal job dispatcher.  Runs
        that exceed the retry limit or whose workspace can no longer be
        recovered are marked failed.
        """

        reference = now or datetime.now(UTC)
        self.repository.interrupt_expired_leases(now=reference)
        actions: list[dict[str, str]] = []
        for run in self.repository.list_runs_by_status(RunStatus.INTERRUPTED):
            attempts = run.recovery_attempts or 0
            if attempts >= self.recovery_max_attempts:
                failed = self.repository.fail_interrupted_run(
                    run.id,
                    stop_reason="recovery_exhausted",
                    error_message=(f"recovery attempts exhausted after {attempts} attempts"),
                )
                if failed is not None:
                    actions.append({"run_id": str(run.id), "action": "failed"})
                continue
            not_before = run.recovery_not_before
            if not_before is not None:
                if not_before.tzinfo is None:
                    not_before = not_before.replace(tzinfo=UTC)
                if not_before > reference:
                    continue
            try:
                decision = self._recovery_decision(run)
            except Exception:
                logger.exception("failed to inspect interrupted run %s", run.id)
                continue
            if decision is None:
                continue
            if decision == "failed":
                failed = self.repository.fail_interrupted_run(
                    run.id,
                    stop_reason="recovery_unavailable",
                    error_message="workspace or graph state cannot be recovered",
                )
                if failed is not None:
                    actions.append({"run_id": str(run.id), "action": "failed"})
                continue
            try:
                requeued = self.repository.requeue_run(
                    run.id,
                    recovery_backoff_seconds=self.recovery_backoff_seconds,
                )
            except Exception:
                logger.exception("failed to requeue interrupted run %s", run.id)
                continue
            actions.append({"run_id": str(requeued.id), "action": decision})
        return actions

    def _recovery_decision(self, run) -> str | None:
        if not run.start_checkpoint:
            return "start"
        workspace = Path(run.workspace_path).expanduser().resolve()
        task_directory = workspace.parent
        artifacts_dir = task_directory / "artifacts"
        if (
            not workspace.is_dir()
            or not (workspace / ".git").exists()
            or not (task_directory / "task.json").is_file()
            or not (artifacts_dir / "initial-snapshot.json").is_file()
        ):
            return "failed"
        start_ok, _detail = self._check_start_checkpoint(workspace, run.start_checkpoint)
        if not start_ok:
            return "failed"
        graph_info, graph_error = self._inspect_graph(run, task_directory)
        if graph_error or graph_info is None:
            return None
        approved = run.confirmation == "approved"
        if not graph_info["has_checkpoint"]:
            return "failed" if approved else "start"
        if not approved:
            return "start"
        # Completed graphs, mid-execution checkpoints and pending confirmation
        # interrupts all resume through the resume worker entry.
        return "resume"

    def _pause_resume_decision(self, run) -> tuple[str | None, str | None]:
        """Decide how a paused run resumes without calling _recovery_decision."""
        if not run.start_checkpoint:
            return None, "start_checkpoint_missing"
        workspace = Path(run.workspace_path).expanduser().resolve()
        task_directory = workspace.parent
        artifacts_dir = task_directory / "artifacts"
        if not workspace.is_dir() or not (workspace / ".git").exists():
            return None, "workspace_missing"
        if not (task_directory / "task.json").is_file():
            return None, "task_json_missing"
        if not (artifacts_dir / "initial-snapshot.json").is_file():
            return None, "initial_snapshot_missing"
        if not (artifacts_dir / "source-fingerprint.json").is_file():
            return None, "source_fingerprint_missing"
        start_ok, _detail = self._check_start_checkpoint(workspace, run.start_checkpoint)
        if not start_ok:
            return None, "start_checkpoint_invalid"
        if run.confirmation != "approved":
            return "start", None
        graph_info, graph_error = self._inspect_graph(run, task_directory)
        if graph_error or graph_info is None:
            return None, "graph_inspect_error"
        if not graph_info["has_checkpoint"]:
            return None, "graph_checkpoint_missing"
        return "resume", None

    def _preflight_result(
        self,
        run,
        checks: list[dict[str, Any]],
        errors: list[str],
        repairs: list[str],
        *,
        required_action: str,
        graph: dict[str, Any] | None,
    ) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "run_id": str(run.id),
            "task_id": str(run.task_id),
            "status": run.status,
            "resumable": not errors
            and (
                required_action in {"confirm", "resume"}
                or (
                    required_action == "start"
                    and run.status in {RunStatus.PAUSED.value, RunStatus.INTERRUPTED.value}
                )
            ),
            "required_action": required_action,
            "checks": checks,
            "errors": errors,
            "repair_actions": repairs,
            "graph": graph,
        }

    def _inspect_graph(
        self,
        run,
        task_directory: Path,
    ) -> tuple[dict[str, Any] | None, str | None]:
        deps = AgentDependencies(
            model=cast(Any, _NoopModel()),
            toolbox=cast(Any, _NoopToolbox()),
            validate=_noop_validate,
            budget=BudgetTracker(AgentBudget()),
            trace=TraceRecorder(),
            artifacts_dir=task_directory / "artifacts",
        )
        try:
            with self._open_checkpointer() as saver:
                graph = build_graph(deps, checkpointer=saver)
                snapshot = graph.get_state({"configurable": {"thread_id": run.thread_id}})
        except Exception as error:
            return None, f"{type(error).__name__}: {error}"

        configurable = (snapshot.config or {}).get("configurable", {})
        values = snapshot.values if isinstance(snapshot.values, dict) else {}
        interrupts = tuple(getattr(snapshot, "interrupts", ()) or ())
        response_schema = getattr(interrupts[0], "response_schema", None) if interrupts else None
        return {
            "thread_id": run.thread_id,
            "has_checkpoint": bool(configurable.get("checkpoint_id")),
            "workspace_checkpoint": values.get("workspace_checkpoint"),
            "next": list(snapshot.next or ()),
            "interrupts": len(interrupts),
            "response_schema": response_schema,
            "plan": values.get("plan"),
        }, None

    @staticmethod
    def _graph_has_pending_work(state) -> bool:
        return bool(state.next) or bool(getattr(state, "tasks", ()) or ())

    @staticmethod
    def _align_workspace_to_checkpoint(workspace: Path, checkpoint: str) -> bool:
        """Restore the workspace when it is ahead of the graph checkpoint."""

        try:
            head = subprocess.run(
                ["git", "-C", str(workspace), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            status = subprocess.run(
                [
                    "git",
                    "-C",
                    str(workspace),
                    "status",
                    "--porcelain=v1",
                    "--untracked-files=all",
                    "--ignored=matching",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ServiceError(
                f"could not inspect workspace checkpoint state: {error}",
                code="workspace_error",
            ) from error
        if (
            head.returncode == 0
            and status.returncode == 0
            and head.stdout.strip() == checkpoint
            and not status.stdout.strip()
        ):
            return False
        restored = restore_checkpoint(workspace, checkpoint)
        if not restored.ok:
            detail = restored.error.message if restored.error is not None else "unknown error"
            raise ServiceError(
                f"workspace cannot be aligned to checkpoint {checkpoint}: {detail}",
                code="workspace_error",
            )
        logger.warning("restored workspace %s to checkpoint %s", workspace, checkpoint)
        return True

    @staticmethod
    def _check_start_checkpoint(
        workspace: Path,
        checkpoint: str,
    ) -> tuple[bool, dict[str, Any]]:
        if not workspace.is_dir() or not (workspace / ".git").exists():
            return False, {"reason": "workspace_missing"}
        try:
            result = subprocess.run(
                [
                    "git",
                    "-C",
                    str(workspace),
                    "merge-base",
                    "--is-ancestor",
                    checkpoint,
                    "HEAD",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return False, {"error": str(error)}
        return result.returncode == 0, {
            "returncode": result.returncode,
            "stderr": result.stderr[:200],
        }

    @staticmethod
    def _check_plan(
        db_plan: Any,
        graph_plan: Any,
    ) -> tuple[bool, dict[str, Any], str | None]:
        if db_plan is None and isinstance(graph_plan, dict):
            return True, {"repair": "backfill_plan"}, "backfill_plan"
        if db_plan is None and graph_plan is None:
            return False, {"reason": "plan_missing"}, None
        if isinstance(db_plan, dict) and isinstance(graph_plan, dict):
            if db_plan == graph_plan:
                return True, {"match": True}, None
            return False, {"reason": "plan_mismatch"}, None
        return False, {"reason": "plan_invalid"}, None

    @staticmethod
    def _require_preflight(preflight: Mapping[str, Any], action: str) -> None:
        if not preflight.get("resumable") or preflight.get("required_action") != action:
            raise ServiceError(
                f"preflight failed for {action}: {preflight.get('errors', [])}",
                code="preflight_failed",
            )

    def _apply_preflight_repairs(self, run_id, preflight: Mapping[str, Any]) -> None:
        if "backfill_plan" not in preflight.get("repair_actions", ()):
            return
        graph_info = preflight.get("graph")
        plan = graph_info.get("plan") if isinstance(graph_info, dict) else None
        if isinstance(plan, dict):
            self.repository.set_run_plan(run_id, plan=plan)

    # ------------------------------------------------------------------ status

    def _live_usage(self, run, events: list | None = None) -> dict[str, Any]:
        """Aggregate usage from projected events so running progress is current.

        ``run.usage`` is only persisted at terminal/pause transitions, while
        model_response/tool_call events are written after every call. Aggregating
        those events in SQL gives the frontend an up-to-date counter during
        execution without depending on how many recent events were loaded.
        """
        del events
        stored = dict(run.usage or {})
        limits = dict(stored.get("limits") or {})
        counts = self.repository.aggregate_run_usage(run.id)
        if counts["model_calls"] == 0:
            return stored
        # Keep the terminal snapshot when it is more advanced than projections.
        if int(stored.get("model_calls") or 0) > counts["model_calls"]:
            return stored
        return {
            **counts,
            "elapsed_seconds": stored.get("elapsed_seconds", 0.0),
            "limits": limits,
        }

    def status(
        self,
        run_id,
        *,
        include_preflight: bool = False,
    ) -> dict[str, Any]:
        run = self.repository.get_run(run_id)
        task = self.repository.get_task(run.task_id)
        events = self.repository.list_recent_events(run_id=run.id, limit=1_000)
        artifacts = self.repository.list_artifacts(run.id)
        usage = self._live_usage(run)
        payload = {
            "run": {
                "id": str(run.id),
                "task_id": str(run.task_id),
                "attempt": run.attempt,
                "status": run.status,
                "stop_reason": run.stop_reason,
                "thread_id": run.thread_id,
                "workspace_path": run.workspace_path,
                "start_checkpoint": run.start_checkpoint,
                "result_checkpoint": run.result_checkpoint,
                "plan": run.plan,
                "confirmation": run.confirmation,
                "confirmed_at": self._iso(run.confirmed_at),
                "usage": usage,
                "recovery_attempts": run.recovery_attempts,
                "recovery_not_before": self._iso(run.recovery_not_before),
                "pause_requested": bool(run.pause_requested),
                "source_unchanged": run.source_unchanged,
                "error_code": run.error_code,
                "error_message": run.error_message,
                "created_at": self._iso(run.created_at),
                "started_at": self._iso(run.started_at),
                "finished_at": self._iso(run.finished_at),
            },
            "task": {
                "id": str(task.id),
                "status": task.status,
                "source_path": task.source_path,
                "acceptance_path": task.acceptance_path,
            },
            "events": [
                {
                    "id": event.id,
                    "type": event.type,
                    "payload": event.payload,
                    "created_at": self._iso(event.created_at),
                }
                for event in events
            ],
            "artifacts": [
                {
                    "kind": artifact.kind,
                    "relative_path": artifact.relative_path,
                    "sha256": artifact.sha256,
                    "byte_count": artifact.byte_count,
                }
                for artifact in artifacts
            ],
        }
        if include_preflight:
            payload["preflight"] = self.preflight_resume(run_id)
        return payload

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _budget_snapshot_from_trace(events: list[dict[str, Any]]) -> dict[str, Any]:
        """Rebuild budget counters from trace events after an unclean stop."""
        model_calls = tool_calls = prompt = completion = total = 0
        for event in events:
            kind = event.get("event")
            if kind == "model_response":
                usage = event.get("usage")
                if isinstance(usage, dict):
                    model_calls += 1
                    prompt += int(usage.get("prompt_tokens") or 0)
                    completion += int(usage.get("completion_tokens") or 0)
                    total += int(usage.get("total_tokens") or 0)
            elif kind == "tool_call":
                tool_calls += 1
        return {
            "model_calls": model_calls,
            "tool_calls": tool_calls,
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": total,
            "elapsed_seconds": 0.0,
        }

    @classmethod
    def _restore_budget(cls, config: AgentRunConfig, run, trace: TraceRecorder) -> BudgetTracker:
        """Restore budget counters, deriving them from the trace after a crash."""
        snapshot = dict(run.usage or {})
        derived = cls._budget_snapshot_from_trace(trace.events)
        stored_models = int(snapshot.get("model_calls") or 0)
        stored_tools = int(snapshot.get("tool_calls") or 0)
        if derived["model_calls"] > stored_models or derived["tool_calls"] > stored_tools:
            stored_elapsed = float(snapshot.get("elapsed_seconds") or 0.0)
            snapshot = {
                **snapshot,
                **derived,
                "elapsed_seconds": stored_elapsed,
            }
        return BudgetTracker.from_snapshot(config.budget, snapshot)

    def _dependencies(
        self,
        config: AgentRunConfig,
        repository: Path,
        artifacts_dir: Path,
        snapshot,
        budget: BudgetTracker,
        trace: TraceRecorder,
        *,
        model: ChatModel | None,
        validation_runner: ValidationRunner | None,
        stop_check: Callable[[], str | None] | None = None,
    ) -> AgentDependencies:
        model_object = self._model(config, model)
        validation_config = self._validation_config(config)
        validate = self._validate(config, validation_runner)
        toolbox = Toolbox(
            repository=repository,
            validation=validation_config,
            artifacts_dir=artifacts_dir,
            snapshot=snapshot,
            trace=trace,
            validate=validate,
        )
        return AgentDependencies(
            model=model_object,
            toolbox=toolbox,
            validate=validate,
            budget=budget,
            trace=trace,
            artifacts_dir=artifacts_dir,
            stop_check=stop_check,
            allow_model_resume=True,
        )

    def _model(self, config: AgentRunConfig, model: ChatModel | None) -> ChatModel:
        if model is not None:
            return model
        if self.model is not None:
            return self.model
        resolved = resolve_model_config(self.repository)
        if not resolved.configured:
            raise ModelError("模型未配置，请先在设置页配置模型。")
        base = resolved.to_model_config()
        if config.model_name or config.base_url:
            base = dataclasses.replace(
                base,
                model=config.model_name or base.model,
                base_url=config.base_url or base.base_url,
            )
        return DeepSeekChatModel(base)

    def _validation_config(self, config: AgentRunConfig) -> ValidationConfig:
        return ValidationConfig(
            mode=config.validation_mode,
            contract=config.acceptance.expanduser().resolve(),
            target_project=(
                config.target_project.expanduser().resolve()
                if config.target_project is not None
                else None
            ),
            image=config.image,
            timeout_seconds=config.timeout_seconds,
        )

    def _validate(
        self,
        config: AgentRunConfig,
        validation_runner: ValidationRunner | None,
    ) -> ValidationRunner:
        if validation_runner is not None:
            return validation_runner
        if self.validation_runner is not None:
            return self.validation_runner
        validation_config = self._validation_config(config)

        def validate(repository: Path, artifacts_dir: Path):
            return run_acceptance(repository, artifacts_dir, validation_config)

        return validate

    def _finalize(
        self,
        task,
        run,
        config: AgentRunConfig | None,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        snapshot,
        trace: TraceRecorder,
        budget: BudgetTracker,
        final: Mapping[str, Any],
        source_fingerprint_path: Path,
        *,
        resume: bool,
        worker_id: str | None = None,
    ) -> dict[str, Any]:
        if "__interrupt__" in final:
            plan = final.get("plan") or {}
            run = self.repository.mark_awaiting_confirmation(
                run.id,
                plan=plan,
                usage=budget.snapshot(),
                worker_id=worker_id,
            )
            trace.record("interrupt", node="confirm", plan=plan, resume=resume)
            return self._write_summary(
                task,
                run,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                snapshot,
                trace,
                budget,
                final,
                source_fingerprint_path,
                status_override="awaiting_confirmation",
                stop_reason_override="awaiting_confirmation",
            )

        graph_status = str(final.get("status") or "unknown")
        validation = final.get("validation")
        validation_passed = isinstance(validation, dict) and bool(validation.get("passed"))
        # The graph now interrupts with ``RunStopped`` (handled by
        # ``_stopped_result``); this branch still covers checkpoints written by
        # older versions whose final state already says ``budget_exhausted``.
        # If validation already passed, the work is done even if the budget
        # was consumed on the final call. Only pause when work is unfinished.
        if graph_status == "budget_exhausted" and validation_passed:
            graph_status = "success"
            final = {**final, "status": "success"}
        # Budget exhaustion becomes a resumable pause instead of a terminal
        # failure: the user can raise the budget and continue from the checkpoint.
        if graph_status == "budget_exhausted":
            stop_reason = str(final.get("stop_reason") or "budget_exhausted")
            trace.record(
                "budget_topup", node="finalize", reason=stop_reason, usage=budget.snapshot()
            )
            if snapshot is None:
                snapshot_path = artifacts_dir / "initial-snapshot.json"
                if snapshot_path.is_file():
                    try:
                        snapshot = load_snapshot(snapshot_path)
                    except Exception:
                        snapshot = None
            paused_run = self.repository.mark_paused(
                run.id,
                worker_id=worker_id,
                usage=budget.snapshot(),
                source_unchanged=self._source_unchanged(source, source_fingerprint_path),
                result_checkpoint=final.get("checkpoint") or run.result_checkpoint,
                stop_reason="budget_topup",
            )
            if paused_run is None:
                paused_run = self.repository.get_run(run.id)
            return self._write_summary(
                task,
                paused_run,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                snapshot,
                trace,
                budget,
                final,
                source_fingerprint_path,
                status_override="paused",
                stop_reason_override="budget_topup",
            )

        finish_status = RunStatus.SUCCEEDED if graph_status == "success" else RunStatus.FAILED
        run = self.repository.finish_run(
            run.id,
            finish_status,
            stop_reason=final.get("stop_reason"),
            error_code=None if finish_status is RunStatus.SUCCEEDED else graph_status,
            error_message=final.get("error"),
            usage=budget.snapshot(),
            source_unchanged=self._source_unchanged(source, source_fingerprint_path),
            result_checkpoint=final.get("checkpoint"),
            worker_id=worker_id,
        )
        return self._write_summary(
            task,
            run,
            config,
            source,
            task_directory,
            repository,
            artifacts_dir,
            snapshot,
            trace,
            budget,
            final,
            source_fingerprint_path,
            status_override=None,
            stop_reason_override=None,
        )

    def _write_summary(
        self,
        task,
        run,
        config: AgentRunConfig | None,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        snapshot,
        trace: TraceRecorder,
        budget: BudgetTracker,
        final: Mapping[str, Any],
        source_fingerprint_path: Path,
        *,
        status_override: str | None,
        stop_reason_override: str | None,
        precomputed_diff: tuple[list[str], str | None] | None = None,
        precomputed_source_unchanged: bool | None = None,
    ) -> dict[str, Any]:
        if precomputed_diff is not None:
            changed_files, patch = precomputed_diff
        else:
            diff_result = generate_diff(repository, snapshot)
            changed_files = []
            patch = None
            if diff_result.ok and diff_result.data is not None:
                changed_files = list(diff_result.data.get("changed_files", []))
                patch = str(diff_result.data.get("patch", "")) or None
        if precomputed_source_unchanged is not None:
            source_unchanged = precomputed_source_unchanged
        else:
            source_unchanged = self._source_unchanged(source, source_fingerprint_path)
        status = status_override or str(final.get("status") or "unknown")
        stop_reason = stop_reason_override or final.get("stop_reason")
        trace.record(
            "run_paused" if status_override == "awaiting_confirmation" else "run_end",
            status=status,
            stop_reason=stop_reason,
            source_unchanged=source_unchanged,
            usage=budget.snapshot(),
        )
        summary = self._summary(
            task,
            run,
            config,
            source,
            task_directory,
            repository,
            final,
            patch,
            changed_files,
            budget.snapshot(),
            source_unchanged,
        )
        summary["status"] = status
        summary["stop_reason"] = stop_reason
        trace_path, result_path = save_result(artifacts_dir, trace, summary, patch)
        summary["trace"] = str(trace_path)
        summary["result"] = str(result_path)
        try:
            self._record_artifacts(run, task_directory, artifacts_dir, trace_path, result_path)
        except Exception as record_error:
            record_message = f"{type(record_error).__name__}: {record_error}"
            trace.record("artifact_record_error", message=record_message)
            summary["artifact_record_error"] = record_message
            try:
                save_result(artifacts_dir, trace, summary, patch)
            except Exception:
                logger.exception("failed to save summary with artifact error for run %s", run.id)
        return summary

    def _summary(
        self,
        task,
        run,
        config: AgentRunConfig | None,
        source: Path,
        task_directory: Path,
        repository: Path,
        final: Mapping[str, Any],
        patch: str | None,
        changed_files: list[str],
        usage: Mapping[str, Any],
        source_unchanged: bool | None,
    ) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "run_id": str(run.id),
            "task_id": str(task.id),
            "thread_id": run.thread_id,
            "status": final.get("status", "unknown"),
            "stop_reason": final.get("stop_reason"),
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "validation_mode": task.validation_mode,
            "acceptance": (
                f"{config.validation_mode}: {config.acceptance.name}"
                if config is not None
                else task.validation_mode
            ),
            "plan": final.get("plan") or run.plan,
            "confirmed": bool(final.get("confirmed", False)),
            "repair_round": int(final.get("repair_round", 0)),
            "validation": final.get("validation"),
            "start_checkpoint": run.start_checkpoint,
            "checkpoint": final.get("checkpoint") or run.result_checkpoint,
            "changed_files": changed_files,
            "diff": patch,
            "usage": dict(usage),
            "source_unchanged": source_unchanged,
            "error": final.get("error"),
            "finished_at": datetime.now(UTC).isoformat(),
        }

    def _fail_run(
        self,
        run,
        config: AgentRunConfig | None,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        trace: TraceRecorder,
        budget: BudgetTracker,
        error: Exception,
        *,
        worker_id: str | None = None,
    ) -> dict[str, Any]:
        message = f"{type(error).__name__}: {error}"
        owner = worker_id if worker_id is not None else getattr(run, "worker_id", None)
        if owner is not None and self._run_owned_by(run, owner) is False:
            logger.warning("worker lost ownership of run %s before recording failure", run.id)
            return self._lease_lost_result(run)
        try:
            run = self.repository.finish_run(
                run.id,
                RunStatus.FAILED,
                stop_reason="service_error",
                error_code=getattr(error, "code", "service_error"),
                error_message=message,
                usage=budget.snapshot(),
                source_unchanged=self._source_unchanged(
                    source,
                    artifacts_dir / "source-fingerprint.json",
                ),
                worker_id=owner,
            )
        except Exception as finish_error:
            if _is_ownership_conflict(finish_error) or (
                owner is not None and self._run_owned_by(run, owner) is False
            ):
                logger.warning(
                    "worker lost ownership of run %s while recording failure: %s",
                    run.id,
                    finish_error,
                )
                return self._lease_lost_result(run)
            trace.record("service_error", message=message)
            trace.record(
                "finish_error",
                message=f"{type(finish_error).__name__}: {finish_error}",
            )
        else:
            trace.record("service_error", message=message)
        try:
            task = self.repository.get_task(run.task_id)
        except Exception as task_error:
            trace.record(
                "task_lookup_error",
                message=f"{type(task_error).__name__}: {task_error}",
            )
            task = SimpleNamespace(
                id=run.task_id,
                validation_mode=config.validation_mode if config is not None else "unknown",
            )
        summary = self._summary(
            task,
            run,
            config,
            source,
            task_directory,
            repository,
            {"status": "service_error", "stop_reason": "service_error", "error": message},
            None,
            [],
            budget.snapshot(),
            None,
        )
        trace_path, result_path = save_result(artifacts_dir, trace, summary, None)
        summary["trace"] = str(trace_path)
        summary["result"] = str(result_path)
        try:
            self._record_artifacts(run, task_directory, artifacts_dir, trace_path, result_path)
        except Exception as record_error:
            record_message = f"{type(record_error).__name__}: {record_error}"
            trace.record("artifact_record_error", message=record_message)
            summary["artifact_record_error"] = record_message
            try:
                save_result(artifacts_dir, trace, summary, None)
            except Exception:
                pass
        return summary

    def _record_artifacts(
        self,
        run,
        task_directory: Path,
        artifacts_dir: Path,
        trace_path: Path,
        result_path: Path,
    ) -> None:
        items = [
            ("analysis", artifacts_dir / "analysis.json"),
            ("context", artifacts_dir / "context.json"),
            ("initial_snapshot", artifacts_dir / "initial-snapshot.json"),
            ("source_fingerprint", artifacts_dir / "source-fingerprint.json"),
            ("trace", trace_path),
            ("result", result_path),
            ("diff", artifacts_dir / "agent.diff"),
        ]
        for kind, path in items:
            if path.is_file():
                self.repository.upsert_artifact_file(
                    run.id,
                    kind=kind,
                    path=path,
                    root=task_directory,
                )

    def _source_fingerprint_payload(self, source: Path) -> dict[str, Any]:
        hashes, errors = _source_fingerprint(source)
        return {
            "schema_version": 1,
            "hashes": hashes,
            "errors": list(errors),
        }

    def _source_unchanged(self, source: Path, path: Path) -> bool | None:
        if not path.is_file():
            return None
        try:
            stored = _json_read(path)
        except ServiceError:
            return False
        stored_hashes = stored.get("hashes")
        stored_errors = stored.get("errors")
        if not isinstance(stored_hashes, dict) or stored_errors != []:
            return False
        hashes, errors = _source_fingerprint(source)
        return not errors and hashes == stored_hashes

    def _config_from_task(self, task) -> AgentRunConfig:
        run_config = task.run_config or {}
        return AgentRunConfig(
            source=Path(task.source_path),
            workspace_root=Path(task.workspace_root),
            acceptance=Path(task.acceptance_path),
            validation_mode=task.validation_mode,
            target_project=Path(task.target_project) if task.target_project else None,
            image=task.image or "migration-agent-runner:py312",
            timeout_seconds=float(run_config.get("timeout_seconds", 300.0)),
            budget=AgentBudget(**task.budget) if task.budget else AgentBudget(),
            max_context_files=int(run_config.get("max_context_files", 12)),
            max_context_bytes=int(run_config.get("max_context_bytes", 40_000)),
            model_name=run_config.get("model_name"),
            base_url=run_config.get("base_url"),
            scope_include=tuple(task.scope_include),
            scope_exclude=tuple(task.scope_exclude),
            core_files=tuple(task.core_files),
            source_commit=task.source_commit,
        )

    def _cancel_if_open(self, task_id) -> None:
        try:
            task = self.repository.get_task(task_id)
            if task.status not in {
                TaskStatus.CANCELLED.value,
                TaskStatus.FAILED.value,
                TaskStatus.SUCCEEDED.value,
            }:
                self.repository.cancel_task(task_id)
        except Exception:
            pass

    @staticmethod
    def _worker_id() -> str:
        return f"service-{os.getpid()}-{uuid.uuid4().hex[:8]}"

    @staticmethod
    def _remove_tree(path: Path) -> None:
        def force_write(func, target, _error) -> None:
            try:
                os.chmod(target, stat.S_IWRITE)
                func(target)
            except OSError:
                logger.warning("could not remove incomplete workspace path %s", target)

        shutil.rmtree(path, onexc=force_write)

    @staticmethod
    def _validate_workspace_root(source: Path, workspace_root: Path) -> None:
        if workspace_root == source or workspace_root.is_relative_to(source):
            raise ServiceError(
                "task workspace_root must be outside the source repository",
                code="workspace_error",
            )

    @staticmethod
    def _not_claimed(run) -> dict[str, Any]:
        return {
            "run_id": str(run.id),
            "task_id": str(run.task_id),
            "thread_id": run.thread_id,
            "status": run.status,
            "claimed": False,
        }

    @staticmethod
    def _iso(value: datetime | None) -> str | None:
        return iso_utc(value)


class _NoopModel:
    def complete(self, messages, tools=None):
        raise RuntimeError("preflight must not call the model")


class _NoopToolbox:
    def schemas(self):
        return []

    def execute(self, name, arguments):
        raise RuntimeError("preflight must not call tools")


def _noop_validate(repository, artifacts_dir):
    raise RuntimeError("preflight must not run validation")
