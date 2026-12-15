"""Read Git revision metadata without changing the target repository."""

import subprocess
from dataclasses import dataclass
from pathlib import Path


class RepositoryError(Exception):
    """The requested directory cannot provide a usable Git revision."""


@dataclass(frozen=True)
class RepositorySnapshot:
    """A committed baseline together with the current working tree state."""

    root: str
    commit: str
    dirty: bool


def _git(directory: Path, *arguments: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except FileNotFoundError as error:
        raise RepositoryError("Git is not installed or is not available on PATH.") from error
    except subprocess.TimeoutExpired as error:
        raise RepositoryError("Git did not finish within 15 seconds.") from error
    except OSError as error:
        raise RepositoryError(f"Could not run Git: {error}") from error

    if result.returncode != 0:
        detail = result.stderr.strip() or "Git command failed."
        raise RepositoryError(detail)
    return result.stdout.strip()


def inspect_repository(path: Path, *, require_root: bool = False) -> RepositorySnapshot:
    """Resolve the full commit and detect tracked or untracked changes.

    A nested directory resolves to its enclosing repository root by default
    (matching ``git rev-parse --show-toplevel``).  Callers that use the path as
    a migration baseline can pass ``require_root=True`` to reject a silently
    widened scope.

    This is a point-in-time inspection. The caller must prevent concurrent
    changes or create a fixed copy before using it as a migration baseline.
    """
    directory = path.expanduser().resolve()
    if not directory.is_dir():
        raise RepositoryError(f"Repository directory does not exist: {directory}")

    root = Path(_git(directory, "rev-parse", "--show-toplevel")).resolve()
    if require_root and root != directory:
        raise RepositoryError(f"Path is inside repository {root} but is not its root: {directory}")
    try:
        commit = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
    except RepositoryError as error:
        raise RepositoryError(
            "Could not resolve a committed HEAD. A migration baseline needs an existing commit."
        ) from error

    status = _git(root, "status", "--porcelain=v1", "--untracked-files=all")
    return RepositorySnapshot(root=str(root), commit=commit, dirty=bool(status))
