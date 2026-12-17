"""Bounded, structured tools used by a migration task.

The functions in this module deliberately do not know anything about an LLM.  They
provide small, deterministic operations with explicit limits so that a future Agent
can call them without receiving an unstructured shell transcript.
"""

from __future__ import annotations

import base64
import binascii
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import tokenize
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from migration_agent.paths import is_link as _is_link
from migration_agent.scope import ScopeError, TaskScope, load_task_scope


class ToolError(Exception):
    """An invalid tool request or a safely contained execution failure."""

    def __init__(self, code: str, message: str, *, details: Mapping[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})


@dataclass(frozen=True)
class ToolErrorInfo:
    code: str
    message: str
    details: dict[str, object] = field(default_factory=dict)


@dataclass
class ToolResult:
    """Stable envelope returned by every public tool operation."""

    tool: str
    ok: bool
    data: dict[str, object] | None = None
    error: ToolErrorInfo | None = None
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


MAX_READ_BYTES = 1_000_000
MAX_INTERNAL_FILE_BYTES = 20_000_000
MAX_TASK_FILES = 20_000
MAX_SEARCH_MATCHES = 2_000
MAX_COMMAND_ARGS = 128
MAX_COMMAND_OUTPUT_BYTES = 2_000_000
PROTECTED_TEST_INFRASTRUCTURE = {
    "conftest.py",
    "pytest.ini",
    "pytest.py",
    "tox.ini",
    "setup.cfg",
    "sitecustomize.py",
    "usercustomize.py",
}
SENSITIVE_ENV_SUFFIXES = (
    "_API_KEY",
    "_ACCESS_KEY",
    "_CREDENTIALS",
    "_KEY",
    "_PASSWORD",
    "_PASSWD",
    "_SECRET",
    "_TOKEN",
)
# This is a fast denylist for validation subprocesses. New callers should prefer an
# allowlist; until then, project-specific credentials must be covered here.
SENSITIVE_ENV_PREFIXES = ("DEEPSEEK_", "MIGRATION_AGENT_")
SENSITIVE_ENV_NAMES = frozenset({"DATABASE_URL", "REDIS_URL", "PGPASSWORD"})


def _is_sensitive_env_name(name: str) -> bool:
    upper = name.upper()
    return (
        upper in SENSITIVE_ENV_NAMES
        or upper.startswith(SENSITIVE_ENV_PREFIXES)
        or upper.endswith(SENSITIVE_ENV_SUFFIXES)
    )


