"""Shared filesystem path helpers."""

from __future__ import annotations

from pathlib import Path


def is_link(path: Path) -> bool:
    """Return True for symlinks and Windows directory junctions."""

    junction_check = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(junction_check and junction_check())
