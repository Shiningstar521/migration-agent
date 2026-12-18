"""Command-line entry points for the dependency migration project."""

import argparse
import json
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from migration_agent.analysis import AnalysisError, analyze_directory
from migration_agent.context import ContextError, select_context
from migration_agent.reference_index import documentation_index
from migration_agent.repository import RepositoryError, inspect_repository
from migration_agent.scope import ScopeError, TaskScope
from migration_agent.tools import (
    ToolError,
    ToolErrorInfo,
    ToolResult,
    apply_patch,
    create_checkpoint,
    create_task_workspace,
    list_files,
    read_file,
    restore_checkpoint,
    run_docker_validation,
    run_validation,
    search_text,
)


def _agent_exit_code(result: dict) -> int:
    status = result.get("status")
    if status in {"success", "plan_rejected"}:
        return 0
    if status == "awaiting_confirmation":
        return 3
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="migration-agent",
        description="Inspect repositories and analyze Pydantic migration candidates.",
    )
    parser.add_argument(
        "--version", action="version", version=version("dependency-migration-agent")
    )
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect-repo", help="Read a repository's commit and changes.")
    inspect.add_argument("path", type=Path, help="Repository root or a directory inside it.")
    inspect.add_argument(
        "--require-root",
        action="store_true",
        help="Reject a directory nested inside a repository instead of using its root.",
    )
    analyze = commands.add_parser("analyze-pydantic", help="Read-only Pydantic V1 to V2 analysis.")
    analyze.add_argument(
        "path", type=Path, help="Source directory to analyze without importing it."
    )
    commands.add_parser(
        "migration-docs", help="Show the version-pinned Pydantic migration reference index."
    )
    read_context = commands.add_parser(
        "select-context", help="Read relevant source files within explicit file and byte budgets."
    )
    read_context.add_argument("path", type=Path, help="Source directory previously analyzed.")
    read_context.add_argument("--max-files", type=int, default=12)
    read_context.add_argument("--max-bytes", type=int, default=40_000)
    read_context.add_argument("--scope", action="append", default=[])
    read_context.add_argument("--scope-exclude", action="append", default=[])
    read_context.add_argument("--core-file", action="append", default=[])
    tool_parser = commands.add_parser("tool", help="Run one bounded migration task tool.")
    tool_commands = tool_parser.add_subparsers(dest="tool_name", required=True)
    tool_read = tool_commands.add_parser("read", help="Read one file within a task root.")
    tool_read.add_argument("root", type=Path)
    tool_read.add_argument("path")
    tool_read.add_argument("--max-bytes", type=int, default=200_000)
    tool_search = tool_commands.add_parser("search", help="Search source files within a task root.")
    tool_search.add_argument("root", type=Path)
    tool_search.add_argument("query")
    tool_search.add_argument("--glob", default="**/*.py")
    tool_search.add_argument("--regex", action="store_true")
    tool_search.add_argument("--max-matches", type=int, default=200)
    tool_list = tool_commands.add_parser("list", help="List scoped files within a task root.")
    tool_list.add_argument("root", type=Path)
    tool_list.add_argument("--glob", default="**/*")
    tool_list.add_argument("--max-files", type=int, default=500)
    tool_patch = tool_commands.add_parser("patch", help="Apply a unified diff to a task root.")
    tool_patch.add_argument("root", type=Path)
    tool_patch.add_argument("patch_file", type=Path)
    tool_validate = tool_commands.add_parser("validate", help="Run a command in a task root.")
    tool_validate.add_argument("root", type=Path)
    tool_validate.add_argument("--timeout", type=float, default=120)
    tool_validate.add_argument("argv", nargs=argparse.REMAINDER)
    tool_docker = tool_commands.add_parser(
        "validate-docker", help="Run a command in a resource-limited Docker container."
    )
    tool_docker.add_argument("--root", type=Path, required=True)
    tool_docker.add_argument("--timeout", type=float, default=300)
    tool_docker.add_argument("--image", default="migration-agent-runner:py312")
    tool_docker.add_argument("--memory", default="1g")
    tool_docker.add_argument("--cpus", type=float, default=1)
    tool_docker.add_argument("--pids-limit", type=int, default=128)
    tool_docker.add_argument("argv", nargs=argparse.REMAINDER)
    task_parser = commands.add_parser("task", help="Create or manage an isolated task workspace.")
    task_commands = task_parser.add_subparsers(dest="task_command", required=True)
    task_create = task_commands.add_parser("create", help="Copy a source tree to a task workspace.")
    task_create.add_argument("source", type=Path)
    task_create.add_argument("workspace_root", type=Path)
    task_create.add_argument("--scope-include", action="append", default=[])
    task_create.add_argument("--scope-exclude", action="append", default=[])
    task_create.add_argument("--core-file", action="append", default=[])
    task_create.add_argument("--source-commit", default=None)
    task_checkpoint = task_commands.add_parser(
        "checkpoint", help="Save a task repository checkpoint."
    )
    task_checkpoint.add_argument("repository", type=Path)
    task_checkpoint.add_argument("--message", default="Migration task checkpoint")
    task_restore = task_commands.add_parser("restore", help="Restore a task checkpoint.")
    task_restore.add_argument("repository", type=Path)
    task_restore.add_argument("checkpoint")
    agent_parser = commands.add_parser("agent", help="Run the single-task migration agent.")
    agent_commands = agent_parser.add_subparsers(dest="agent_command", required=True)
    agent_run = agent_commands.add_parser("run", help="Plan, edit and verify one migration task.")
    agent_run.add_argument("source", type=Path)
    agent_run.add_argument("--workspace", type=Path, default=Path("work/agent-tasks"))
    agent_run.add_argument("--acceptance", type=Path, required=True)
    agent_run.add_argument("--validation-mode", choices=["host", "docker"], default="host")
    agent_run.add_argument("--target-project", type=Path)
    agent_run.add_argument("--image", default="migration-agent-runner:py312")
    agent_run.add_argument("--timeout", type=float, default=300.0)
    agent_run.add_argument("--yes", action="store_true")
    agent_run.add_argument("--model", default=None)
    agent_run.add_argument("--base-url", default=None)
    # Budget flags default to None so ``AgentBudget`` stays the single source
    # of truth; only explicitly supplied flags override its defaults.
    agent_run.add_argument("--max-model-calls", type=int, default=None)
    agent_run.add_argument("--max-tool-calls", type=int, default=None)
    agent_run.add_argument("--max-repair-rounds", type=int, default=None)
    agent_run.add_argument("--max-tokens", type=int, default=None)
    agent_run.add_argument("--max-seconds", type=float, default=None)
    agent_run.add_argument("--max-execute-turns", type=int, default=None)
    agent_run.add_argument("--max-plan-attempts", type=int, default=None)
    agent_run.add_argument("--max-tool-failures", type=int, default=None)
    agent_run.add_argument("--max-repeated-calls", type=int, default=None)
    agent_run.add_argument("--max-context-chars", type=int, default=None)
    agent_run.add_argument("--max-context-files", type=int, default=12)
    agent_run.add_argument("--max-context-bytes", type=int, default=40_000)
    agent_run.add_argument("--scope-include", action="append", default=[])
    agent_run.add_argument("--scope-exclude", action="append", default=[])
    agent_run.add_argument("--core-file", action="append", default=[])
    agent_run.add_argument("--source-commit", default=None)
    agent_confirm = agent_commands.add_parser(
        "confirm",
        help="Approve or reject a paused run and resume it when approved.",
    )
    agent_confirm.add_argument("run_id")
    agent_confirm.add_argument(
        "--reject",
        action="store_true",
        help="Reject the plan instead of approving it.",
    )
    agent_resume = agent_commands.add_parser(
        "resume",
        help="Resume an already approved queued run.",
    )
    agent_resume.add_argument("run_id")
    agent_status = agent_commands.add_parser(
        "status",
        help="Show the persisted task, run, events and artifacts.",
    )
    agent_status.add_argument("run_id")
    agent_status.add_argument(
        "--preflight",
        action="store_true",
        help=(
            "Diagnostic: compile the graph and inspect resume preconditions. "
            "Opens a checkpointer connection; avoid polling with this flag."
        ),
    )
    args = parser.parse_args(argv)

    try:
        if args.command == "agent":
            from migration_agent.agent.budget import AgentBudget
            from migration_agent.agent.runner import AgentRunConfig
            from migration_agent.agent.service import AgentService, ServiceError
            from migration_agent.storage import (
                StorageError,
                TaskRepository,
                open_database,
            )
            from migration_agent.storage.database import DatabaseConfigError

            def require_model_configured() -> bool:
                if service.model_configured():
                    return True
                print(
                    "error: model is not configured; set DEEPSEEK_API_KEY or configure "
                    "model settings in the page.",
                    file=sys.stderr,
                )
                return False

            try:
                database = open_database()
            except DatabaseConfigError as error:
                print(f"error: {error}", file=sys.stderr)
                return 2
            service = AgentService(TaskRepository(database.sessions))
            try:
                if args.agent_command == "run":
                    if not require_model_configured():
                        return 2
                    try:
                        config = AgentRunConfig(
                            source=args.source,
                            workspace_root=args.workspace,
                            acceptance=args.acceptance,
                            validation_mode=args.validation_mode,
                            target_project=args.target_project,
                            image=args.image,
                            timeout_seconds=args.timeout,
                            budget=AgentBudget(
                                **{
                                    key: value
                                    for key, value in {
                                        "max_model_calls": args.max_model_calls,
                                        "max_tool_calls": args.max_tool_calls,
                                        "max_repair_rounds": args.max_repair_rounds,
                                        "max_tokens": args.max_tokens,
                                        "max_seconds": args.max_seconds,
                                        "max_execute_turns": args.max_execute_turns,
                                        "max_plan_attempts": args.max_plan_attempts,
                                        "max_tool_failures": args.max_tool_failures,
                                        "max_repeated_calls": args.max_repeated_calls,
                                        "max_context_chars": args.max_context_chars,
                                    }.items()
                                    if value is not None
                                }
                            ),
                            max_context_files=args.max_context_files,
                            max_context_bytes=args.max_context_bytes,
                            model_name=args.model,
                            base_url=args.base_url,
                            scope_include=tuple(args.scope_include),
                            scope_exclude=tuple(args.scope_exclude),
                            core_files=tuple(args.core_file),
                            source_commit=args.source_commit,
                        )
                    except ValueError as error:
                        print(f"error: {error}", file=sys.stderr)
                        return 2
                    result = service.start(config)
                    if args.yes and result.get("status") == "awaiting_confirmation":
                        result = service.confirm(result["run_id"], approved=True)
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                    return _agent_exit_code(result)
                if args.agent_command == "confirm":
                    approved = not args.reject
                    if approved and not require_model_configured():
                        return 2
                    result = service.confirm(args.run_id, approved=approved)
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                    return _agent_exit_code(result)
                if args.agent_command == "resume":
                    if not require_model_configured():
                        return 2
                    queued = service.request_resume(args.run_id)
                    result = (
                        service.execute_start(args.run_id)
                        if queued["enqueued"] == "start"
                        else service.resume(args.run_id)
                    )
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                    return _agent_exit_code(result)
                if args.agent_command == "status":
                    print(
                        json.dumps(
                            service.status(
                                args.run_id,
                                include_preflight=args.preflight,
                            ),
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                    return 0
                print(f"error: unknown agent command: {args.agent_command}", file=sys.stderr)
                return 2
            except (ServiceError, StorageError, ValueError, OSError) as error:
                print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
                return 2
            finally:
                database.engine.dispose()
        if args.command == "analyze-pydantic":
            report = analyze_directory(args.path)
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
            return 0 if report.complete else 2
        if args.command == "migration-docs":
            print(json.dumps(documentation_index(), ensure_ascii=False, indent=2))
            return 0
        if args.command == "select-context":
            report = analyze_directory(args.path)
            context_scope = (
                TaskScope(tuple(args.scope), tuple(args.scope_exclude))
                if args.scope or args.scope_exclude
                else None
            )
            bundle = select_context(
                args.path,
                report,
                max_files=args.max_files,
                max_bytes=args.max_bytes,
                scope=context_scope,
                core_files=args.core_file,
            )
            print(json.dumps(bundle.to_dict(), ensure_ascii=False, indent=2))
            return 0 if bundle.complete else 2
        if args.command == "tool":
            if args.tool_name == "read":
                result = read_file(args.root, args.path, max_bytes=args.max_bytes)
            elif args.tool_name == "search":
                result = search_text(
                    args.root,
                    args.query,
                    glob=args.glob,
                    regex=args.regex,
                    max_matches=args.max_matches,
                )
            elif args.tool_name == "list":
                result = list_files(args.root, glob=args.glob, max_files=args.max_files)
            elif args.tool_name == "patch":
                try:
                    patch = args.patch_file.read_text(encoding="utf-8")
                    result = apply_patch(args.root, patch)
                except OSError as error:
                    result = ToolResult(
                        "apply_patch",
                        False,
                        error=ToolErrorInfo("patch_read_error", str(error)),
                    )
            elif args.tool_name == "validate":
                argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
                result = run_validation(args.root, argv, timeout_seconds=args.timeout)
            else:
                argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
                result = run_docker_validation(
                    args.root,
                    argv,
                    timeout_seconds=args.timeout,
                    image=args.image,
                    memory=args.memory,
                    cpus=args.cpus,
                    pids_limit=args.pids_limit,
                )
            print(result.to_json())
            return 0 if result.ok else 1
        if args.command == "task":
            if args.task_command == "create":
                task_scope = (
                    TaskScope(tuple(args.scope_include), tuple(args.scope_exclude))
                    if args.scope_include or args.scope_exclude
                    else None
                )
                result = create_task_workspace(
                    args.source,
                    args.workspace_root,
                    scope=task_scope,
                    source_commit=args.source_commit,
                    core_files=args.core_file,
                )
            elif args.task_command == "checkpoint":
                result = create_checkpoint(args.repository, message=args.message)
            else:
                result = restore_checkpoint(args.repository, args.checkpoint)
            print(result.to_json())
            return 0 if result.ok else 1
        snapshot = inspect_repository(args.path, require_root=args.require_root)
    except (RepositoryError, AnalysisError, ContextError, ScopeError, ToolError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(json.dumps(asdict(snapshot), ensure_ascii=False, indent=2))
    return 0