def sanitized_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a copy of an environment mapping without credential-like variables."""

    source = os.environ if env is None else env
    return {name: value for name, value in source.items() if not _is_sensitive_env_name(name)}


def _failure(tool: str, error: ToolError) -> ToolResult:
    return ToolResult(
        tool=tool,
        ok=False,
        error=ToolErrorInfo(error.code, error.message, error.details),
    )


def _success(tool: str, **data: object) -> ToolResult:
    return ToolResult(tool=tool, ok=True, data=data)


def _root(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    if not resolved.is_dir():
        raise ToolError("invalid_root", f"Directory does not exist: {resolved}")
    return resolved


def _task_scope(root: Path) -> TaskScope | None:
    """Load the recorded task scope; malformed metadata fails closed."""
    try:
        return load_task_scope(root)
    except ScopeError as error:
        raise ToolError("invalid_task_scope", str(error)) from error


def _safe_path(root: Path, relative: str, *, allow_missing: bool = False) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise ToolError("invalid_path", "A non-empty relative path is required.")
    # Patch and search paths are always POSIX-style relative paths, even on Windows.
    candidate_text = relative.replace("\\", "/")
    candidate = PurePosixPath(candidate_text)
    if candidate.is_absolute() or ".." in candidate.parts or ":" in candidate_text:
        raise ToolError("path_escape", f"Path must stay inside the task root: {relative}")
    target = (root / Path(*candidate.parts)).resolve()
    if not target.is_relative_to(root):
        raise ToolError("path_escape", f"Path must stay inside the task root: {relative}")
    current = root
    for part in candidate.parts:
        current = current / part
        if _is_link(current):
            raise ToolError("unsafe_path", f"Symlinks and junctions are not allowed: {relative}")
    if not allow_missing and not target.exists():
        raise ToolError("missing_path", f"File does not exist: {relative}")
    return target


def _read_bytes(path: Path, max_bytes: int) -> bytes:
    if not 1 <= max_bytes <= MAX_INTERNAL_FILE_BYTES:
        raise ToolError(
            "invalid_limit", f"max_bytes must be between 1 and {MAX_INTERNAL_FILE_BYTES}."
        )
    try:
        with path.open("rb") as stream:
            payload = stream.read(max_bytes + 1)
    except OSError as error:
        raise ToolError("read_error", f"Could not read {path.name}: {error}") from error
    if len(payload) > max_bytes:
        raise ToolError(
            "byte_limit",
            f"File exceeds the {max_bytes}-byte read limit.",
            details={"required_bytes_at_least": len(payload)},
        )
    return payload


def _read_source_bytes(path: Path) -> bytes:
    """Read a source file for paginated reads, bounded by the internal file cap."""

    try:
        size = path.stat().st_size
    except OSError as error:
        raise ToolError("read_error", f"Could not read {path.name}: {error}") from error
    if size > MAX_INTERNAL_FILE_BYTES:
        raise ToolError(
            "byte_limit",
            f"File exceeds the {MAX_INTERNAL_FILE_BYTES}-byte read limit.",
            details={"required_bytes_at_least": size},
        )
    try:
        return path.read_bytes()
    except OSError as error:
        raise ToolError("read_error", f"Could not read {path.name}: {error}") from error


def _truncate_encoded(text: str, encoding: str, max_bytes: int) -> tuple[str, int]:
    """Return a prefix whose encoded size does not exceed max_bytes."""

    encoded = text.encode(encoding)
    if len(encoded) <= max_bytes:
        return text, len(encoded)
    encoded = encoded[:max_bytes]
    while encoded:
        try:
            return encoded.decode(encoding), len(encoded)
        except UnicodeDecodeError:
            encoded = encoded[:-1]
    return "", 0


def _decode(payload: bytes) -> tuple[str, str]:
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(payload).readline)
        return payload.decode(encoding), encoding
    except (SyntaxError, UnicodeError, LookupError) as error:
        raise ToolError("decode_error", f"Could not decode source bytes: {error}") from error


def read_file(
    root: Path,
    relative: str,
    *,
    max_bytes: int = 200_000,
    offset: int = 0,
    allow_outside_scope: bool = False,
) -> ToolResult:
    """Read one file from a character offset with an encoded-content budget."""

    try:
        resolved_root = _root(root)
        if not 1 <= max_bytes <= MAX_READ_BYTES:
            raise ToolError("invalid_limit", f"max_bytes must be between 1 and {MAX_READ_BYTES}.")
        if not isinstance(offset, int) or offset < 0:
            raise ToolError("invalid_offset", "offset must be a non-negative integer.")
        target = _safe_path(resolved_root, relative)
        scope = _task_scope(resolved_root)
        normalized = relative.replace("\\", "/")
        if scope is not None and not allow_outside_scope and not scope.allows(normalized):
            raise ToolError(
                "path_out_of_scope",
                f"Path is outside the registered task scope: {normalized}",
                details={"path": normalized, "scope": scope.to_dict()},
            )
        if not target.is_file():
            raise ToolError("not_file", f"Path is not a regular file: {relative}")
        payload = _read_source_bytes(target)
        text, encoding = _decode(payload)
        total_chars = len(text)
        content = text[offset:] if offset < total_chars else ""
        content, content_bytes = _truncate_encoded(content, encoding, max_bytes)
        if not content and offset < total_chars:
            raise ToolError(
                "byte_limit",
                f"max_bytes={max_bytes} is too small for the next character.",
                details={"required_bytes_at_least": len(text[offset].encode(encoding))},
            )
        next_offset = offset + len(content)
        return _success(
            "read_file",
            path=relative.replace("\\", "/"),
            content=content,
            encoding=encoding,
            byte_count=len(payload),
            content_bytes=content_bytes,
            sha256=hashlib.sha256(payload).hexdigest(),
            content_offset=offset,
            total_chars=total_chars,
            next_offset=next_offset if next_offset < total_chars else None,
        )
    except ToolError as error:
        return _failure("read_file", error)


def _iter_files(root: Path, glob: str | None) -> list[Path]:
    paths: list[Path] = []
    for directory, directories, files in os.walk(root, followlinks=False):
        base = Path(directory)
        directories[:] = sorted(
            name
            for name in directories
            if not _is_link(base / name)
            and name
            not in {
                ".git",
                ".venv",
                "venv",
                "__pycache__",
                ".cache",
                ".pytest_cache",
                ".ruff_cache",
            }
        )
        for name in sorted(files):
            path = base / name
            if _is_link(path):
                continue
            relative = path.relative_to(root).as_posix()
            relative_path = PurePosixPath(relative)
            matches_glob = glob is None or relative_path.match(glob)
            if glob is not None and glob.startswith("**/"):
                matches_glob = matches_glob or relative_path.match(glob[3:])
            if matches_glob:
                paths.append(path)
                if len(paths) > MAX_TASK_FILES:
                    raise ToolError("file_limit", f"Task file scan exceeds {MAX_TASK_FILES} files.")
    return paths


def search_text(
    root: Path,
    query: str,
    *,
    glob: str | None = "**/*.py",
    regex: bool = False,
    max_matches: int = 200,
    max_file_bytes: int = 500_000,
    allow_outside_scope: bool = False,
) -> ToolResult:
    """Search source text and return bounded line/column/snippet matches."""

    try:
        resolved_root = _root(root)
        if not query:
            raise ToolError("invalid_query", "query must not be empty.")
        if not 1 <= max_matches <= MAX_SEARCH_MATCHES:
            raise ToolError(
                "invalid_limit", f"max_matches must be between 1 and {MAX_SEARCH_MATCHES}."
            )
        pattern = re.compile(query) if regex else None
        scope = _task_scope(resolved_root)
        matches: list[dict[str, object]] = []
        skipped: list[dict[str, object]] = []
        scope_excluded = 0
        for path in _iter_files(resolved_root, glob):
            relative = path.relative_to(resolved_root).as_posix()
            if scope is not None and not allow_outside_scope and not scope.allows(relative):
                scope_excluded += 1
                continue
            try:
                payload = _read_bytes(path, max_file_bytes)
                text, _ = _decode(payload)
            except ToolError as error:
                skipped.append({"path": relative, "reason": error.code})
                continue
            for line_number, line in enumerate(text.splitlines(), 1):
                found = pattern.search(line) if pattern else (query in line)
                if not found:
                    continue
                column = found.start() + 1 if pattern else line.index(query) + 1
                matches.append(
                    {"path": relative, "line": line_number, "column": column, "text": line}
                )
                if len(matches) >= max_matches:
                    return _success(
                        "search_text",
                        query=query,
                        regex=regex,
                        truncated=True,
                        matches=matches,
                        skipped=skipped,
                        scope_excluded=scope_excluded,
                    )
        return _success(
            "search_text",
            query=query,
            regex=regex,
            truncated=False,
            matches=matches,
            skipped=skipped,
            scope_excluded=scope_excluded,
        )
    except (ToolError, re.error) as error:
        if isinstance(error, re.error):
            error = ToolError("invalid_regex", str(error))
        return _failure("search_text", error)


def list_files(
    root: Path,
    *,
    glob: str = "**/*",
    max_files: int = 500,
) -> ToolResult:
    """List scoped repository files without reading their contents."""

    try:
        resolved_root = _root(root)
        if not isinstance(glob, str) or not glob.strip():
            raise ToolError("invalid_glob", "glob must be a non-empty string.")
        if not 1 <= max_files <= 2_000:
            raise ToolError("invalid_limit", "max_files must be between 1 and 2000.")
        scope = _task_scope(resolved_root)
        files: list[str] = []
        total = 0
        for path in _iter_files(resolved_root, glob):
            relative = path.relative_to(resolved_root).as_posix()
            if scope is not None and not scope.allows(relative):
                continue
            total += 1
            if len(files) < max_files:
                files.append(relative)
        return _success(
            "list_files",
            glob=glob,
            files=sorted(files),
            count=len(files),
            total_scoped=total,
            truncated=total > len(files),
            scope=scope.to_dict() if scope is not None else None,
        )
    except ToolError as error:
        return _failure("list_files", error)


@dataclass(frozen=True)
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class _PatchFile:
    old_path: str | None
    new_path: str | None
    hunks: tuple[_Hunk, ...]


def _patch_path(value: str) -> str | None:
    value = value.split("\t", 1)[0].strip()
    if value == "/dev/null":
        return None
    if value.startswith("a/") or value.startswith("b/"):
        value = value[2:]
    # A patch cannot name a Windows drive or use an escaping segment.
    candidate = PurePosixPath(value.replace("\\", "/"))
    if candidate.is_absolute() or ".." in candidate.parts or ":" in value or not value:
        raise ToolError("path_escape", f"Patch path is not a safe relative path: {value}")
    return "/".join(candidate.parts)


def _is_patch_file_header(lines: list[str], index: int) -> bool:
    return (
        index + 1 < len(lines)
        and lines[index].startswith("--- ")
        and lines[index + 1].startswith("+++ ")
    )


def _parse_patch(patch: str) -> tuple[_PatchFile, ...]:
    lines = patch.splitlines(keepends=True)
    if not lines:
        raise ToolError("invalid_patch", "Patch is empty.")
    files: list[_PatchFile] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("*** Begin Patch") or line.startswith("*** End Patch"):
            index += 1
            continue
        if not _is_patch_file_header(lines, index):
            index += 1
            continue
        old_path = _patch_path(line[4:])
        new_path = _patch_path(lines[index + 1][4:])
        if old_path is None and new_path is None:
            raise ToolError("invalid_patch", "A patch file cannot delete and add /dev/null.")
        index += 2
        hunks: list[_Hunk] = []
        while index < len(lines) and not _is_patch_file_header(lines, index):
            if not lines[index].startswith("@@ "):
                index += 1
                continue
            match = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", lines[index])
            if not match:
                raise ToolError("invalid_patch", f"Invalid hunk header: {lines[index].rstrip()}")
            old_start, old_count, new_start, new_count = match.groups()
            old_count = int(old_count or 1)
            new_count = int(new_count or 1)
            index += 1
            hunk_lines: list[str] = []
            old_seen = new_seen = 0
            while (
                index < len(lines)
                and not lines[index].startswith("@@ ")
                and not _is_patch_file_header(lines, index)
            ):
                hunk_line = lines[index]
                if hunk_line.startswith("\\ No newline at end of file"):
                    index += 1
                    continue
                if not hunk_line or hunk_line[0] not in " +-":
                    raise ToolError(
                        "invalid_patch",
                        "Hunk lines must begin with space, +, or -; "
                        f"offending line: {hunk_line.rstrip()!r}. "
                        "For small exact edits prefer replace_text.",
                    )
                hunk_lines.append(hunk_line)
                if hunk_line[0] in " -":
                    old_seen += 1
                if hunk_line[0] in " +":
                    new_seen += 1
                index += 1
            if old_seen != old_count or new_seen != new_count:
                suggested_header = f"@@ -{old_start},{old_seen} +{new_start},{new_seen} @@"
                raise ToolError(
                    "invalid_patch",
                    "Hunk line counts do not match the hunk header. "
                    f"Use: {suggested_header}; for small exact edits prefer replace_text.",
                    details={
                        "old_expected": old_count,
                        "old_seen": old_seen,
                        "new_expected": new_count,
                        "new_seen": new_seen,
                        "suggested_header": suggested_header,
                    },
                )
            hunks.append(
                _Hunk(int(old_start), old_count, int(new_start), new_count, tuple(hunk_lines))
            )
        if not hunks:
            raise ToolError("invalid_patch", "Each patch file needs at least one hunk.")
        if old_path is None:
            assert new_path is not None
        if new_path is None:
            assert old_path is not None
        files.append(_PatchFile(old_path, new_path, tuple(hunks)))
    if not files:
        raise ToolError(
            "invalid_patch",
            "No unified-diff file headers were found. Use '--- a/path', '+++ b/path', "
            "then '@@ -start,count +start,count @@'; for small exact edits prefer replace_text.",
        )
    return tuple(files)


def _apply_file_patch(
    root: Path,
    patch_file: _PatchFile,
    *,
    scope: TaskScope | None = None,
) -> tuple[str, bytes | None]:
    for candidate in (patch_file.old_path, patch_file.new_path):
        if candidate is None:
            continue
        if PurePosixPath(candidate).name in PROTECTED_TEST_INFRASTRUCTURE:
            raise ToolError(
                "test_infrastructure_change",
                f"Patches may not modify test infrastructure: {candidate}",
            )
        if scope is not None and not scope.allows(candidate):
            raise ToolError(
                "path_out_of_scope",
                f"Patch path is outside the registered task scope: {candidate}",
                details={"path": candidate, "scope": scope.to_dict()},
            )
    old_target = _safe_path(root, patch_file.old_path) if patch_file.old_path else None
    new_target = (
        _safe_path(root, patch_file.new_path, allow_missing=True) if patch_file.new_path else None
    )
    if old_target is not None and (not old_target.is_file() or _is_link(old_target)):
        raise ToolError(
            "invalid_target", f"Patch source is not a regular file: {patch_file.old_path}"
        )
    if new_target is not None:
        parent = new_target.parent
        if not parent.is_dir():
            raise ToolError(
                "missing_parent",
                f"Patch destination directory does not exist: {patch_file.new_path}",
            )
        if old_target is None and (new_target.exists() or new_target.is_symlink()):
            raise ToolError(
                "invalid_target",
                f"Patch creates a file that already exists: {patch_file.new_path}",
            )
    original = b"" if old_target is None else _read_bytes(old_target, MAX_READ_BYTES)
    text, encoding = _decode(original) if original else ("", "utf-8")
    source_lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    output: list[str] = []
    cursor = 0
    for hunk in patch_file.hunks:
        start = hunk.old_start if hunk.old_count == 0 else max(hunk.old_start - 1, 0)
        if start < cursor or start > len(source_lines):
            raise ToolError("patch_mismatch", f"Hunk starts outside {patch_file.old_path}.")
        output.extend(source_lines[cursor:start])
        cursor = start
        for line in hunk.lines:
            marker, content = line[0], line[1:]
            if marker == " ":
                if cursor >= len(source_lines) or source_lines[cursor].rstrip(
                    "\r\n"
                ) != content.rstrip("\r\n"):
                    raise ToolError(
                        "patch_mismatch", f"Context does not match {patch_file.old_path}."
                    )
                output.append(source_lines[cursor])
                cursor += 1
            elif marker == "-":
                if cursor >= len(source_lines) or source_lines[cursor].rstrip(
                    "\r\n"
                ) != content.rstrip("\r\n"):
                    raise ToolError(
                        "patch_mismatch", f"Removal does not match {patch_file.old_path}."
                    )
                cursor += 1
            else:
                output.append(content.rstrip("\r\n") + newline)
    output.extend(source_lines[cursor:])
    new_bytes = "".join(output).encode(encoding)
    target = new_target or old_target
    assert target is not None
    return target.relative_to(root).as_posix(), None if new_target is None else new_bytes


def apply_patch(root: Path, patch: str) -> ToolResult:
    """Validate and apply a small unified diff, refusing unsafe paths and mismatches."""

    try:
        resolved_root = _root(root)
        if not _is_task_repository(resolved_root):
            raise ToolError(
                "not_task_repository", "Patches can only be applied to a managed task copy."
            )
        patch_files = _parse_patch(patch)
        scope = _task_scope(resolved_root)
        changes: list[tuple[Path, bytes | None, str]] = []
        seen: set[str] = set()
        for patch_file in patch_files:
            relative, payload = _apply_file_patch(resolved_root, patch_file, scope=scope)
            if relative in seen:
                raise ToolError(
                    "duplicate_path", f"Patch contains the file more than once: {relative}"
                )
            seen.add(relative)
            target = _safe_path(resolved_root, relative, allow_missing=True)
            if (
                patch_file.old_path is not None
                and patch_file.new_path is not None
                and patch_file.old_path != patch_file.new_path
            ):
                raise ToolError(
                    "unsupported_rename", "File renames are not supported by this patch tool."
                )
            changes.append((target, payload, relative))
        pending: list[tuple[Path, bytes | None, str, bytes | None, int | None]] = []
        for target, payload, relative in changes:
            if target.exists():
                original = _read_bytes(target, MAX_READ_BYTES)
                mode = stat.S_IMODE(target.stat().st_mode)
            else:
                original = None
                mode = None
            pending.append((target, payload, relative, original, mode))
        written: list[str] = []
        applied: list[tuple[str, Path, bytes | None, int | None]] = []
        for target, payload, relative, original, mode in pending:
            try:
                if payload is None:
                    if target.exists():
                        target.unlink()
                else:
                    target.parent.mkdir(parents=False, exist_ok=True)
                    file_mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o644
                    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
                    try:
                        with os.fdopen(fd, "wb") as stream:
                            stream.write(payload)
                        os.chmod(temporary, file_mode)
                        os.replace(temporary, target)
                    finally:
                        try:
                            if os.path.exists(temporary):
                                os.unlink(temporary)
                        except OSError:
                            pass
            except OSError as error:
                rollback_errors: list[str] = []
                for prev_relative, prev_target, prev_original, prev_mode in reversed(applied):
                    try:
                        if prev_original is None:
                            if prev_target.exists():
                                prev_target.unlink()
                        else:
                            prev_target.write_bytes(prev_original)
                            if prev_mode is not None:
                                os.chmod(prev_target, prev_mode)
                    except OSError as rollback_error:
                        rollback_errors.append(f"{prev_relative}: {rollback_error}")
                details: dict[str, object] = {"path": relative, "written": written}
                if rollback_errors:
                    details["rollback_errors"] = rollback_errors
                raise ToolError(
                    "write_error",
                    f"Could not write {relative}: {error}",
                    details=details,
                ) from error
            written.append(relative)
            applied.append((relative, target, original, mode))
        return _success("apply_patch", changed_files=[relative for _, _, relative in changes])
    except ToolError as error:
        return _failure("apply_patch", error)


def replace_text(
    root: Path,
    relative: str,
    old: str,
    new: str,
    *,
    replace_all: bool = False,
    allow_outside_scope: bool = False,
) -> ToolResult:
    """Replace exact text in a scoped task file atomically."""

    try:
        resolved_root = _root(root)
        if not _is_task_repository(resolved_root):
            raise ToolError(
                "not_task_repository",
                "Text replacements can only run in a managed task copy.",
            )
        normalized = relative.replace("\\", "/")
        target = _safe_path(resolved_root, normalized)
        scope = _task_scope(resolved_root)
        if scope is not None and not allow_outside_scope and not scope.allows(normalized):
            raise ToolError(
                "path_out_of_scope",
                f"Path is outside the registered task scope: {normalized}",
                details={"path": normalized, "scope": scope.to_dict()},
            )
        if PurePosixPath(normalized).name in PROTECTED_TEST_INFRASTRUCTURE:
            raise ToolError(
                "test_infrastructure_change",
                f"Replacements may not modify test infrastructure: {normalized}",
            )
        if not isinstance(old, str) or not old:
            raise ToolError("invalid_replacement", "old must be a non-empty string.")
        if not isinstance(new, str):
            raise ToolError("invalid_replacement", "new must be a string.")
        if old == new:
            raise ToolError("invalid_replacement", "old and new are identical.")
        if not target.is_file():
            raise ToolError("not_file", f"Path is not a regular file: {normalized}")
        payload = _read_bytes(target, MAX_READ_BYTES)
        text, encoding = _decode(payload)
        occurrences = text.count(old)
        if occurrences == 0:
            raise ToolError("text_not_found", f"Exact text was not found in {normalized}.")
        if occurrences > 1 and not replace_all:
            raise ToolError(
                "ambiguous_match",
                f"Exact text occurs {occurrences} times in {normalized}; "
                "include more context or set replace_all.",
                details={"occurrences": occurrences},
            )
        updated = text.replace(old, new, -1 if replace_all else 1)
        try:
            encoded = updated.encode(encoding)
        except UnicodeError as error:
            raise ToolError(
                "encode_error",
                f"Could not encode the replacement in {normalized}: {error}",
                details={"path": normalized},
            ) from error
        temporary: str | None = None
        try:
            mode = stat.S_IMODE(target.stat().st_mode)
            fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded)
            os.chmod(temporary, mode)
            os.replace(temporary, target)
        except OSError as error:
            raise ToolError(
                "write_error",
                f"Could not write {normalized}: {error}",
                details={"path": normalized},
            ) from error
        finally:
            if temporary is not None:
                try:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
                except OSError:
                    pass
        patch = "".join(
            difflib.unified_diff(
                text.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{normalized}",
                tofile=f"b/{normalized}",
            )
        )
        return _success(
            "replace_text",
            path=normalized,
            replacements=occurrences if replace_all else 1,
            changed_files=[normalized],
            patch=patch,
        )
    except ToolError as error:
        return _failure("replace_text", error)


def _truncate(data: bytes, max_bytes: int) -> tuple[str, bool]:
    truncated = len(data) > max_bytes
    payload = data[:max_bytes]
    return payload.decode("utf-8", errors="replace"), truncated


def _drain_output(stream, storage: bytearray, limit: int) -> None:
    while chunk := stream.read(8_192):
        remaining = limit + 1 - len(storage)
        if remaining > 0:
            storage.extend(chunk[:remaining])


def build_docker_validation_command(
    root: Path,
    command: Sequence[str],
    *,
    image: str = "migration-agent-runner:py312",
    container_name: str | None = None,
    memory: str = "1g",
    cpus: float = 1,
    pids_limit: int = 128,
    network: str = "none",
) -> list[str]:
    """Build the explicit Docker CLI invocation used by isolated validation."""

    resolved_root = _root(root)
    if not _is_task_repository(resolved_root):
        raise ToolError("not_task_repository", "Docker validation needs a managed task copy.")
    if "," in str(resolved_root):
        raise ToolError(
            "invalid_mount",
            "Docker bind-mount source cannot contain a comma.",
            details={"path": str(resolved_root)},
        )
    if not command or not all(isinstance(item, str) and item for item in command):
        raise ToolError("invalid_command", "command must contain non-empty arguments.")
    if len(command) > MAX_COMMAND_ARGS:
        raise ToolError("argument_limit", f"command cannot exceed {MAX_COMMAND_ARGS} arguments.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", image):
        raise ToolError("invalid_image", "image must be a simple Docker image reference.")
    if not re.fullmatch(r"[1-9][0-9]*(?:m|g)", memory):
        raise ToolError("invalid_memory", "memory must be a positive value such as 512m or 1g.")
    if not 0.1 <= cpus <= 4:
        raise ToolError("invalid_cpu_limit", "cpus must be between 0.1 and 4.")
    if not 16 <= pids_limit <= 1_024:
        raise ToolError("invalid_pids_limit", "pids_limit must be between 16 and 1024.")
    if network != "none":
        raise ToolError("invalid_network", "Validation containers must use network=none.")
    name = container_name or f"migration-agent-{uuid.uuid4().hex[:12]}"
    return [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--network",
        network,
        "--memory",
        memory,
        "--cpus",
        str(cpus),
        "--pids-limit",
        str(pids_limit),
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--user",
        "65534:65534",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,noexec,size=128m",
        "--mount",
        f"type=bind,source={resolved_root},target=/workspace,readonly",
        "--workdir",
        "/workspace",
        "--env",
        "PYTHONDONTWRITEBYTECODE=1",
        "--env",
        "PIP_NO_INDEX=1",
        image,
        *command,
    ]


def run_validation(
    root: Path,
    command: Sequence[str],
    *,
    timeout_seconds: float = 120,
    max_output_bytes: int = 200_000,
    env: Mapping[str, str | None] | None = None,
    strip_sensitive_env: bool = True,
) -> ToolResult:
    """Run one non-shell validation command inside the task root."""

    try:
        resolved_root = _root(root)
        if not _is_task_repository(resolved_root):
            raise ToolError(
                "not_task_repository", "Validation commands can only run in a managed task copy."
            )
        if not command or not all(isinstance(item, str) and item for item in command):
            raise ToolError(
                "invalid_command", "command must contain at least one non-empty argument."
            )
        if len(command) > MAX_COMMAND_ARGS:
            raise ToolError(
                "argument_limit", f"command cannot contain more than {MAX_COMMAND_ARGS} arguments."
            )
        if not 0.1 <= timeout_seconds <= 3_600:
            raise ToolError("invalid_timeout", "timeout_seconds must be between 0.1 and 3600.")
        if not 1 <= max_output_bytes <= MAX_COMMAND_OUTPUT_BYTES:
            raise ToolError(
                "invalid_limit",
                f"max_output_bytes must be between 1 and {MAX_COMMAND_OUTPUT_BYTES}.",
            )
        process_env = sanitized_env() if strip_sensitive_env else os.environ.copy()
        if env:
            for key, value in env.items():
                if value is None:
                    process_env.pop(str(key), None)
                else:
                    process_env[str(key)] = str(value)
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        process = subprocess.Popen(
            list(command),
            cwd=resolved_root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=process_env,
            shell=False,
            creationflags=creationflags,
            start_new_session=(os.name != "nt"),
        )
        stdout_buffer = bytearray()
        stderr_buffer = bytearray()
        readers = [
            threading.Thread(
                target=_drain_output,
                args=(process.stdout, stdout_buffer, max_output_bytes),
                daemon=True,
            ),
            threading.Thread(
                target=_drain_output,
                args=(process.stderr, stderr_buffer, max_output_bytes),
                daemon=True,
            ),
        ]
        for reader in readers:
            reader.start()
        timed_out = False
        try:
            process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == "nt":
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True,
                        timeout=10,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass
            else:
                try:
                    os.killpg(process.pid, 9)
                except ProcessLookupError:
                    pass
            if process.poll() is None:
                process.kill()
            process.wait()
        for reader in readers:
            # A descendant process can keep the pipe open after the direct child exits.
            reader.join(timeout=10)
        stdout = bytes(stdout_buffer)
        stderr = bytes(stderr_buffer)
        out_text, out_truncated = _truncate(stdout, max_output_bytes)
        err_text, err_truncated = _truncate(stderr, max_output_bytes)
        return _success(
            "run_validation",
            command=list(command),
            returncode=process.returncode,
            timed_out=timed_out,
            passed=process.returncode == 0 and not timed_out,
            stdout=out_text,
            stderr=err_text,
            stdout_truncated=out_truncated,
            stderr_truncated=err_truncated,
        )
    except (ToolError, OSError) as error:
        if isinstance(error, OSError):
            error = ToolError("spawn_error", str(error), details={"command": list(command)})
        return _failure("run_validation", error)


def run_docker_validation(
    root: Path,
    command: Sequence[str],
    *,
    image: str = "migration-agent-runner:py312",
    timeout_seconds: float = 300,
    max_output_bytes: int = 200_000,
    memory: str = "1g",
    cpus: float = 1,
    pids_limit: int = 128,
    network: str = "none",
) -> ToolResult:
    """Run validation in a no-network, read-only Docker container and retain artifacts.

    The task source is mounted read-only. A caller applies its reviewed patch before
    execution; test processes cannot rewrite that tree or access the host filesystem.
    """

    container_name = f"migration-agent-{uuid.uuid4().hex[:12]}"
    started_at = datetime.now(UTC)
    started = time.monotonic()
    root_path: Path | None = None
    managed_root = False
    artifact_dir: Path | None = None
    process: subprocess.Popen | None = None
    readers: list[threading.Thread] = []
    stdout_buffer = bytearray()
    stderr_buffer = bytearray()
    timed_out = False
    returncode: int | None = None
    code = "docker_error"
    message = "Docker execution failed."
    try:
        root_path = _root(root)
        if not _is_task_repository(root_path):
            raise ToolError(
                "not_task_repository", "Docker validation can only run in a managed task copy."
            )
        managed_root = True
        if not command or not all(isinstance(item, str) and item for item in command):
            raise ToolError("invalid_command", "command must contain non-empty arguments.")
        if not 0.1 <= timeout_seconds <= 3_600:
            raise ToolError("invalid_timeout", "timeout_seconds must be between 0.1 and 3600.")
        if not 1 <= max_output_bytes <= MAX_COMMAND_OUTPUT_BYTES:
            raise ToolError("invalid_limit", "max_output_bytes is outside the allowed range.")
        docker_command = build_docker_validation_command(
            root_path,
            command,
            image=image,
            container_name=container_name,
            memory=memory,
            cpus=cpus,
            pids_limit=pids_limit,
            network=network,
        )
        process = subprocess.Popen(
            docker_command,
            cwd=root_path,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            start_new_session=(os.name != "nt"),
        )
        readers = [
            threading.Thread(
                target=_drain_output,
                args=(process.stdout, stdout_buffer, max_output_bytes),
                daemon=True,
            ),
            threading.Thread(
                target=_drain_output,
                args=(process.stderr, stderr_buffer, max_output_bytes),
                daemon=True,
            ),
        ]
        for reader in readers:
            reader.start()
        try:
            returncode = process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                subprocess.run(
                    ["docker", "rm", "--force", container_name],
                    capture_output=True,
                    timeout=15,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                process.kill()
            try:
                returncode = process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                returncode = process.poll()
        for reader in readers:
            reader.join(timeout=10)
        code = "ok"
        message = "Docker validation finished."
    except ToolError as error:
        code = error.code
        message = error.message
    except FileNotFoundError:
        code = "docker_unavailable"
        message = "Docker CLI is not installed or is not available on PATH."
    except subprocess.TimeoutExpired:
        code = "docker_cleanup_timeout"
        message = "Timed out while asking Docker to stop the validation container."
    except OSError as error:
        code = "docker_spawn_error"
        message = str(error)
    finally:
        if root_path is not None and managed_root:
            artifact_dir = root_path.parent / "artifacts" / container_name
            try:
                artifact_dir.mkdir(parents=True, exist_ok=True)
                stdout_text, stdout_truncated = _truncate(bytes(stdout_buffer), max_output_bytes)
                stderr_text, stderr_truncated = _truncate(bytes(stderr_buffer), max_output_bytes)
                duration = round(time.monotonic() - started, 3)
                passed = code == "ok" and returncode == 0 and not timed_out
                (artifact_dir / "stdout.log").write_text(stdout_text, encoding="utf-8")
                (artifact_dir / "stderr.log").write_text(stderr_text, encoding="utf-8")
                record = {
                    "schema_version": 1,
                    "container": container_name,
                    "image": image,
                    "command": list(command),
                    "started_at": started_at.isoformat(),
                    "duration_seconds": duration,
                    "returncode": returncode,
                    "timed_out": timed_out,
                    "passed": passed,
                    "error": None if code == "ok" else {"code": code, "message": message},
                    "limits": {
                        "network": network,
                        "memory": memory,
                        "cpus": cpus,
                        "pids": pids_limit,
                        "read_only_root_and_source": True,
                    },
                    "stdout_truncated": stdout_truncated,
                    "stderr_truncated": stderr_truncated,
                }
                (artifact_dir / "result.json").write_text(
                    json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            except OSError as error:
                code = "artifact_write_error"
                message = f"Could not save Docker validation artifacts: {error}"

    if artifact_dir is None:
        return _failure("run_docker_validation", ToolError(code, message))
    result_path = artifact_dir / "result.json"
    if not result_path.is_file():
        return _failure("run_docker_validation", ToolError(code, message))
    result_record = json.loads(result_path.read_text(encoding="utf-8"))
    result_record["stdout"] = (artifact_dir / "stdout.log").read_text(encoding="utf-8")
    result_record["stderr"] = (artifact_dir / "stderr.log").read_text(encoding="utf-8")
    return _success(
        "run_docker_validation",
        **result_record,
        artifact_directory=str(artifact_dir),
    )


@dataclass(frozen=True)
class FileSnapshot:
    files: dict[str, str]
    contents: dict[str, bytes] = field(repr=False)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "files": dict(self.files),
            "contents": {
                name: base64.b64encode(payload).decode("ascii")
                for name, payload in self.contents.items()
            },
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> FileSnapshot:
        if not isinstance(data, dict) or data.get("schema_version") != 1:
            raise ToolError("invalid_snapshot", "Unsupported snapshot schema.")
        files = data.get("files")
        contents = data.get("contents")
        if not isinstance(files, dict) or not isinstance(contents, dict):
            raise ToolError("invalid_snapshot", "Snapshot files and contents must be objects.")
        if set(files) != set(contents):
            raise ToolError("invalid_snapshot", "Snapshot file index does not match contents.")

        decoded: dict[str, bytes] = {}
        for name, encoded in contents.items():
            if not isinstance(name, str) or not isinstance(encoded, str):
                raise ToolError("invalid_snapshot", "Snapshot entries must be strings.")
            candidate = PurePosixPath(name)
            if candidate.is_absolute() or ".." in candidate.parts:
                raise ToolError("invalid_snapshot", f"Unsafe snapshot path: {name}")
            if not isinstance(files.get(name), str):
                raise ToolError("invalid_snapshot", f"Missing snapshot hash for {name}")
            try:
                payload = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as error:
                raise ToolError(
                    "invalid_snapshot", f"Invalid snapshot content for {name}"
                ) from error
            if hashlib.sha256(payload).hexdigest() != files[name]:
                raise ToolError("invalid_snapshot", f"Snapshot hash mismatch for {name}")
            decoded[name] = payload

        if len(decoded) > MAX_TASK_FILES:
            raise ToolError("invalid_snapshot", "Snapshot exceeds the file limit.")
        if sum(len(payload) for payload in decoded.values()) > MAX_INTERNAL_FILE_BYTES:
            raise ToolError("invalid_snapshot", "Snapshot exceeds the byte limit.")
        return cls(files=dict(files), contents=decoded)


def save_snapshot(path: Path, snapshot: FileSnapshot) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(snapshot.to_dict(), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_snapshot(path: Path) -> FileSnapshot:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ToolError("invalid_snapshot", f"Could not load snapshot {path}: {error}") from error
    return FileSnapshot.from_dict(data)


def capture_snapshot(
    root: Path, *, max_files: int = MAX_TASK_FILES, max_bytes: int = 20_000_000
) -> FileSnapshot:
    """Capture regular files for deterministic before/after diffs."""

    resolved_root = _root(root)
    contents: dict[str, bytes] = {}
    total = 0
    for path in _iter_files(resolved_root, None):
        relative = path.relative_to(resolved_root).as_posix()
        if len(contents) >= max_files:
            raise ToolError("file_limit", f"Snapshot exceeds {max_files} files.")
        payload = _read_bytes(path, max_bytes)
        total += len(payload)
        if total > max_bytes:
            raise ToolError("byte_limit", f"Snapshot exceeds {max_bytes} bytes.")
        contents[relative] = payload
    hashes = {name: hashlib.sha256(payload).hexdigest() for name, payload in contents.items()}
    return FileSnapshot(hashes, contents)


def generate_diff(root: Path, before: FileSnapshot, *, context_lines: int = 3) -> ToolResult:
    """Generate a unified diff against a captured snapshot, including new/deleted files."""

    try:
        if context_lines < 0 or context_lines > 20:
            raise ToolError("invalid_limit", "context_lines must be between 0 and 20.")
        resolved_root = _root(root)
        after = capture_snapshot(resolved_root)
        names = sorted(set(before.contents) | set(after.contents))
        patches: list[str] = []
        changed_files: list[str] = []
        for name in names:
            old = (
                before.contents.get(name, b"")
                .decode("utf-8", errors="replace")
                .splitlines(keepends=True)
            )
            new = (
                after.contents.get(name, b"")
                .decode("utf-8", errors="replace")
                .splitlines(keepends=True)
            )
            if old == new and (name in before.contents) == (name in after.contents):
                continue
            changed_files.append(name)
            patches.extend(
                difflib.unified_diff(
                    old, new, fromfile=f"a/{name}", tofile=f"b/{name}", n=context_lines
                )
            )
        return _success("generate_diff", changed_files=changed_files, patch="".join(patches))
    except ToolError as error:
        return _failure("generate_diff", error)


TASK_EXCLUDES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "work",
    "artifacts",
    "build",
    "dist",
}


def _git(directory: Path, *arguments: str, timeout: float = 30) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise ToolError(
            "git_unavailable", "Git is not installed or is not available on PATH."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise ToolError("git_timeout", "Git did not finish within the allowed time.") from error
    if result.returncode:
        raise ToolError("git_error", result.stderr.strip() or "Git command failed.")
    return result.stdout.strip()


def _is_task_repository(root: Path) -> bool:
    return (root / ".git").exists() and (root.parent / "task.json").is_file()


def _normalize_core_files(
    source_root: Path,
    core_files: Sequence[str] | None,
    scope: TaskScope | None,
) -> tuple[str, ...]:
    normalized: list[str] = []
    for value in core_files or ():
        candidate = PurePosixPath(str(value).replace("\\", "/"))
        text = candidate.as_posix()
        if candidate.is_absolute() or ".." in candidate.parts or ":" in text or not text:
            raise ToolError("invalid_core_file", f"Invalid core file path: {value}")
        if scope is not None and not scope.allows(text):
            raise ToolError(
                "core_file_out_of_scope",
                f"Core file is outside the registered task scope: {text}",
                details={"path": text, "scope": scope.to_dict()},
            )
        source_file = source_root / Path(*candidate.parts)
        if not source_file.is_file() or _is_link(source_file):
            raise ToolError("missing_core_file", f"Core file does not exist: {text}")
        if text not in normalized:
            normalized.append(text)
    return tuple(normalized)


def _task_directory_name(value: str | None) -> str:
    if value is None:
        return uuid.uuid4().hex
    try:
        uuid.UUID(value)
    except (AttributeError, ValueError) as error:
        raise ToolError("invalid_task_id", "task_id must be a UUID string.") from error
    return value


def create_task_workspace(
    source: Path,
    workspace_root: Path,
    *,
    scope: TaskScope | None = None,
    source_commit: str | None = None,
    core_files: Sequence[str] | None = None,
    task_id: str | None = None,
) -> ToolResult:
    """Copy a repository into a managed task directory and create its baseline commit."""

    task_dir: Path | None = None
    created_dir = False
    try:
        source_root = _root(source)
        selected_core_files = _normalize_core_files(source_root, core_files, scope)
        tasks_root = workspace_root.expanduser().resolve()
        if tasks_root == source_root or tasks_root.is_relative_to(source_root):
            raise ToolError(
                "unsafe_workspace", "Task workspaces must be outside the source repository."
            )
        tasks_root.mkdir(parents=True, exist_ok=True)
        task_id = _task_directory_name(task_id)
        target_dir = tasks_root / task_id
        try:
            target_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError as error:
            raise ToolError(
                "workspace_exists", f"Task workspace already exists: {target_dir}"
            ) from error
        task_dir = target_dir
        created_dir = True
        repository = task_dir / "repo"
        repository.mkdir()
        total_bytes = 0
        file_count = 0
        for directory, directories, files in os.walk(source_root, followlinks=False):
            base = Path(directory)
            relative_dir = base.relative_to(source_root)
            directories[:] = sorted(
                name
                for name in directories
                if name not in TASK_EXCLUDES and not _is_link(base / name)
            )
            destination_dir = repository / relative_dir
            destination_dir.mkdir(parents=True, exist_ok=True)
            for name in sorted(files):
                source_file = base / name
                if _is_link(source_file) or not source_file.is_file():
                    continue
                file_count += 1
                if file_count > MAX_TASK_FILES:
                    raise ToolError(
                        "file_limit",
                        f"Source repository exceeds {MAX_TASK_FILES:,} copied files.",
                    )
                try:
                    size = source_file.stat().st_size
                except OSError as error:
                    raise ToolError(
                        "copy_error",
                        f"Could not inspect {source_file.name}: {error}",
                        details={"path": str(source_file)},
                    ) from error
                if size > MAX_INTERNAL_FILE_BYTES:
                    raise ToolError(
                        "byte_limit",
                        f"Source file exceeds {MAX_INTERNAL_FILE_BYTES:,} bytes.",
                        details={"path": str(source_file), "required_bytes": size},
                    )
                total_bytes += size
                if total_bytes > 1_000_000_000:
                    raise ToolError(
                        "byte_limit", "Source repository exceeds 1,000,000,000 copied bytes."
                    )
                shutil.copyfile(source_file, destination_dir / name)
        metadata = {
            "task_id": task_id,
            "source": str(source_root),
            "source_commit": source_commit,
            "repository": "repo",
            "copy_mode": "full",
            "scope": scope.to_dict() if scope is not None else None,
            "core_files": list(selected_core_files),
        }
        (task_dir / "task.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _git(repository, "init", "--quiet", "--initial-branch=main")
        _git(repository, "config", "user.name", "Migration Agent")
        _git(repository, "config", "user.email", "migration-agent@localhost")
        _git(repository, "config", "core.autocrlf", "false")
        _git(repository, "add", "--all", "--force")
        _git(repository, "commit", "--quiet", "-m", "Initial isolated task snapshot")
        checkpoint = _git(repository, "rev-parse", "HEAD")
        return _success(
            "create_task_workspace",
            task_id=task_id,
            source=str(source_root),
            task_directory=str(task_dir),
            repository=str(repository),
            initial_checkpoint=checkpoint,
            copied_files=file_count,
            copied_bytes=total_bytes,
        )
    except ToolError as error:
        if created_dir and task_dir is not None:
            shutil.rmtree(task_dir, ignore_errors=True)
        return _failure("create_task_workspace", error)
    except OSError as error:
        if created_dir and task_dir is not None:
            shutil.rmtree(task_dir, ignore_errors=True)
        return _failure("create_task_workspace", ToolError("copy_error", str(error)))


def create_checkpoint(
    repository: Path, *, message: str = "Migration task checkpoint"
) -> ToolResult:
    """Commit the current task copy as a local recovery point."""

    try:
        root = _root(repository)
        if not _is_task_repository(root):
            raise ToolError("not_task_repository", "Repository is not a managed task copy.")
        if not message.strip() or len(message) > 200:
            raise ToolError(
                "invalid_message", "Checkpoint message must contain 1 to 200 characters."
            )
        _git(root, "add", "--all", "--force")
        status = _git(root, "status", "--porcelain")
        if status:
            _git(root, "commit", "--quiet", "-m", message)
        checkpoint = _git(root, "rev-parse", "HEAD")
        return _success("create_checkpoint", checkpoint=checkpoint, changed=bool(status))
    except ToolError as error:
        return _failure("create_checkpoint", error)


def restore_checkpoint(repository: Path, checkpoint: str) -> ToolResult:
    """Restore only a managed task copy to one of its existing checkpoints."""

    try:
        root = _root(repository)
        if not _is_task_repository(root):
            raise ToolError("not_task_repository", "Repository is not a managed task copy.")
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", checkpoint):
            raise ToolError("invalid_checkpoint", "checkpoint must be a hexadecimal Git commit id.")
        resolved = _git(root, "rev-parse", "--verify", f"{checkpoint}^{{commit}}")
        _git(root, "reset", "--hard", resolved)
        _git(root, "clean", "-fdx")
        return _success("restore_checkpoint", checkpoint=resolved)
    except ToolError as error:
        return _failure("restore_checkpoint", error)
