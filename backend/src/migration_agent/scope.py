"""Path scope recorded with a task copy and enforced by tools."""

from __future__ import annotations

import json
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any


class ScopeError(ValueError):
    """A task scope pattern or metadata value is invalid."""


def _normalize_pattern(pattern: str) -> str:
    if not isinstance(pattern, str):
        raise ScopeError("Scope patterns must be strings.")
    value = pattern.strip().replace("\\", "/")
    if value.startswith("./"):
        value = value[2:]
    if not value:
        raise ScopeError("Scope patterns cannot be empty.")
    candidate = PurePosixPath(value)
    if candidate.is_absolute() or ".." in candidate.parts or ":" in value:
        raise ScopeError(f"Scope pattern must be a safe relative pattern: {pattern}")
    if value.endswith("/"):
        value += "**"
    return value


@dataclass(frozen=True)
class TaskScope:
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "include", tuple(_normalize_pattern(item) for item in self.include)
        )
        object.__setattr__(
            self, "exclude", tuple(_normalize_pattern(item) for item in self.exclude)
        )

    def allows(self, relative: str) -> bool:
        path = PurePosixPath(str(relative).replace("\\", "/")).as_posix()
        if path.startswith("./"):
            path = path[2:]
        if self.include and not any(fnmatchcase(path, item) for item in self.include):
            return False
        return not any(fnmatchcase(path, item) for item in self.exclude)

    def to_dict(self) -> dict[str, list[str]]:
        return {"include": list(self.include), "exclude": list(self.exclude)}

    @classmethod
    def from_dict(cls, value: Any) -> TaskScope:
        if not isinstance(value, dict):
            raise ScopeError("scope must be a JSON object.")
        include = value.get("include", [])
        exclude = value.get("exclude", [])
        if not isinstance(include, list) or not isinstance(exclude, list):
            raise ScopeError("scope.include and scope.exclude must be arrays.")
        return cls(include=tuple(include), exclude=tuple(exclude))


def load_task_scope(root: Path) -> TaskScope | None:
    """Read the scope recorded next to a managed task repository."""

    metadata_path = root.parent / "task.json"
    if not metadata_path.is_file():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        scope = metadata.get("scope")
        return TaskScope.from_dict(scope) if scope is not None else None
    except (OSError, json.JSONDecodeError, ScopeError):
        return None
