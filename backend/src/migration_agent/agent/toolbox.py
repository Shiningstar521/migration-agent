"""JSON tool schemas and bounded dispatch for the migration agent."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from migration_agent.agent.trace import TraceRecorder
from migration_agent.agent.validation import ValidationConfig, run_acceptance
from migration_agent.tools import (
    FileSnapshot,
    ToolError,
    ToolErrorInfo,
    ToolResult,
    apply_patch,
    create_checkpoint,
    generate_diff,
    list_files,
    read_file,
    replace_text,
    search_text,
)

MAX_TOOL_RESULT_CHARS = 20_000


def _function(name: str, description: str, parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


SUBMIT_PLAN_SCHEMA = _function(
    "submit_plan",
    "Submit the migration plan for human approval before editing any file.",
    {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "files": {"type": "array", "items": {"type": "string"}},
            "steps": {"type": "array", "items": {"type": "string"}},
            "validation": {"type": "string"},
            "risks": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["summary", "files", "steps", "validation", "risks"],
        "additionalProperties": False,
    },
)


READ_FILE_SCHEMA = _function(
    "read_file",
    "Read a UTF-8 text file inside the task repository.",
    {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Repository-relative file path."},
            "max_bytes": {"type": "integer", "minimum": 1, "maximum": 200000},
        },
        "required": ["path"],
        "additionalProperties": False,
    },
)


LIST_FILES_SCHEMA = _function(
    "list_files",
    (
        "List scoped repository files without contents. Use this to understand the "
        "repository or find packaging/config files; do not use search_text with a "
        "single '.' as a directory listing."
    ),
    {
        "type": "object",
        "properties": {
            "glob": {"type": "string", "description": "Default: **/*"},
            "max_files": {"type": "integer", "minimum": 1, "maximum": 2000},
        },
        "additionalProperties": False,
    },
)


SEARCH_SCHEMA = _function(
    "search_text",
    (
        "Search text in scoped repository files. Use it to find symbols or call sites; "
        "use list_files to enumerate files."
    ),
    {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "glob": {"type": "string", "description": "Default: **/*.py"},
            "regex": {"type": "boolean"},
            "max_matches": {"type": "integer", "minimum": 1, "maximum": 500},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
)


REPLACE_TEXT_SCHEMA = _function(
    "replace_text",
    (
        "Replace exact text in one scoped file. Prefer this for small edits: copy old "
        "exactly from read_file/context. old must occur exactly once unless replace_all "
        "is true. The write is atomic and preserves file mode."
    ),
    {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old": {"type": "string"},
            "new": {"type": "string"},
            "replace_all": {"type": "boolean"},
        },
        "required": ["path", "old", "new"],
        "additionalProperties": False,
    },
)


APPLY_PATCH_SCHEMA = _function(
    "apply_patch",
    (
        "Apply one unified diff to the task repository. Use '--- a/path', '+++ b/path' "
        "and '@@ -start,count +start,count @@' headers with exact context lines. All files "
        "must match or the patch is rejected atomically. Prefer replace_text for small edits."
    ),
    {
        "type": "object",
        "properties": {"patch": {"type": "string"}},
        "required": ["patch"],
        "additionalProperties": False,
    },
)


RUN_TESTS_SCHEMA = _function(
    "run_tests",
    (
        "Run the registered external acceptance command against the current task copy. "
        "The final acceptance is run independently after you stop."
    ),
    {"type": "object", "properties": {}, "additionalProperties": False},
)


GENERATE_DIFF_SCHEMA = _function(
    "generate_diff",
    "Generate the business diff between the initial task snapshot and the current files.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)


CHECKPOINT_SCHEMA = _function(
    "create_checkpoint",
    "Commit the current task repository state to a local Git checkpoint.",
    {
        "type": "object",
        "properties": {"message": {"type": "string"}},
        "additionalProperties": False,
    },
)


EDIT_TOOL_SCHEMAS = (
    LIST_FILES_SCHEMA,
    READ_FILE_SCHEMA,
    SEARCH_SCHEMA,
    REPLACE_TEXT_SCHEMA,
    APPLY_PATCH_SCHEMA,
    RUN_TESTS_SCHEMA,
    GENERATE_DIFF_SCHEMA,
    CHECKPOINT_SCHEMA,
)


class Toolbox:
    def __init__(
        self,
        repository: Path,
        validation: ValidationConfig,
        artifacts_dir: Path,
        snapshot: FileSnapshot,
        trace: TraceRecorder,
    ):
        self.repository = repository
        self.validation = validation
        self.artifacts_dir = artifacts_dir
        self.snapshot = snapshot
        self.trace = trace

    def schemas(self) -> list[dict[str, Any]]:
        return list(EDIT_TOOL_SCHEMAS)

    def execute(self, name: str, raw_arguments: str) -> str:
        try:
            arguments = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as error:
            return self._error(name, "invalid_arguments", f"arguments are not JSON: {error}")
        if not isinstance(arguments, dict):
            return self._error(name, "invalid_arguments", "arguments must be a JSON object.")
        handler = self._handlers().get(name)
        if handler is None:
            return self._error(name, "unknown_tool", f"Unknown tool: {name}")
        try:
            result = handler(arguments)
        except ToolError as error:
            return self._error(name, error.code, error.message)
        except (TypeError, ValueError, KeyError) as error:
            return self._error(name, "invalid_arguments", str(error))
        except OSError as error:
            return self._error(name, "tool_error", str(error))
        payload = result.to_dict()
        text = json.dumps(payload, ensure_ascii=False)
        truncated = len(text) > MAX_TOOL_RESULT_CHARS
        if truncated:
            text = text[:MAX_TOOL_RESULT_CHARS] + "\n...[tool result truncated]"
        self.trace.record(
            "tool_call",
            name=name,
            arguments=self._arguments_summary(name, arguments),
            ok=payload.get("ok"),
            error=payload.get("error"),
            truncated=truncated,
        )
        return text

    def _handlers(self) -> dict[str, Callable[[dict[str, Any]], ToolResult]]:
        return {
            "list_files": self._list_files,
            "read_file": self._read_file,
            "search_text": self._search_text,
            "replace_text": self._replace_text,
            "apply_patch": self._apply_patch,
            "run_tests": self._run_tests,
            "generate_diff": self._generate_diff,
            "create_checkpoint": self._create_checkpoint,
        }

    def _list_files(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, {"glob", "max_files"}, set())
        return list_files(
            self.repository,
            glob=str(arguments.get("glob", "**/*")),
            max_files=int(arguments.get("max_files", 500)),
        )

    def _read_file(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, {"path", "max_bytes"}, {"path"})
        path = str(arguments["path"])
        max_bytes = int(arguments.get("max_bytes", 20_000))
        if not 1 <= max_bytes <= 200_000:
            raise ValueError("max_bytes must be between 1 and 200000.")
        return read_file(self.repository, path, max_bytes=max_bytes)

    def _search_text(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, {"query", "glob", "regex", "max_matches"}, {"query"})
        return search_text(
            self.repository,
            str(arguments["query"]),
            glob=str(arguments.get("glob", "**/*.py")),
            regex=bool(arguments.get("regex", False)),
            max_matches=int(arguments.get("max_matches", 200)),
        )

    def _replace_text(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, {"path", "old", "new", "replace_all"}, {"path", "old", "new"})
        return replace_text(
            self.repository,
            str(arguments["path"]),
            str(arguments["old"]),
            str(arguments["new"]),
            replace_all=bool(arguments.get("replace_all", False)),
        )

    def _apply_patch(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, {"patch"}, {"patch"})
        return apply_patch(self.repository, str(arguments["patch"]))

    def _run_tests(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, set(), set())
        outcome = run_acceptance(self.repository, self.artifacts_dir, self.validation)
        if outcome.returncode is None and not outcome.timed_out:
            return ToolResult(
                "run_tests",
                False,
                error=ToolErrorInfo("validation_error", outcome.stderr),
            )
        return ToolResult("run_tests", True, data=outcome.to_dict())

    def _generate_diff(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, set(), set())
        return generate_diff(self.repository, self.snapshot)

    def _create_checkpoint(self, arguments: dict[str, Any]) -> ToolResult:
        self._expect(arguments, {"message"}, set())
        return create_checkpoint(
            self.repository,
            message=str(arguments.get("message", "Agent task checkpoint")),
        )

    @staticmethod
    def _expect(
        arguments: Mapping[str, Any],
        allowed: set[str],
        required: set[str],
    ) -> None:
        unexpected = set(arguments) - allowed
        if unexpected:
            raise ValueError(f"Unexpected arguments: {sorted(unexpected)}")
        missing = required - set(arguments)
        if missing:
            raise ValueError(f"Missing required arguments: {sorted(missing)}")

    def _error(self, name: str, code: str, message: str) -> str:
        self.trace.record(
            "tool_call",
            name=name,
            ok=False,
            error={"code": code, "message": message},
        )
        return json.dumps(
            {
                "tool": name,
                "ok": False,
                "data": None,
                "error": {"code": code, "message": message},
                "schema_version": 1,
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _arguments_summary(name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        if name == "apply_patch":
            patch = str(arguments.get("patch", ""))
            return {"patch_chars": len(patch)}
        return dict(arguments)
