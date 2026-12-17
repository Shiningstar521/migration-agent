"""Cooperative run control signals shared by the graph and service layer."""

from __future__ import annotations

import psycopg
from sqlalchemy.exc import InterfaceError, OperationalError


class RunStopped(RuntimeError):
    """A worker observed cancellation or loss of its lease and must stop."""

    code = "run_stopped"

    def __init__(self, reason: str, detail: str | None = None) -> None:
        super().__init__(f"run stopped: {reason}")
        self.reason = reason
        self.code = reason
        self.detail = detail


DB_RETRYABLE_ERRORS = (
    OperationalError,
    InterfaceError,
    psycopg.OperationalError,
    psycopg.InterfaceError,
)


def is_retryable_database_error(error: BaseException) -> bool:
    return isinstance(error, DB_RETRYABLE_ERRORS)
