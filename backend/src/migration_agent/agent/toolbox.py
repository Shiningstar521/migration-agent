"""JSON tool schemas and bounded dispatch for the migration agent."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from migration_agent.agent.trace import TraceRecorder
from migration_agent.agent.validation import (
    ValidationConfig,
    ValidationRunner,
    run_acceptance,
)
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
MAX_TRACE_ARGUMENT_CHARS = 500


def _bounded_tool_text(
    name: str,
    payload: dict[str, Any],
) -> tuple[str, bool]:
    """Return valid JSON under the result budget, preserving a useful excerpt."""

    text = json.dumps(payload, ensure_ascii=False)
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return text, False
    data = dict(payload.get("data") or {})
    envelope: dict[str, Any] = {
        "tool": payload.get("tool", name),
        "ok": payload.get("ok", True),
        "error": payload.get("error"),
        "schema_version": payload.get("schema_version", 1),
        "truncated": True,
        "data": data,
    }
    note = "Result exceeded the 20,000-character budget; request a smaller range."
    if name == "read_file" and isinstance(data.get("content"), str):
        budget = max(1_000, MAX_TOOL_RESULT_CHARS - 4_000)
        content = data["content"]
        data["content"] = content[:budget]
        data["content_truncated"] = len(content) > budget
        data["content_bytes"] = len(data["content"].encode(str(data.get("encoding", "utf-8"))))
        offset = int(data.get("content_offset", 0))
        total = int(data.get("total_chars", len(content) + offset))
        next_offset = offset + len(data["content"])
        data["next_offset"] = next_offset if next_offset < total else None
        data["note"] = f"{note} Continue with offset=next_offset."
    elif name == "run_tests":
        budget = max(1_000, (MAX_TOOL_RESULT_CHARS - 4_000) // 2)
        stdout = str(data.get("stdout", ""))
        stderr = str(data.get("stderr", ""))
        data["stdout"] = stdout[-budget:]
        data["stderr"] = stderr[-budget:]
        data["stdout_truncated"] = len(stdout) > budget
        data["stderr_truncated"] = len(stderr) > budget
        data["note"] = f"{note} stdout/stderr show their tails."
    elif name == "search_text":
        matches = data.get("matches")
        if isinstance(matches, list):
            data["matches"] = matches
            while (
                data["matches"]
                and len(json.dumps(envelope, ensure_ascii=False)) > MAX_TOOL_RESULT_CHARS
            ):
                data["matches"] = data["matches"][: max(0, len(data["matches"]) // 2)]
            data["returned_matches"] = len(data["matches"])
            data["note"] = f"{note} Refine the query for more matches."
    elif name == "generate_diff":
        budget = max(1_000, MAX_TOOL_RESULT_CHARS - 4_000)
        patch = str(data.get("patch", ""))
        data["patch"] = patch[:budget]
        data["patch_truncated"] = len(patch) > budget
        data["note"] = note
    elif name == "list_files":
        files = data.get("files")
        if isinstance(files, list):
            data["files"] = files
            while (
                data["files"]
                and len(json.dumps(envelope, ensure_ascii=False)) > MAX_TOOL_RESULT_CHARS
            ):
                data["files"] = data["files"][: max(0, len(data["files"]) // 2)]
            data["returned_files"] = len(data["files"])
            data["note"] = f"{note} Use a narrower glob."
    else:
        for key, value in list(data.items()):
            if isinstance(value, str) and len(value) > 2_000:
                data[key] = value[:2_000]
                data[f"{key}_truncated"] = True
            elif isinstance(value, list) and len(value) > 100:
                data[key] = value[:100]
                data[f"{key}_truncated"] = True
        data["note"] = note
    text = json.dumps(envelope, ensure_ascii=False)
    if len(text) > MAX_TOOL_RESULT_CHARS:
        fallback = {
            "tool": envelope["tool"],
            "ok": envelope["ok"],
            "error": envelope["error"],
            "schema_version": envelope["schema_version"],
            "truncated": True,
            "data": {"truncated": True, "note": note},
        }
        text = json.dumps(fallback, ensure_ascii=False)
    return text, True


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
            "summary": {
                "type": "string",
                "description": "用简体中文写一句话概述本次迁移。",
            },
            "files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "仓库相对文件路径，保留原始路径文本。",
            },
            "steps": {
                "type": "array",
                "items": {"type": "string"},
                "description": "用简体中文描述每一步具体迁移操作，代码标识符保留原文。",
            },
            "validation": {
                "type": "string",
                "description": "用简体中文说明验收方式，命令保留原文。",
            },
            "risks": {
                "type": "array",
                "items": {"type": "string"},
                "description": "用简体中文描述主要风险，技术术语保留原文。",
            },
        },
        "required": ["summary", "files", "steps", "validation", "risks"],
        "additionalProperties": False,
    },
)


READ_FILE_SCHEMA = _function(
    "read_file",
    (
        "Read a UTF-8 text file inside the task repository. The returned content is "
        "limited to max_bytes (default 200000) and may be truncated further to the "
        "tool-result budget; use offset=next_offset to continue. offset is a character "
        "offset in the decoded file."
    ),
    {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Repository-relative file path."},
            "max_bytes": {"type": "integer", "minimum": 1, "maximum": 200000},
            "offset": {"type": "integer", "minimum": 0},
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
        validate: ValidationRunner | None = None,
    ):
        self.repository = repository
        self.validation = validation
        self.artifacts_dir = artifacts_dir
        self.snapshot = snapshot
        self.trace = trace
        self.validate = validate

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
        text, truncated = _bounded_tool_text(name, payload)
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
        self._expect(arguments, {"path", "max_bytes", "offset"}, {"path"})
        path = str(arguments["path"])
        max_bytes = int(arguments.get("max_bytes", 200_000))
        offset = int(arguments.get("offset", 0))
        if not 1 <= max_bytes <= 200_000:
            raise ValueError("max_bytes must be between 1 and 200000.")
        if offset < 0:
            raise ValueError("offset must be non-negative.")
        return read_file(self.repository, path, max_bytes=max_bytes, offset=offset)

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
        if self.validate is not None:
            outcome = self.validate(self.repository, self.artifacts_dir)
        else:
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
        if name == "replace_text":
            return {
                "path": arguments.get("path"),
                "old_chars": len(str(arguments.get("old", ""))),
                "new_chars": len(str(arguments.get("new", ""))),
                "replace_all": bool(arguments.get("replace_all", False)),
            }
        summary: dict[str, Any] = {}
        for key, value in arguments.items():
            if isinstance(value, str) and len(value) > MAX_TRACE_ARGUMENT_CHARS:
                summary[key] = f"<{len(value)} chars>"
            else:
                summary[key] = value
        return summary
