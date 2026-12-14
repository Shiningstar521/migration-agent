"""Database-backed service for starting, confirming and resuming one Agent run."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from langgraph.types import Command

from migration_agent.agent.budget import AgentBudget, BudgetTracker
from migration_agent.agent.checkpointer import open_postgres_checkpointer
from migration_agent.agent.graph import AgentDependencies, build_graph, initial_state
from migration_agent.agent.model import ChatModel, DeepSeekChatModel, ModelConfig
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
)
from migration_agent.analysis import analyze_directory
from migration_agent.context import select_context
from migration_agent.scope import TaskScope
from migration_agent.storage import (
    RunStatus,
    TaskRepository,
    TaskStatus,
)
from migration_agent.tools import (
    capture_snapshot,
    create_task_workspace,
    generate_diff,
    load_snapshot,
    save_snapshot,
)


class ServiceError(Exception):
    """A task-service request that cannot be completed."""

    code = "service_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or type(self).code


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
    """Synchronous service boundary used by the CLI and future API/worker."""

    def __init__(
        self,
        repository: TaskRepository,
        *,
        checkpointer_url: str | None = None,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
        lease_seconds: float = 3_600.0,
    ) -> None:
        self.repository = repository
        self.checkpointer_url = checkpointer_url
        self.model = model
        self.validation_runner = validation_runner
        self.lease_seconds = lease_seconds

    # ------------------------------------------------------------------ start

    def start(
        self,
        config: AgentRunConfig,
        *,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        source = config.source.expanduser().resolve()
        scope = (
            TaskScope(config.scope_include, config.scope_exclude)
            if config.scope_include or config.scope_exclude
            else None
        )
        task = self.repository.create_task(
            source_path=str(source),
            acceptance_path=str(config.acceptance.expanduser().resolve()),
            workspace_root=str(config.workspace_root.expanduser().resolve()),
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
        created = create_task_workspace(
            source,
            config.workspace_root,
            scope=scope,
            source_commit=config.source_commit,
            core_files=config.core_files,
            task_id=str(task.id),
        )
        if not created.ok or created.data is None:
            self.repository.cancel_task(task.id)
            raise ServiceError(
                f"workspace creation failed: {created.error}",
                code="workspace_error",
            )

        task_directory = Path(str(created.data["task_directory"]))
        repository = Path(str(created.data["repository"]))
        artifacts_dir = task_directory / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        try:
            run = self.repository.create_run(
                task.id,
                workspace_path=str(repository),
                source_commit=config.source_commit,
                start_checkpoint=str(created.data.get("initial_checkpoint") or "") or None,
            )
            claimed = self.repository.claim_run(
                run.id,
                worker_id=self._worker_id(),
                lease_seconds=self.lease_seconds,
            )
            if claimed is None:
                raise ServiceError("the new run could not be claimed", code="run_not_claimable")
            return self._start_in_workspace(
                task,
                run,
                config,
                source,
                task_directory,
                repository,
                artifacts_dir,
                model=model,
                validation_runner=validation_runner,
            )
        except Exception:
            self._cancel_if_open(task.id)
            raise

    def _start_in_workspace(
        self,
        task,
        run,
        config: AgentRunConfig,
        source: Path,
        task_directory: Path,
        repository: Path,
        artifacts_dir: Path,
        *,
        model: ChatModel | None,
        validation_runner: ValidationRunner | None,
    ) -> dict[str, Any]:
        trace = TraceRecorder()
        trace.record(
            "run_start",
            run_id=str(run.id),
            thread_id=run.thread_id,
            start_checkpoint=run.start_checkpoint,
        )
        budget = BudgetTracker(config.budget)
        try:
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

            snapshot = capture_snapshot(repository)
            save_snapshot(artifacts_dir / "initial-snapshot.json", snapshot)
            source_fingerprint_path = artifacts_dir / "source-fingerprint.json"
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
            )
            with open_postgres_checkpointer(self.checkpointer_url) as saver:
                graph = build_graph(deps, checkpointer=saver)
                final = graph.invoke(
                    initial_state(initial_messages(report, bundle, repository, scope)),
                    config={"configurable": {"thread_id": run.thread_id}},
                )
        except Exception as error:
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
        )

    # -------------------------------------------------------------- confirm/resume

    def confirm(
        self,
        run_id,
        *,
        approved: bool,
        model: ChatModel | None = None,
        validation_runner: ValidationRunner | None = None,
    ) -> dict[str, Any]:
        run = self.repository.get_run(run_id)
        if run.status != RunStatus.AWAITING_CONFIRMATION.value:
            raise ServiceError(
                f"run {run.id} is {run.status}, expected awaiting_confirmation",
                code="run_not_awaiting_confirmation",
            )
        if approved:
            preflight = self.preflight_resume(run.id)
            self._require_preflight(preflight, "confirm")
            self._apply_preflight_repairs(run.id, preflight)
        updated = self.repository.record_confirmation(run.id, approved=approved)
        if approved:
            return self.resume(
                updated.id,
                model=model,
                validation_runner=validation_runner,
            )
        return self._rejected_result(updated)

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
        task = self.repository.get_task(run.task_id)
        claimed = self.repository.claim_run(
            run.id,
            worker_id=self._worker_id(),
            lease_seconds=self.lease_seconds,
        )
        if claimed is None:
            raise ServiceError(f"run {run.id} could not be claimed", code="run_not_claimable")

        repository = Path(run.workspace_path)
        task_directory = repository.parent
        artifacts_dir = task_directory / "artifacts"
        try:
            config = self._config_from_task(task)
            snapshot = load_snapshot(artifacts_dir / "initial-snapshot.json")
            trace_path = artifacts_dir / "agent-trace.json"
            trace = TraceRecorder.load(trace_path) if trace_path.is_file() else TraceRecorder()
            budget = BudgetTracker.from_snapshot(config.budget, run.usage or {})
            deps = self._dependencies(
                config,
                repository,
                artifacts_dir,
                snapshot,
                budget,
                trace,
                model=model,
                validation_runner=validation_runner,
            )
            with open_postgres_checkpointer(self.checkpointer_url) as saver:
                graph = build_graph(deps, checkpointer=saver)
                final = graph.invoke(
                    Command(resume={"approved": True}),
                    config={"configurable": {"thread_id": run.thread_id}},
                )
        except Exception as error:
            return self._fail_run(
                run,
                None,
                Path(task.source_path),
                task_directory,
                repository,
                artifacts_dir,
                trace if "trace" in locals() else TraceRecorder(),
                budget
                if "budget" in locals()
                else BudgetTracker.from_snapshot(AgentBudget(), run.usage or {}),
                error,
            )
        return self._finalize(
            task,
            run,
            config,
            Path(task.source_path),
            task_directory,
            repository,
            artifacts_dir,
            snapshot,
            trace,
            budget,
            final,
            artifacts_dir / "source-fingerprint.json",
            resume=True,
        )

    def _rejected_result(self, run) -> dict[str, Any]:
        task = self.repository.get_task(run.task_id)
        repository = Path(run.workspace_path)
        task_directory = repository.parent
        artifacts_dir = task_directory / "artifacts"
        trace_path = artifacts_dir / "agent-trace.json"
        trace = TraceRecorder.load(trace_path) if trace_path.is_file() else TraceRecorder()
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
            required_action = "resume"
        elif run.status == RunStatus.INTERRUPTED.value:
            required_action = "requeue"
        else:
            record("db_status_action", False, {"status": run.status})
            required_action = "none"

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
        if check_graph:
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
                if required_action in {"confirm", "resume"}:
                    record(
                        "graph_interrupt",
                        graph_info["next"] == ["confirm"] and graph_info["interrupts"] > 0,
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
            "resumable": not errors and required_action in {"confirm", "resume"},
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
            with open_postgres_checkpointer(self.checkpointer_url) as saver:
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
            "next": list(snapshot.next or ()),
            "interrupts": len(interrupts),
            "response_schema": response_schema,
            "plan": values.get("plan"),
        }, None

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

    def status(
        self,
        run_id,
        *,
        include_preflight: bool = False,
    ) -> dict[str, Any]:
        run = self.repository.get_run(run_id)
        task = self.repository.get_task(run.task_id)
        events = self.repository.list_events(task_id=task.id, limit=1_000)
        artifacts = self.repository.list_artifacts(run.id)
        payload = {
            "run": {
                "id": str(run.id),
                "task_id": str(run.task_id),
                "status": run.status,
                "stop_reason": run.stop_reason,
                "thread_id": run.thread_id,
                "workspace_path": run.workspace_path,
                "start_checkpoint": run.start_checkpoint,
                "result_checkpoint": run.result_checkpoint,
                "plan": run.plan,
                "confirmation": run.confirmation,
                "confirmed_at": self._iso(run.confirmed_at),
                "usage": run.usage,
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
        )

    def _model(self, config: AgentRunConfig, model: ChatModel | None) -> ChatModel:
        if model is not None:
            return model
        if self.model is not None:
            return self.model
        base = ModelConfig.from_env()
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
    ) -> dict[str, Any]:
        if "__interrupt__" in final:
            plan = final.get("plan") or {}
            run = self.repository.mark_awaiting_confirmation(
                run.id,
                plan=plan,
                usage=budget.snapshot(),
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
    ) -> dict[str, Any]:
        diff_result = generate_diff(repository, snapshot)
        changed_files: list[str] = []
        patch: str | None = None
        if diff_result.ok and diff_result.data is not None:
            changed_files = list(diff_result.data.get("changed_files", []))
            patch = str(diff_result.data.get("patch", "")) or None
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
        self._record_artifacts(run, task_directory, artifacts_dir, trace_path, result_path)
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
    ) -> dict[str, Any]:
        message = f"{type(error).__name__}: {error}"
        trace.record("service_error", message=message)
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
            )
        except Exception as finish_error:
            trace.record("finish_error", message=str(finish_error))
        summary = self._summary(
            self.repository.get_task(run.task_id),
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
        self._record_artifacts(run, task_directory, artifacts_dir, trace_path, result_path)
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
        stored = _json_read(path)
        hashes, errors = _source_fingerprint(source)
        return hashes == stored.get("hashes") and list(errors) == stored.get("errors")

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
    def _iso(value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None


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
