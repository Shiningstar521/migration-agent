"""Optional API authentication and path allowlist enforcement."""

from __future__ import annotations

import hmac
import os
from pathlib import Path

from fastapi import Request

from migration_agent.api.errors import ApiError
from migration_agent.api.schemas import TaskCreateRequest

API_TOKEN_ENV = "MIGRATION_AGENT_API_TOKEN"
ALLOWED_ROOTS_ENV = "MIGRATION_AGENT_ALLOWED_ROOTS"
ALLOWED_IMAGES_ENV = "MIGRATION_AGENT_ALLOWED_IMAGES"
CORS_ORIGINS_ENV = "MIGRATION_AGENT_CORS_ORIGINS"
PATH_FIELDS = ("source", "acceptance", "workspace_root", "target_project")
PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip")
LOOPBACK_HOSTS = frozenset(
    {
        "127.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "localhost",
        "testclient",
        "testserver",
    }
)


def _request_host(request: Request) -> str | None:
    headers = getattr(request, "headers", {})
    raw = headers.get("host", "")
    if not raw:
        return None
    if raw.startswith("["):
        return raw[1:].split("]", 1)[0]
    if raw.count(":") == 1:
        return raw.rsplit(":", 1)[0]
    return raw


def _is_local_host(host: str | None) -> bool:
    return host is None or host.lower() in LOOPBACK_HOSTS


def require_auth(request: Request) -> None:
    token = os.environ.get(API_TOKEN_ENV, "").strip()
    if not token:
        client = getattr(request, "client", None)
        host = getattr(client, "host", None)
        if host not in LOOPBACK_HOSTS:
            raise ApiError(
                403,
                "remote_access_disabled",
                "non-loopback access requires MIGRATION_AGENT_API_TOKEN",
            )
        headers = getattr(request, "headers", {})
        if any(headers.get(name) for name in PROXY_HEADERS):
            raise ApiError(
                403,
                "proxy_access_requires_token",
                "proxy access requires MIGRATION_AGENT_API_TOKEN",
            )
        if not _is_local_host(_request_host(request)):
            raise ApiError(
                403,
                "proxy_access_requires_token",
                "proxy access requires MIGRATION_AGENT_API_TOKEN",
            )
        return
    header = request.headers.get("authorization", "")
    scheme, _, supplied = header.partition(" ")
    supplied = supplied.strip()
    if scheme.lower() != "bearer" or not supplied:
        raise ApiError(401, "unauthorized", "authentication required")
    if not hmac.compare_digest(supplied, token):
        raise ApiError(401, "unauthorized", "authentication required")


def _validate_allowed_paths(values: dict[str, str | None]) -> None:
    raw = os.environ.get(ALLOWED_ROOTS_ENV, "").strip()
    if not raw:
        return
    roots = [
        Path(part.strip()).expanduser().resolve() for part in raw.split(os.pathsep) if part.strip()
    ]
    if not roots:
        return
    for field, value in values.items():
        if value is None:
            continue
        candidate = Path(value).expanduser().resolve()
        if not any(candidate.is_relative_to(root) for root in roots):
            raise ApiError(
                422,
                "path_not_allowed",
                f"{field} is outside the allowed roots",
            )


def _validate_allowed_image(image: str) -> None:
    raw = os.environ.get(ALLOWED_IMAGES_ENV, "").strip()
    if not raw:
        return
    allowed = {part.strip() for part in raw.split(",") if part.strip()}
    if allowed and image not in allowed:
        raise ApiError(
            422,
            "image_not_allowed",
            "image is not in the allowed list",
        )


def validate_allowed_paths(request: TaskCreateRequest) -> None:
    _validate_allowed_paths({field: getattr(request, field) for field in PATH_FIELDS})


def validate_allowed_images(request: TaskCreateRequest) -> None:
    _validate_allowed_image(request.image)


def validate_allowed_task(task) -> None:
    """Re-check persisted task paths and image against the current allowlists."""

    _validate_allowed_paths(
        {
            "source": task.source_path,
            "acceptance": task.acceptance_path,
            "workspace_root": task.workspace_root,
            "target_project": task.target_project,
        }
    )
    _validate_allowed_image(task.image or "migration-agent-runner:py312")


def cors_origins_from_env() -> tuple[str, ...]:
    """Return explicit CORS origins; wildcard and blank entries are rejected."""

    raw = os.environ.get(CORS_ORIGINS_ENV, "").strip()
    if not raw:
        return ()
    origins = tuple(origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip())
    if any(origin == "*" for origin in origins):
        raise ValueError(f"{CORS_ORIGINS_ENV} must list explicit origins, not '*'")
    return origins
