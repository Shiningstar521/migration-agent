"""Stable storage error types and codes."""

from __future__ import annotations


class StorageError(Exception):
    """Base class for persistence and state-machine failures."""

    code = "storage_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or type(self).code


class NotFoundError(StorageError):
    code = "not_found"


class ConflictError(StorageError):
    code = "conflict"


class InvalidTransitionError(StorageError):
    code = "invalid_transition"
