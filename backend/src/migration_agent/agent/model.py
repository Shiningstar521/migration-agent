"""DeepSeek chat client and the small model interface used by the graph."""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import APIConnectionError, OpenAI

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_MAX_RETRIES = 3


class ModelError(RuntimeError):
    """A model request could not be completed."""


class ModelConnectionError(ModelError):
    """The model transport failed after the client's retries."""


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


@dataclass(frozen=True)
class StreamChunk:
    text: str | None = None
    usage: TokenUsage | None = None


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
    def from_env(cls, require_key: bool = True) -> ModelConfig:
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key and require_key:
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


class OpenAICompatibleChatModel:
    """OpenAI-compatible chat client with tool calling and streaming support."""

    def __init__(self, config: ModelConfig, *, temperature: float = 0.0):
        self._config = config
        self._temperature = temperature
        self.max_retries = config.max_retries
        self._client = OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=config.timeout_seconds,
            max_retries=config.max_retries,
        )

    def _error_message(self, error: Exception) -> str:
        message = f"model request failed: {type(error).__name__}: {error}"
        if self._config.api_key:
            message = message.replace(self._config.api_key, "[redacted]")
        return message

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> ModelReply:
        request: dict[str, Any] = {
            "model": self._config.model,
            "messages": [dict(message) for message in messages],
            "temperature": self._temperature,
        }
        if tools:
            request["tools"] = [dict(tool) for tool in tools]
            request["tool_choice"] = "auto"
        try:
            response = self._client.chat.completions.create(**request)
        except APIConnectionError as error:
            raise ModelConnectionError(self._error_message(error)) from error
        except Exception as error:
            raise ModelError(self._error_message(error)) from error
        if not response.choices:
            raise ModelError("model returned no choices.")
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

    def stream_chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.3,
        max_tokens: int | None = None,
    ) -> Iterator[StreamChunk]:
        request: dict[str, Any] = {
            "model": self._config.model,
            "messages": [dict(message) for message in messages],
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            request["max_tokens"] = max_tokens
        stream = None
        try:
            try:
                stream = self._client.chat.completions.create(
                    stream_options={"include_usage": True},
                    **request,
                )
            except Exception as error:
                if getattr(error, "status_code", None) != 400:
                    raise
                stream = self._client.chat.completions.create(**request)
            for chunk in stream:
                usage_obj = getattr(chunk, "usage", None)
                usage = TokenUsage.from_openai(usage_obj) if usage_obj is not None else None
                text: str | None = None
                choices = getattr(chunk, "choices", None) or ()
                if choices:
                    delta = getattr(choices[0], "delta", None)
                    if delta is not None:
                        text = getattr(delta, "content", None)
                yield StreamChunk(text=text, usage=usage)
        except Exception as error:
            raise ModelError(self._error_message(error)) from error
        finally:
            if stream is not None:
                close = getattr(stream, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass


DeepSeekChatModel = OpenAICompatibleChatModel
