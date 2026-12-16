"""Model settings resolution, validation and connection testing.

Resolution order is per field: non-null database override > environment
variable > built-in default.  Secrets are never logged or returned; API
responses carry only a masked hint.
"""

from __future__ import annotations

import logging
import math
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit

from migration_agent.agent.model import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MODEL,
    ModelConfig,
    ModelError,
)

if TYPE_CHECKING:
    from migration_agent.storage import TaskRepository

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER = "deepseek"
DEFAULT_TIMEOUT_SECONDS = 120.0
PROVIDERS = ("deepseek", "openai", "qwen", "kimi", "custom")
LOCAL_HTTP_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MODEL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$")
TEST_TIMEOUT_SECONDS = 5.0

SettingsSource = Literal["settings", "env", "none"]


class ModelSettingsValidationError(ValueError):
    """A submitted model setting is invalid."""


class ModelTestError(RuntimeError):
    """A minimal model request failed with a stable reason code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ResolvedModelConfig:
    provider: str
    base_url: str
    model: str
    api_key: str
    timeout_seconds: float
    max_retries: int
    source: SettingsSource
    updated_at: datetime | None = None

    @property
    def configured(self) -> bool:
        return self.source != "none"

    @property
    def api_key_hint(self) -> str:
        return mask_api_key(self.api_key, self.source)

    def to_model_config(self) -> ModelConfig:
        return ModelConfig(
            api_key=self.api_key,
            model=self.model,
            base_url=self.base_url,
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
        )


def mask_api_key(api_key: str, source: SettingsSource) -> str:
    if source == "none" or not api_key:
        return ""
    if source == "env":
        return "****"
    if len(api_key) > 8:
        return f"{api_key[:3]}…{api_key[-4:]}"
    return "****"


def validate_provider(value: str) -> str:
    cleaned = value.strip()
    if cleaned not in PROVIDERS:
        raise ModelSettingsValidationError(f"provider must be one of: {', '.join(PROVIDERS)}")
    return cleaned


def validate_base_url(value: str) -> str:
    if not isinstance(value, str):
        raise ModelSettingsValidationError("base_url must be a string")
    raw = value.strip()
    if not raw:
        raise ModelSettingsValidationError("base_url is required")
    if len(raw) > 512:
        raise ModelSettingsValidationError("base_url must be at most 512 characters")
    if any(char.isspace() for char in raw):
        raise ModelSettingsValidationError("base_url must not contain whitespace")
    if "?" in raw or "#" in raw:
        raise ModelSettingsValidationError("base_url must not contain a query or fragment")
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError as error:
        raise ModelSettingsValidationError("base_url is invalid") from error
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ModelSettingsValidationError("base_url must not contain user credentials")
    if not host:
        raise ModelSettingsValidationError("base_url must include a host")
    scheme = parts.scheme.lower()
    if scheme == "http":
        if host not in LOCAL_HTTP_HOSTS:
            raise ModelSettingsValidationError(
                "base_url must use https:// (http:// is only allowed for localhost)"
            )
    elif scheme != "https":
        raise ModelSettingsValidationError("base_url must start with https://")
    normalized = raw.rstrip("/")
    if len(normalized) > 512:
        raise ModelSettingsValidationError("base_url must be at most 512 characters")
    return normalized


def validate_model(value: str) -> str:
    if not isinstance(value, str):
        raise ModelSettingsValidationError("model must be a string")
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= 128:
        raise ModelSettingsValidationError("model must be between 1 and 128 characters")
    if not MODEL_NAME_PATTERN.fullmatch(cleaned):
        raise ModelSettingsValidationError("model contains unsupported characters")
    return cleaned


def validate_api_key(value: str) -> str:
    if not isinstance(value, str):
        raise ModelSettingsValidationError("api_key must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ModelSettingsValidationError("api_key must not be empty")
    if len(cleaned) > 512:
        raise ModelSettingsValidationError("api_key must be at most 512 characters")
    if any(char.isspace() for char in cleaned):
        raise ModelSettingsValidationError("api_key must not contain whitespace")
    return cleaned


def validate_timeout_seconds(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ModelSettingsValidationError("timeout_seconds must be a number")
    timeout = float(value)
    if not math.isfinite(timeout) or not 5 <= timeout <= 600:
        raise ModelSettingsValidationError("timeout_seconds must be between 5 and 600")
    return timeout


def validate_max_retries(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ModelSettingsValidationError("max_retries must be an integer")
    if not 0 <= value <= 10:
        raise ModelSettingsValidationError("max_retries must be between 0 and 10")
    return value


_FIELD_VALIDATORS = {
    "provider": validate_provider,
    "base_url": validate_base_url,
    "model": validate_model,
    "api_key": validate_api_key,
    "timeout_seconds": validate_timeout_seconds,
    "max_retries": validate_max_retries,
}


def validate_override_fields(values: dict[str, Any]) -> dict[str, Any]:
    """Validate only the fields present in ``values`` (already non-null)."""
    validated: dict[str, Any] = {}
    for key, value in values.items():
        validator = _FIELD_VALIDATORS.get(key)
        if validator is None:
            continue
        validated[key] = validator(value)
    return validated


def _db_override(row: dict[str, Any] | None, key: str) -> Any:
    if not row:
        return None
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _env_timeout_seconds() -> float:
    raw = os.environ.get("DEEPSEEK_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        timeout = float(raw)
    except ValueError as error:
        raise ModelError("DEEPSEEK_TIMEOUT must be a number of seconds.") from error
    if timeout <= 0:
        raise ModelError("DEEPSEEK_TIMEOUT must be positive.")
    return timeout


def _env_max_retries() -> int:
    raw = os.environ.get("DEEPSEEK_MAX_RETRIES", str(DEFAULT_MAX_RETRIES)).strip()
    try:
        max_retries = int(raw)
    except ValueError as error:
        raise ModelError("DEEPSEEK_MAX_RETRIES must be an integer.") from error
    if not 0 <= max_retries <= 10:
        raise ModelError("DEEPSEEK_MAX_RETRIES must be between 0 and 10.")
    return max_retries


def resolve_model_config(repository: TaskRepository | None = None) -> ResolvedModelConfig:
    """Resolve the effective model settings for the next run or chat message."""
    row = repository.get_app_settings() if repository is not None else None

    provider = _db_override(row, "provider") or DEFAULT_PROVIDER

    db_base_url = _db_override(row, "base_url")
    if db_base_url is not None:
        base_url = db_base_url
    else:
        base_url = os.environ.get("DEEPSEEK_BASE_URL", "").strip() or DEFAULT_BASE_URL

    db_model = _db_override(row, "model")
    if db_model is not None:
        model = db_model
    else:
        model = os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL

    db_timeout = _db_override(row, "timeout_seconds")
    timeout_seconds = float(db_timeout) if db_timeout is not None else _env_timeout_seconds()

    db_retries = _db_override(row, "max_retries")
    max_retries = int(db_retries) if db_retries is not None else _env_max_retries()

    db_api_key = _db_override(row, "api_key")
    if db_api_key is not None:
        api_key = db_api_key
        source: SettingsSource = "settings"
    else:
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        source = "env" if api_key else "none"

    updated_at = row.get("updated_at") if row else None
    return ResolvedModelConfig(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        source=source,
        updated_at=updated_at,
    )


def _redact(text: str, api_key: str) -> str:
    if not api_key:
        return text
    return text.replace(api_key, "[redacted]")


def classify_model_test_error(error: Exception, api_key: str = "") -> str:
    status = getattr(error, "status_code", None)
    name = type(error).__name__.lower()
    text = _redact(str(error), api_key).lower()

    if status in (401, 403):
        return "invalid_key"
    if status == 404:
        return "model_not_found"
    if name in {"apitimeouterror", "timeouterror", "connecttimeout", "readtimeout"} or (
        "timeout" in name or "timed out" in text
    ):
        return "timeout"
    if (
        status == 400
        and "model" in text
        and any(
            marker in text
            for marker in ("not found", "does not exist", "not exist", "invalid model")
        )
    ):
        return "model_not_found"
    if name in {"authenticationerror", "permissiondeniederror"} or any(
        marker in text
        for marker in ("invalid api key", "incorrect api key", "invalid_api_key", "unauthorized")
    ):
        return "invalid_key"
    if "model" in text and any(
        marker in text for marker in ("not found", "does not exist", "not exist")
    ):
        return "model_not_found"
    if name in {"apiconnectionerror", "connectionerror", "connecterror"} or status is None:
        return "unreachable"
    return "unreachable"


def test_model_connection(config: ModelConfig) -> int:
    """Send one minimal chat completion request and return latency in ms.

    Redirects are disabled and the timeout is fixed at five seconds.
    Exceptions are converted to :class:`ModelTestError` with a stable reason.
    """
    try:
        base_url = validate_base_url(config.base_url)
    except ModelSettingsValidationError as error:
        raise ModelTestError("invalid_url") from error
    if not config.api_key:
        raise ModelTestError("invalid_key")

    import httpx
    from openai import OpenAI

    http_client = httpx.Client(timeout=TEST_TIMEOUT_SECONDS, follow_redirects=False)
    client: OpenAI | None = None
    try:
        client = OpenAI(
            api_key=config.api_key,
            base_url=base_url,
            timeout=TEST_TIMEOUT_SECONDS,
            max_retries=0,
            http_client=http_client,
        )
        started = time.perf_counter()
        client.chat.completions.create(
            model=config.model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
            temperature=0,
        )
        return int(round((time.perf_counter() - started) * 1000))
    except Exception as error:
        reason = classify_model_test_error(error, config.api_key)
        logger.warning(
            "model connection test failed reason=%s error_type=%s",
            reason,
            type(error).__name__,
        )
        raise ModelTestError(reason) from None
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        http_client.close()
