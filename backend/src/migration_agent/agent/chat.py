"""Task-scoped chat assistant with streaming, persistence and per-task lock."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

from migration_agent.agent.chat_context import build_chat_context
from migration_agent.agent.model import ModelConfig, OpenAICompatibleChatModel
from migration_agent.agent.model_settings import resolve_model_config
from migration_agent.storage import TaskRepository
from migration_agent.timeutil import iso_utc

logger = logging.getLogger(__name__)

DEFAULT_CHAT_MAX_TOKENS = 1024
DEFAULT_CHAT_TIMEOUT_SECONDS = 120.0
CHAT_TEMPERATURE = 0.3

_ACTIVE_TASKS: set[str] = set()
_ACTIVE_LOCK = threading.Lock()


class ChatUnavailableError(RuntimeError):
    code = "chat_unavailable"


class ChatBusyError(RuntimeError):
    code = "chat_busy"


class _ChatTimeout(RuntimeError):
    pass


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return iso_utc(value)
    if value is None:
        return None
    return str(value)


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def chat_message_payload(message: Any) -> dict[str, Any]:
    return {
        "id": message.id,
        "task_id": str(message.task_id),
        "role": message.role,
        "content": message.content,
        "metadata": dict(getattr(message, "message_metadata", None) or {}),
        "created_at": _iso(getattr(message, "created_at", None)),
    }


def _usage_dict(usage: Any) -> dict[str, int] | None:
    if usage is None:
        return None
    if isinstance(usage, dict):
        return {str(key): int(value) for key, value in usage.items()}
    if all(hasattr(usage, attr) for attr in ("prompt_tokens", "completion_tokens", "total_tokens")):
        return {
            "prompt_tokens": int(usage.prompt_tokens),
            "completion_tokens": int(usage.completion_tokens),
            "total_tokens": int(usage.total_tokens),
        }
    return None


class ChatSession:
    """One prepared chat turn; ``iter_events`` owns the lock until it finishes."""

    def __init__(
        self,
        *,
        repository: TaskRepository,
        task_id: str,
        user_message: Any,
        model: Any,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout_seconds: float,
        lock_key: str,
    ) -> None:
        self.repository = repository
        self.task_id = task_id
        self.user_message = user_message
        self.model = model
        self.messages = messages
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self.lock_key = lock_key
        self._released = False

    def release(self) -> None:
        """Release the per-task chat lock exactly once."""
        with _ACTIVE_LOCK:
            if self._released:
                return
            self._released = True
            _ACTIVE_TASKS.discard(self.lock_key)

    def __del__(self) -> None:
        try:
            self.release()
        except Exception:
            pass

    def _save_assistant(self, content: str, metadata: dict[str, Any]) -> Any:
        return self.repository.create_chat_message(
            self.task_id,
            role="assistant",
            content=content,
            metadata=metadata,
        )

    def iter_events(self) -> Iterator[tuple[str, dict[str, Any]]]:
        parts: list[str] = []
        completed = False
        aborted_saved = False
        usage_payload: dict[str, int] | None = None
        started = time.monotonic()
        try:
            yield (
                "user_message",
                {
                    "id": self.user_message.id,
                    "role": "user",
                    "content": self.user_message.content,
                    "created_at": _iso(getattr(self.user_message, "created_at", None)),
                },
            )
            try:
                stream = self.model.stream_chat(
                    self.messages,
                    temperature=CHAT_TEMPERATURE,
                    max_tokens=self.max_tokens,
                )
                for chunk in stream:
                    if time.monotonic() - started > self.timeout_seconds:
                        raise _ChatTimeout()
                    text = getattr(chunk, "text", None)
                    if text:
                        parts.append(str(text))
                        yield ("delta", {"text": str(text)})
                    usage = _usage_dict(getattr(chunk, "usage", None))
                    if usage is not None:
                        usage_payload = usage
            except _ChatTimeout:
                full = "".join(parts)
                metadata = {"aborted": True, "error": "chat_timeout"}
                self._save_assistant(full, metadata)
                aborted_saved = True
                yield ("error", {"code": "chat_timeout", "message": "chat response timed out"})
                return
            except Exception as error:
                logger.warning("chat stream failed: %s", type(error).__name__)
                full = "".join(parts)
                metadata = {"aborted": True, "error": "chat_error"}
                self._save_assistant(full, metadata)
                aborted_saved = True
                yield ("error", {"code": "chat_error", "message": "chat model request failed"})
                return
            full = "".join(parts)
            metadata = {"usage": usage_payload or {}}
            assistant = self._save_assistant(full, metadata)
            completed = True
            yield (
                "done",
                {
                    "message": chat_message_payload(assistant),
                    "usage": usage_payload,
                },
            )
        finally:
            if not completed and not aborted_saved:
                try:
                    self._save_assistant(
                        "".join(parts),
                        {"aborted": True, "error": "client_closed"},
                    )
                except Exception:
                    logger.exception("failed to persist aborted chat message")
            self.release()


class ChatService:
    """Resolve model settings, enforce per-task lock and prepare chat sessions."""

    def __init__(
        self,
        repository: TaskRepository,
        model_factory: Callable[[ModelConfig], Any] | None = None,
    ) -> None:
        self.repository = repository
        self.model_factory = model_factory

    def is_configured(self) -> bool:
        return resolve_model_config(self.repository).configured

    def _model(
        self,
        resolved_model: str,
        api_key: str,
        base_url: str,
        timeout: float,
        retries: int,
        *,
        chat_timeout: float,
    ):
        chat_model_name = os.environ.get("MIGRATION_AGENT_CHAT_MODEL", "").strip() or resolved_model
        config = ModelConfig(
            api_key=api_key,
            model=chat_model_name,
            base_url=base_url,
            timeout_seconds=min(timeout, chat_timeout),
            max_retries=retries,
        )
        if self.model_factory is not None:
            return self.model_factory(config)
        return OpenAICompatibleChatModel(config, temperature=CHAT_TEMPERATURE)

    def begin(self, task_id: Any, content: str) -> ChatSession:
        task = self.repository.get_task(task_id)
        content = content.strip()
        if not 1 <= len(content) <= 4000:
            raise ValueError("content must be between 1 and 4000 characters")
        resolved = resolve_model_config(self.repository)
        if not resolved.configured:
            raise ChatUnavailableError("model settings are not configured")

        lock_key = str(task.id)
        with _ACTIVE_LOCK:
            if lock_key in _ACTIVE_TASKS:
                raise ChatBusyError("another chat stream is active for this task")
            _ACTIVE_TASKS.add(lock_key)

        try:
            chat_timeout = _float_env("MIGRATION_AGENT_CHAT_TIMEOUT", DEFAULT_CHAT_TIMEOUT_SECONDS)
            model = self._model(
                resolved.model,
                resolved.api_key,
                resolved.base_url,
                resolved.timeout_seconds,
                resolved.max_retries,
                chat_timeout=chat_timeout,
            )
            history, _has_more = self.repository.list_chat_messages(task.id, limit=20)
            events = self.repository.list_recent_events(task_id=task.id, limit=30)
            runs = self.repository.list_runs(task.id)
            latest_run = runs[-1] if runs else None
            user_message = self.repository.create_chat_message(
                task.id,
                role="user",
                content=content,
            )
            messages = build_chat_context(
                task,
                latest_run,
                events,
                history,
                content,
            )
            return ChatSession(
                repository=self.repository,
                task_id=str(task.id),
                user_message=user_message,
                model=model,
                messages=messages,
                max_tokens=_int_env("MIGRATION_AGENT_CHAT_MAX_TOKENS", DEFAULT_CHAT_MAX_TOKENS),
                timeout_seconds=chat_timeout,
                lock_key=lock_key,
            )
        except Exception:
            with _ACTIVE_LOCK:
                _ACTIVE_TASKS.discard(lock_key)
            raise
