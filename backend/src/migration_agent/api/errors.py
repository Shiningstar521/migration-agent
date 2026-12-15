"""Stable HTTP error mapping without leaking internal details."""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from migration_agent.agent.service import ServiceError
from migration_agent.storage import StorageError

logger = logging.getLogger(__name__)

HTTP_STATUS_BY_CODE = {
    "not_found": 404,
    "active_run_exists": 409,
    "conflict": 409,
    "invalid_transition": 409,
    "task_status_conflict": 409,
    "run_state_conflict": 409,
    "artifact_exists": 409,
    "run_not_awaiting_confirmation": 409,
    "run_not_queued": 409,
    "run_not_claimable": 409,
    "run_not_resumable": 409,
    "recovery_exhausted": 409,
    "recovery_unavailable": 409,
    "preflight_failed": 409,
}

PUBLIC_MESSAGES = {
    "not_found": "resource not found",
    "active_run_exists": "task already has an active run",
    "conflict": "operation conflicts with the current task state",
    "invalid_transition": "operation conflicts with the current task state",
    "task_status_conflict": "task state changed concurrently; retry",
    "run_state_conflict": "run state changed concurrently; retry",
    "artifact_exists": "artifact is already registered",
    "run_not_awaiting_confirmation": "run is not awaiting confirmation",
    "run_not_queued": "run is not queued",
    "run_not_claimable": "run cannot be claimed",
    "run_not_resumable": "run is not resumable in its current state",
    "recovery_exhausted": "run exhausted its recovery attempts",
    "recovery_unavailable": "run cannot be recovered from its saved state",
    "preflight_failed": "resume preflight failed",
    "invalid_artifact": "task artifacts are invalid; inspect server logs",
    "workspace_error": "workspace operation failed",
    "storage_error": "storage operation failed",
    "service_error": "service operation failed",
    "internal_error": "internal server error",
}
DEFAULT_PUBLIC_MESSAGE = "request failed"


class ApiError(Exception):
    """A request-level error with an explicit HTTP status and stable code."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def error_payload(code: str, message: str) -> dict[str, dict[str, str]]:
    return {"error": {"code": code, "message": message}}


def public_message(code: str) -> str:
    return PUBLIC_MESSAGES.get(code, DEFAULT_PUBLIC_MESSAGE)


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=error_payload(code, message))


def validation_error_message(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(item) for item in error.get("loc", ()))
        message = str(error.get("msg", "invalid value"))
        parts.append(f"{location}: {message}" if location else message)
    text = "; ".join(parts) or "invalid request"
    return text[:1000]


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message)


async def request_validation_error_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return error_response(422, "invalid_request", validation_error_message(exc))


async def service_error_handler(_request: Request, exc: ServiceError) -> JSONResponse:
    code = getattr(exc, "code", "service_error")
    status = HTTP_STATUS_BY_CODE.get(code, 500)
    logger.warning("service error code=%s detail=%s", code, exc)
    return error_response(status, code, public_message(code))


async def storage_error_handler(_request: Request, exc: StorageError) -> JSONResponse:
    code = getattr(exc, "code", "storage_error")
    status = HTTP_STATUS_BY_CODE.get(code, 500)
    logger.warning("storage error code=%s detail=%s", code, exc)
    return error_response(status, code, public_message(code))


async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled API error: %s", type(exc).__name__)
    return error_response(500, "internal_error", "internal server error")
