"""Read-only directory browsing for the task-creation path picker.

Only entry names are exposed; file contents are never read. Access is bounded by
``MIGRATION_AGENT_ALLOWED_ROOTS`` when configured, otherwise by the current user's
home directory. All paths are resolved before use so ``..`` and symlinks cannot
escape the allowed boundary.
"""

from __future__ import annotations

import os
from pathlib import Path

from migration_agent.api.errors import ApiError
from migration_agent.api.security import ALLOWED_ROOTS_ENV

HIDDEN_DIRS = frozenset({".git", ".venv", ".cache", "__pycache__", "node_modules"})


def _configured_roots() -> list[Path]:
    raw = os.environ.get(ALLOWED_ROOTS_ENV, "").strip()
    roots = [
        Path(part.strip()).expanduser().resolve() for part in raw.split(os.pathsep) if part.strip()
    ]
    if roots:
        return roots
    return [Path.home().resolve()]


def _within(path: Path, roots: list[Path]) -> bool:
    return any(path == root or path.is_relative_to(root) for root in roots)


def browse(path: str | None) -> dict[str, object]:
    """List immediate child directories and file names of ``path`` within the allowed boundary.

    An empty ``path`` returns the allowed roots (or the home directory), which
    gives the UI a safe starting point.
    """
    roots = _configured_roots()

    if not path or not path.strip():
        return {
            "path": "",
            "roots": [str(root) for root in roots],
            "directories": [],
            "files": [],
        }

    try:
        resolved = Path(path).expanduser().resolve()
    except (OSError, RuntimeError) as error:
        raise ApiError(422, "invalid_path", "path could not be resolved") from error

    if not _within(resolved, roots):
        raise ApiError(422, "path_not_allowed", "path is outside the allowed roots")

    if not resolved.exists() or not resolved.is_dir():
        raise ApiError(422, "invalid_path", "path is not an existing directory")

    try:
        children = [child for child in resolved.iterdir() if not child.is_symlink()]
        directories = sorted(
            child.name for child in children if child.is_dir() and child.name not in HIDDEN_DIRS
        )
        files = sorted(child.name for child in children if child.is_file())
    except OSError as error:
        raise ApiError(422, "invalid_path", "directory could not be read") from error

    return {
        "path": str(resolved),
        "roots": [str(root) for root in roots],
        "directories": directories,
        "files": files,
    }
