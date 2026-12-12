"""DeepSeek chat client and the small model interface used by the graph."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import OpenAI

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_MAX_RETRIES = 3


class ModelError(RuntimeError):
    """A model request could not be completed."""


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    @classmethod
    def from_openai(cls, usage: Any) -> TokenUsage:
        if usage is None:
            return cls()
        return cls(
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
        )

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ModelReply:
    content: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    usage: TokenUsage = field(default_factory=TokenUsage)
    finish_reason: str | None = None


class ChatModel(Protocol):
    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> ModelReply:
        """Return one assistant reply for the given conversation."""


@dataclass(frozen=True)
class ModelConfig:
    api_key: str
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    timeout_seconds: float = 120.0
    max_retries: int = DEFAULT_MAX_RETRIES

    @classmethod
    def from_env(cls) -> ModelConfig:
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise ModelError(
                "DEEPSEEK_API_KEY is not set. Configure it in the environment before running the agent."
            )
        model = os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
        base_url = os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL
        raw_timeout = os.environ.get("DEEPSEEK_TIMEOUT", "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else 120.0
        except ValueError as error:
            raise ModelError("DEEPSEEK_TIMEOUT must be a number of seconds.") from error
        if timeout <= 0:
            raise ModelError("DEEPSEEK_TIMEOUT must be positive.")
        raw_retries = os.environ.get("DEEPSEEK_MAX_RETRIES", str(DEFAULT_MAX_RETRIES)).strip()
        try:
            max_retries = int(raw_retries)
        except ValueError as error:
            raise ModelError("DEEPSEEK_MAX_RETRIES must be an integer.") from error
        if not 0 <= max_retries <= 10:
            raise ModelError("DEEPSEEK_MAX_RETRIES must be between 0 and 10.")
        return cls(
            api_key=api_key,
            model=model,
            base_url=base_url,
            timeout_seconds=timeout,
            max_retries=max_retries,
        )


class DeepSeekChatModel:
    """OpenAI-compatible DeepSeek chat client with tool calling enabled."""

    def __init__(self, config: ModelConfig):
        self._config = config
        self.max_retries = config.max_retries
        self._client = OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout_seconds,
            max_retries=config.max_retries,
        )

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> ModelReply:
        request: dict[str, Any] = {
            "model": self._config.model,
            "messages": [dict(message) for message in messages],
            "temperature": 0,
        }
        if tools:
            request["tools"] = [dict(tool) for tool in tools]
            request["tool_choice"] = "auto"
        try:
            response = self._client.chat.completions.create(**request)
        except Exception as error:
            raise ModelError(f"DeepSeek request failed: {type(error).__name__}: {error}") from error
        if not response.choices:
            raise ModelError("DeepSeek returned no choices.")
        choice = response.choices[0]
        message = choice.message
        calls = tuple(
            ToolCall(
                id=call.id,
                name=call.function.name,
                arguments=call.function.arguments,
            )
            for call in (message.tool_calls or ())
        )
        return ModelReply(
            content=message.content,
            tool_calls=calls,
            usage=TokenUsage.from_openai(response.usage),
            finish_reason=choice.finish_reason,
        )
