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
from migration_agent.tools import (
    ToolError,
    ToolErrorInfo,
    ToolResult,
    apply_patch,
    create_checkpoint,
    create_task_workspace,
    read_file,
    restore_checkpoint,
    run_docker_validation,
    run_validation,
    search_text,
)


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
    task_checkpoint = task_commands.add_parser(
        "checkpoint", help="Save a task repository checkpoint."
    )
    task_checkpoint.add_argument("repository", type=Path)
    task_checkpoint.add_argument("--message", default="Migration task checkpoint")
    task_restore = task_commands.add_parser("restore", help="Restore a task checkpoint.")
    task_restore.add_argument("repository", type=Path)
    task_restore.add_argument("checkpoint")
    args = parser.parse_args(argv)

    try:
        if args.command == "analyze-pydantic":
            report = analyze_directory(args.path)
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
            return 0 if report.complete else 2
        if args.command == "migration-docs":
            print(json.dumps(documentation_index(), ensure_ascii=False, indent=2))
            return 0
        if args.command == "select-context":
            report = analyze_directory(args.path)
            bundle = select_context(
                args.path, report, max_files=args.max_files, max_bytes=args.max_bytes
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
                result = create_task_workspace(args.source, args.workspace_root)
            elif args.task_command == "checkpoint":
                result = create_checkpoint(args.repository, message=args.message)
            else:
                result = restore_checkpoint(args.repository, args.checkpoint)
            print(result.to_json())
            return 0 if result.ok else 1
        snapshot = inspect_repository(args.path)
    except (RepositoryError, AnalysisError, ContextError, ToolError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(json.dumps(asdict(snapshot), ensure_ascii=False, indent=2))
    return 0
