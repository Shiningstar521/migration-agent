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
from migration_agent.paths import is_link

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


def browse(path: str | None, *, include_hidden: bool = False) -> dict[str, object]:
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
        children = [child for child in resolved.iterdir() if not is_link(child)]
        directories = sorted(
            child.name
            for child in children
            if child.is_dir() and child.name not in HIDDEN_DIRS and not child.name.startswith(".")
        )
        files = sorted(
            child.name
            for child in children
            if child.is_file() and (include_hidden or not child.name.startswith("."))
        )
    except OSError as error:
        raise ApiError(422, "invalid_path", "directory could not be read") from error

    return {
        "path": str(resolved),
        "roots": [str(root) for root in roots],
        "directories": directories,
        "files": files,
    }


MAX_RESOLVE_DEPTH = 12
MAX_RESOLVE_DIRS = 20_000


def resolve_picked(
    name: str,
    samples: list[str],
    *,
    kind: str = "dir",
    file_size: int | None = None,
) -> dict[str, object]:
    """Resolve a native picker selection to an absolute path inside the allowed roots.

    Browsers hide absolute paths for security, so the client sends only the picked
    entry's ``name`` plus a fingerprint of relative child names (dirs) or the file
    name and size. We walk the allowed roots and return every candidate that
    matches, letting the UI disambiguate when a name is not unique.
    """
    roots = _configured_roots()
    wanted_name = Path(name).name
    if not wanted_name:
        raise ApiError(422, "invalid_path", "name must not be empty")

    # Browser paths use forward slashes; normalize and reject traversal.
    relative_samples: list[Path] = []
    for item in samples:
        parts = [part for part in item.replace("\\", "/").split("/") if part not in {"", ".", ".."}]
        if parts:
            relative_samples.append(Path(*parts))

    # (candidate path, depth from its root) — shallower matches win so generated
    # artifact copies do not outrank the canonical source tree.
    candidates: list[tuple[str, int]] = []

    for root in roots:
        if not root.is_dir():
            continue
        visited = 0
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = [
                child
                for child in dirnames
                if child not in HIDDEN_DIRS and not is_link(current / child)
            ]
            visited += 1
            if visited > MAX_RESOLVE_DIRS:
                break

            depth = len(current.relative_to(root).parts) if current != root else 0
            if depth >= MAX_RESOLVE_DEPTH:
                dirnames[:] = []
                continue

            if kind == "dir":
                if current.name != wanted_name:
                    continue
                # A fingerprint matches when every sampled relative path exists under
                # this candidate. With no samples, fall back to name-only matching.
                if relative_samples and not all(
                    (current / sample).exists() for sample in relative_samples
                ):
                    continue
                resolved = str(current)
            else:
                if wanted_name not in filenames:
                    continue
                picked = current / wanted_name
                if is_link(picked):
                    continue
                if file_size is not None:
                    try:
                        if picked.stat().st_size != file_size:
                            continue
                    except OSError:
                        continue
                resolved = str(picked)

            try:
                resolved_path = Path(resolved).resolve()
            except (OSError, RuntimeError):
                continue
            if not _within(resolved_path, roots):
                continue
            resolved = str(resolved_path)

            if all(resolved != existing for existing, _ in candidates):
                candidates.append((resolved, depth))

    if not candidates:
        return {"path": "", "roots": [str(root) for root in roots], "candidates": []}
    shallowest = min(depth for _, depth in candidates)
    ranked = [path for path, depth in candidates if depth == shallowest]
    return {"path": "", "roots": [str(root) for root in roots], "candidates": ranked[:10]}
