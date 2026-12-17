"""Task setup, artifact persistence and CLI-facing orchestration for the agent."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from migration_agent.agent.budget import AgentBudget, BudgetTracker
from migration_agent.agent.control import RunStopped
from migration_agent.agent.graph import (
    SYSTEM_PROMPT,
    AgentDependencies,
    build_graph,
    initial_state,
)
from migration_agent.agent.model import (
    ChatModel,
    DeepSeekChatModel,
    ModelConfig,
    ModelError,
)
from migration_agent.agent.toolbox import Toolbox
from migration_agent.agent.trace import TraceRecorder
from migration_agent.agent.validation import (
    ValidationConfig,
    ValidationRunner,
    run_acceptance,
)
from migration_agent.analysis import AnalysisError, AnalysisReport, analyze_directory
from migration_agent.context import ContextBundle, ContextError, select_context
from migration_agent.paths import is_link
from migration_agent.scope import ScopeError, TaskScope
from migration_agent.tools import (
    TASK_EXCLUDES,
    ToolError,
    capture_snapshot,
    create_task_workspace,
    generate_diff,
    save_snapshot,
)


@dataclass(frozen=True)
class AgentRunConfig:
    source: Path
    workspace_root: Path
    acceptance: Path
    validation_mode: str = "host"
    target_project: Path | None = None
    image: str = "migration-agent-runner:py312"
    timeout_seconds: float = 300.0
    budget: AgentBudget = field(default_factory=AgentBudget)
    max_context_files: int = 12
    max_context_bytes: int = 40_000
    auto_confirm: bool = False
    model_name: str | None = None
    base_url: str | None = None
    scope_include: tuple[str, ...] = ()
    scope_exclude: tuple[str, ...] = ()
    core_files: tuple[str, ...] = ()
    source_commit: str | None = None
    require_existing: bool = True

    def __post_init__(self) -> None:
        if self.validation_mode not in {"host", "docker"}:
            raise ValueError("validation_mode must be 'host' or 'docker'.")
        if self.validation_mode == "host" and self.target_project is None:
            raise ValueError("host validation needs target_project.")
        if self.require_existing:
            if not self.acceptance.is_file():
                raise ValueError(f"acceptance contract does not exist: {self.acceptance}")
            if not self.source.is_dir():
                raise ValueError(f"source directory does not exist: {self.source}")
        try:
            TaskScope(self.scope_include, self.scope_exclude)
        except ScopeError as error:
            raise ValueError(str(error)) from error


ConfirmPlan = Callable[[dict[str, Any]], bool]

SOURCE_HASH_EXCLUDES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "build",
    "dist",
    "work",
    "artifacts",
}


def _source_fingerprint(root: Path) -> tuple[dict[str, str], tuple[str, ...]]:
    hashes: dict[str, str] = {}
    errors: list[str] = []
    for directory, directories, files in os.walk(root, followlinks=False):
        base = Path(directory)
        directories[:] = sorted(
            name
            for name in directories
            if name not in SOURCE_HASH_EXCLUDES and not is_link(base / name)
        )
        for name in sorted(files):
            if name in SOURCE_HASH_EXCLUDES:
                continue
            path = base / name
            if is_link(path):
                continue
            relative = path.relative_to(root)
            try:
                hashes[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                errors.append(relative.as_posix())
    return hashes, tuple(sorted(errors))


def _source_hashes(root: Path) -> dict[str, str]:
    return _source_fingerprint(root)[0]


def _repository_summary(root: Path, scope: TaskScope | None) -> str:
    counts: dict[str, int] = {}
    in_scope: dict[str, int] = {}
    top_files = 0
    for directory, directories, files in os.walk(root, followlinks=False):
        base = Path(directory)
        directories[:] = sorted(
            name for name in directories if name not in TASK_EXCLUDES and not is_link(base / name)
        )
        for name in sorted(files):
            if name in TASK_EXCLUDES:
                continue
            path = base / name
            if is_link(path) or not path.is_file():
                continue
            relative = path.relative_to(root)
            if any(part in TASK_EXCLUDES for part in relative.parts):
                continue
            allowed = scope is None or scope.allows(relative.as_posix())
            if len(relative.parts) == 1:
                top_files += 1
                continue
            name = relative.parts[0]
            counts[name] = counts.get(name, 0) + 1
            if allowed:
                in_scope[name] = in_scope.get(name, 0) + 1
    lines = ["Repository summary (full copy):"]
    for name in sorted(counts, key=lambda item: (-counts[item], item))[:10]:
        lines.append(f"- {name}/: {counts[name]} files ({in_scope.get(name, 0)} in scope)")
    if top_files:
        lines.append(f"- top-level files: {top_files}")
    if scope is not None:
        lines.append(f"Registered scope: {json.dumps(scope.to_dict(), ensure_ascii=False)}")
    else:
        lines.append("Registered scope: none (all paths allowed)")
    return "\n".join(lines)


def _context_prompt(
    report: AnalysisReport,
    bundle: ContextBundle,
    repository: Path,
    scope: TaskScope | None,
) -> str:
    findings = report.findings[:80]
    provided = [source.path for source in bundle.sources]
    lines = [
        f"Migration task: {report.migration} while preserving behavior.",
        f"Source directory: {report.root}",
        f"Analysis complete: {report.complete}",
        f"Scanned files: {report.scanned_files}; findings: {len(report.findings)}",
        "",
        _repository_summary(repository, scope),
        "",
        f"Files already provided in full: {', '.join(provided) if provided else 'none'}",
        "Use list_files for the detailed file list. Do not re-read a provided file unless a "
        "patch failed or you need lines that were not shown.",
    ]
    if scope is not None:
        lines.append(
            "Only paths in the registered scope may be modified; out-of-scope patches and "
            "reads are rejected."
        )
    lines.extend(["", "Static candidate findings (may include false positives):"])
    if findings:
        for finding in findings:
            lines.append(
                f"- {finding.path}:{finding.line} rule={finding.rule} "
                f"symbol={finding.symbol} confidence={finding.confidence}: {finding.message}"
            )
    else:
        lines.append("- No static candidates were found.")
    lines.extend(["", "Selected source context:"])
    if bundle.sources:
        for source in bundle.sources:
            lines.extend(
                [
                    f"--- {source.path} (role={source.role}, bytes={source.byte_count}) ---",
                    source.content,
                ]
            )
    else:
        lines.append(
            "No files were selected. Use list_files and read_file to inspect the task copy."
        )
    lines.append("")
    lines.append(
        "Submit a plan with submit_plan. The selected files are already in context; "
        "inspect only files that are missing. Do not edit files yet."
    )
    return "\n".join(lines)


def initial_messages(
    report: AnalysisReport,
    bundle: ContextBundle,
    repository: Path,
    scope: TaskScope | None,
) -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _context_prompt(report, bundle, repository, scope)},
    ]


def run_config_payload(config: AgentRunConfig) -> dict[str, Any]:
    """Return the non-secret run configuration persisted with a task."""

    return {
        "schema_version": 1,
        "timeout_seconds": config.timeout_seconds,
        "max_context_files": config.max_context_files,
        "max_context_bytes": config.max_context_bytes,
        "model_name": config.model_name,
        "base_url": config.base_url,
    }


def _validation_display(config: AgentRunConfig) -> str:
    contract = config.acceptance.name
    if config.validation_mode == "docker":
        return f"docker image {config.image}, external contract {contract}"
    target = config.target_project.name if config.target_project else "target"
    return f"host target {target}, external contract {contract}"


def _cli_confirm(plan: dict[str, Any], validation_display: str) -> bool:
    print("\nProposed migration plan:")
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    print(
        "\nThe plan.validation field is informational. "
        f"The actual independent acceptance is: {validation_display}"
    )
    try:
        answer = input("\nApply this plan? [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def save_result(
    artifacts_dir: Path,
    trace: TraceRecorder,
    summary: dict[str, Any],
    patch: str | None,
) -> tuple[Path, Path]:
    trace_path = artifacts_dir / "agent-trace.json"
    result_path = artifacts_dir / "agent-result.json"
    trace.write(trace_path)
    if patch:
        (artifacts_dir / "agent.diff").write_text(patch, encoding="utf-8")
    result_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return trace_path, result_path


def run_agent(
    config: AgentRunConfig,
    *,
    model: ChatModel | None = None,
    confirm: ConfirmPlan | None = None,
    validation_runner: ValidationRunner | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    stop_at_confirmation: bool = False,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Create a task copy, run the graph, and persist a bounded result.

    The graph always stops at the confirmation interrupt. By default this function
    auto-resumes with the injected ``confirm`` callback for CLI/test compatibility;
    ``stop_at_confirmation`` leaves the graph paused for a service-level resume.
    """

    source = config.source.expanduser().resolve()
    original_hashes, original_errors = _source_fingerprint(source)

    def source_is_unchanged() -> bool:
        current_hashes, current_errors = _source_fingerprint(source)
        return original_hashes == current_hashes and not original_errors and not current_errors

    scope = (
        TaskScope(config.scope_include, config.scope_exclude)
        if config.scope_include or config.scope_exclude
        else None
    )
    created = create_task_workspace(
        source,
        config.workspace_root,
        scope=scope,
        source_commit=config.source_commit,
        core_files=config.core_files,
    )
    if not created.ok or created.data is None:
        return {
            "schema_version": 1,
            "status": "workflow_error",
            "error": created.to_dict(),
            "source_unchanged": source_is_unchanged(),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    task_directory = Path(str(created.data["task_directory"]))
    repository = Path(str(created.data["repository"]))
    artifacts_dir = task_directory / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    run_thread_id = thread_id or f"{task_directory.name}:1"
    initial_checkpoint = str(created.data.get("initial_checkpoint") or "") or None
    trace = TraceRecorder()
    patch: str | None = None
    summary: dict[str, Any]
    try:
        report = analyze_directory(repository)
        bundle = select_context(
            repository,
            report,
            max_files=config.max_context_files,
            max_bytes=config.max_context_bytes,
            scope=scope,
            core_files=config.core_files,
        )
        (artifacts_dir / "analysis.json").write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (artifacts_dir / "context.json").write_text(
            json.dumps(bundle.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        snapshot = capture_snapshot(repository)
        snapshot_path = artifacts_dir / "initial-snapshot.json"
        save_snapshot(snapshot_path, snapshot)
        trace.record(
            "snapshot",
            path=str(snapshot_path),
            files=len(snapshot.files),
            bytes=sum(len(payload) for payload in snapshot.contents.values()),
        )
        validation_config = ValidationConfig(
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
        if model is None:
            base_config = ModelConfig.from_env()
            if config.model_name or config.base_url:
                base_config = dataclasses.replace(
                    base_config,
                    model=config.model_name or base_config.model,
                    base_url=config.base_url or base_config.base_url,
                )
            model = DeepSeekChatModel(base_config)
        acceptance_display = _validation_display(config)
        if confirm is not None:
            confirm_fn = confirm
        elif config.auto_confirm:

            def confirm_fn(plan: dict[str, Any]) -> bool:
                return True

        else:

            def confirm_fn(plan: dict[str, Any]) -> bool:
                return _cli_confirm(plan, acceptance_display)

        if validation_runner is not None:
            validate = validation_runner
        else:

            def validate(repository_path: Path, artifacts_path: Path):
                return run_acceptance(repository_path, artifacts_path, validation_config)

        trace.record(
            "run_start",
            source=str(source),
            task_directory=str(task_directory),
            validation_mode=config.validation_mode,
            budget=dataclasses.asdict(config.budget),
            scope=scope.to_dict() if scope is not None else None,
            core_files=list(config.core_files),
            model_retries=getattr(model, "max_retries", None),
            thread_id=run_thread_id,
            start_checkpoint=initial_checkpoint,
        )
        trace.record(
            "analysis",
            complete=report.complete,
            findings=len(report.findings),
            context_files=bundle.used_files,
            context_bytes=bundle.used_bytes,
        )
        budget = BudgetTracker(config.budget)
        toolbox = Toolbox(
            repository=repository,
            validation=validation_config,
            artifacts_dir=artifacts_dir,
            snapshot=snapshot,
            trace=trace,
            validate=validate,
        )
        deps = AgentDependencies(
            model=model,
            toolbox=toolbox,
            validate=validate,
            budget=budget,
            trace=trace,
            artifacts_dir=artifacts_dir,
        )
        graph = build_graph(deps, checkpointer=checkpointer)
        graph_config = {"configurable": {"thread_id": run_thread_id}}
        final = graph.invoke(
            initial_state(initial_messages(report, bundle, repository, scope)),
            config=graph_config,
        )
        if "__interrupt__" in final:
            plan = final.get("plan") or {}
            trace.record("interrupt", node="confirm", plan=plan)
            if stop_at_confirmation:
                final = dict(final)
                final.update(
                    {
                        "confirmed": False,
                        "status": "awaiting_confirmation",
                        "stop_reason": "awaiting_confirmation",
                    }
                )
                trace.record("run_paused", node="confirm", thread_id=run_thread_id)
            else:
                try:
                    approved = bool(confirm_fn(plan))
                except Exception as error:
                    trace.record(
                        "confirmation",
                        approved=False,
                        error=f"{type(error).__name__}: {error}",
                    )
                    final = dict(final)
                    final.update(
                        {
                            "confirmed": False,
                            "status": "plan_rejected",
                            "stop_reason": "confirmation_error",
                            "error": str(error),
                        }
                    )
                else:
                    if approved:
                        resumed = graph.invoke(
                            Command(resume={"approved": True}),
                            config=graph_config,
                        )
                        if "__interrupt__" in resumed:
                            final = dict(resumed)
                            final.update(
                                {
                                    "confirmed": False,
                                    "status": "plan_rejected",
                                    "stop_reason": "confirmation_error",
                                    "error": (
                                        "the graph interrupted again during confirmation resume"
                                    ),
                                }
                            )
                        else:
                            final = resumed
                    else:
                        trace.record("confirmation", approved=False)
                        final = dict(final)
                        final.update(
                            {
                                "confirmed": False,
                                "status": "plan_rejected",
                                "stop_reason": "plan_rejected",
                            }
                        )
        diff_result = generate_diff(repository, snapshot)
        changed_files: list[str] = []
        if diff_result.ok and diff_result.data is not None:
            changed_files = list(diff_result.data.get("changed_files", []))
            if final.get("diff") is None:
                patch = str(diff_result.data.get("patch", "")) or None
        patch = patch or final.get("diff")
        source_unchanged = source_is_unchanged()
        trace.record(
            "run_end",
            status=final.get("status"),
            stop_reason=final.get("stop_reason"),
            source_unchanged=source_unchanged,
            usage=budget.snapshot(),
            thread_id=run_thread_id,
        )
        summary = {
            "schema_version": 1,
            "status": final.get("status", "unknown"),
            "stop_reason": final.get("stop_reason"),
            "thread_id": run_thread_id,
            "start_checkpoint": initial_checkpoint,
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "validation_mode": config.validation_mode,
            "acceptance": acceptance_display,
            "scope": scope.to_dict() if scope is not None else None,
            "core_files": list(config.core_files),
            "model_retries": getattr(model, "max_retries", None),
            "plan": final.get("plan"),
            "confirmed": bool(final.get("confirmed", False)),
            "repair_round": int(final.get("repair_round", 0)),
            "validation": final.get("validation"),
            "checkpoint": final.get("checkpoint"),
            "changed_files": changed_files,
            "diff": patch,
            "usage": budget.snapshot(),
            "source_unchanged": source_unchanged,
            "error": final.get("error"),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    except RunStopped as stopped:
        # The graph interrupts (rather than returning a terminal status) when a
        # budget is exhausted, so its checkpoint stays resumable. For the CLI /
        # evaluation path, project that interrupt back to the classic result.
        detail = getattr(stopped, "detail", None) or stopped.reason
        trace.record("budget_stop", reason=detail)
        summary = {
            "schema_version": 1,
            "status": "budget_exhausted",
            "stop_reason": detail,
            "thread_id": run_thread_id,
            "start_checkpoint": initial_checkpoint,
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "diff": patch,
            "usage": budget.snapshot(),
            "source_unchanged": source_is_unchanged(),
            "error": None,
            "finished_at": datetime.now(UTC).isoformat(),
        }
    except ModelError as error:
        trace.record("model_error", message=str(error))
        summary = {
            "schema_version": 1,
            "status": "model_error",
            "stop_reason": "model_error",
            "thread_id": run_thread_id,
            "start_checkpoint": initial_checkpoint,
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "error": str(error),
            "source_unchanged": source_is_unchanged(),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    except (AnalysisError, ContextError, ToolError, ValueError, OSError) as error:
        error_code = getattr(error, "code", None)
        trace.record(
            "workflow_error",
            message=f"{type(error).__name__}: {error}",
            error_code=error_code,
        )
        summary = {
            "schema_version": 1,
            "status": "workflow_error",
            "thread_id": run_thread_id,
            "start_checkpoint": initial_checkpoint,
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "error": f"{type(error).__name__}: {error}",
            "error_code": error_code,
            "source_unchanged": source_is_unchanged(),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    except Exception as error:
        trace.record(
            "internal_error",
            message=f"{type(error).__name__}: {error}",
            traceback=traceback.format_exc(),
        )
        summary = {
            "schema_version": 1,
            "status": "internal_error",
            "stop_reason": "internal_error",
            "thread_id": run_thread_id,
            "start_checkpoint": initial_checkpoint,
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "error": f"{type(error).__name__}: {error}",
            "source_unchanged": source_is_unchanged(),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    trace_path, result_path = save_result(artifacts_dir, trace, summary, patch)
    summary["trace"] = str(trace_path)
    summary["result"] = str(result_path)
    result_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary
