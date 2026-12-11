"""Task setup, artifact persistence and CLI-facing orchestration for the agent."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from migration_agent.agent.budget import AgentBudget, BudgetTracker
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
from migration_agent.tools import capture_snapshot, create_task_workspace, generate_diff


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

    def __post_init__(self) -> None:
        if self.validation_mode not in {"host", "docker"}:
            raise ValueError("validation_mode must be 'host' or 'docker'.")
        if self.validation_mode == "host" and self.target_project is None:
            raise ValueError("host validation needs target_project.")
        if not self.acceptance.is_file():
            raise ValueError(f"acceptance contract does not exist: {self.acceptance}")
        if not self.source.is_dir():
            raise ValueError(f"source directory does not exist: {self.source}")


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


def _source_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        if any(part in SOURCE_HASH_EXCLUDES for part in relative.parts):
            continue
        try:
            hashes[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
    return hashes


def _context_prompt(report: AnalysisReport, bundle: ContextBundle) -> str:
    findings = report.findings[:80]
    lines = [
        f"Migration task: {report.migration} while preserving behavior.",
        f"Source directory: {report.root}",
        f"Analysis complete: {report.complete}",
        f"Scanned files: {report.scanned_files}; findings: {len(report.findings)}",
        "",
        "Static candidate findings (may include false positives):",
    ]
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
            "No files were selected. Use read_file and search_text to inspect the task copy."
        )
    lines.append("")
    lines.append(
        "Inspect the task copy, then submit a plan with submit_plan. Do not edit files yet."
    )
    return "\n".join(lines)


def _initial_messages(report: AnalysisReport, bundle: ContextBundle) -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _context_prompt(report, bundle)},
    ]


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


def _save_result(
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
) -> dict[str, Any]:
    """Create a task copy, run the graph, and persist a bounded result."""

    source = config.source.expanduser().resolve()
    original_hashes = _source_hashes(source)
    created = create_task_workspace(source, config.workspace_root)
    if not created.ok or created.data is None:
        return {
            "schema_version": 1,
            "status": "workflow_error",
            "error": created.to_dict(),
            "source_unchanged": original_hashes == _source_hashes(source),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    task_directory = Path(str(created.data["task_directory"]))
    repository = Path(str(created.data["repository"]))
    artifacts_dir = task_directory / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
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
        )
        deps = AgentDependencies(
            model=model,
            toolbox=toolbox,
            validate=validate,
            confirm=confirm_fn,
            budget=budget,
            trace=trace,
            artifacts_dir=artifacts_dir,
        )
        graph = build_graph(deps)
        final = graph.invoke(initial_state(_initial_messages(report, bundle)))
        diff_result = generate_diff(repository, snapshot)
        changed_files: list[str] = []
        if diff_result.ok and diff_result.data is not None:
            changed_files = list(diff_result.data.get("changed_files", []))
            if final.get("diff") is None:
                patch = str(diff_result.data.get("patch", "")) or None
        patch = patch or final.get("diff")
        source_unchanged = original_hashes == _source_hashes(source)
        trace.record(
            "run_end",
            status=final.get("status"),
            stop_reason=final.get("stop_reason"),
            source_unchanged=source_unchanged,
            usage=budget.snapshot(),
        )
        summary = {
            "schema_version": 1,
            "status": final.get("status", "unknown"),
            "stop_reason": final.get("stop_reason"),
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "validation_mode": config.validation_mode,
            "acceptance": acceptance_display,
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
    except ModelError as error:
        trace.record("model_error", message=str(error))
        summary = {
            "schema_version": 1,
            "status": "model_error",
            "stop_reason": "model_error",
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "error": str(error),
            "source_unchanged": original_hashes == _source_hashes(source),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    except (AnalysisError, ContextError, ValueError, OSError) as error:
        trace.record("workflow_error", message=f"{type(error).__name__}: {error}")
        summary = {
            "schema_version": 1,
            "status": "workflow_error",
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "error": f"{type(error).__name__}: {error}",
            "source_unchanged": original_hashes == _source_hashes(source),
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
            "task_directory": str(task_directory),
            "repository": str(repository),
            "source": str(source),
            "error": f"{type(error).__name__}: {error}",
            "source_unchanged": original_hashes == _source_hashes(source),
            "finished_at": datetime.now(UTC).isoformat(),
        }
    trace_path, result_path = _save_result(artifacts_dir, trace, summary, patch)
    summary["trace"] = str(trace_path)
    summary["result"] = str(result_path)
    result_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary
