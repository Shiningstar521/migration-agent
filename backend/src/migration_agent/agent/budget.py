"""Per-task budgets and deterministic stop reasons."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from migration_agent.agent.model import TokenUsage


@dataclass(frozen=True)
class AgentBudget:
    # Defaults match the "high" preset in the web UI (``DEFAULT_BUDGET``):
    # evaluation showed a real repository needs ~25 model calls and 25 repair
    # rounds to succeed. -1 means unlimited for the call/token/round counters.
    max_model_calls: int = 40
    max_tool_calls: int = 80
    max_repair_rounds: int = 25
    max_tokens: int = 1_300_000
    max_seconds: float = 900.0
    max_execute_turns: int = 25
    max_plan_attempts: int = 2
    max_tool_failures: int = 8
    max_context_chars: int = 120_000
    # Consecutive identical tool calls (same tool + arguments) that indicate a loop.
    max_repeated_calls: int = 3

    def __post_init__(self) -> None:
        # -1 means unlimited; any other negative value is invalid.
        if self.max_model_calls < -1:
            raise ValueError("max_model_calls must be -1 (unlimited) or non-negative.")
        if self.max_tool_calls < -1:
            raise ValueError("max_tool_calls must be -1 (unlimited) or non-negative.")
        if self.max_repair_rounds < -1:
            raise ValueError("max_repair_rounds must be -1 (unlimited) or non-negative.")
        if self.max_tokens < -1:
            raise ValueError("max_tokens must be -1 (unlimited) or non-negative.")
        if self.max_seconds <= 0:
            raise ValueError("max_seconds must be positive.")
        if self.max_execute_turns < 1:
            raise ValueError("max_execute_turns must be at least 1.")
        if self.max_plan_attempts < 1:
            raise ValueError("max_plan_attempts must be at least 1.")
        if self.max_tool_failures < 1:
            raise ValueError("max_tool_failures must be at least 1.")
        if self.max_repeated_calls < 2:
            raise ValueError("max_repeated_calls must be at least 2.")
        if self.max_context_chars < 1_000:
            raise ValueError("max_context_chars must be at least 1000.")


@dataclass
class BudgetTracker:
    budget: AgentBudget
    started_at: float = field(default_factory=time.monotonic)
    model_calls: int = 0
    tool_calls: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)

    @classmethod
    def from_snapshot(
        cls,
        budget: AgentBudget,
        snapshot: Mapping[str, Any],
    ) -> BudgetTracker:
        def count(name: str) -> int:
            value = snapshot.get(name, 0)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer.")
            return value

        elapsed = snapshot.get("elapsed_seconds", 0.0)
        if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool) or elapsed < 0:
            raise ValueError("elapsed_seconds must be a non-negative number.")

        return cls(
            budget=budget,
            started_at=time.monotonic() - float(elapsed),
            model_calls=count("model_calls"),
            tool_calls=count("tool_calls"),
            usage=TokenUsage(
                prompt_tokens=count("prompt_tokens"),
                completion_tokens=count("completion_tokens"),
                total_tokens=count("total_tokens"),
            ),
        )

    def check_model_call(self) -> str | None:
        # A limit of -1 means unlimited; 0 still means "stop immediately".
        if self.budget.max_model_calls >= 0 and self.model_calls >= self.budget.max_model_calls:
            return "model_call_limit"
        if self.budget.max_tokens >= 0 and self.usage.total_tokens >= self.budget.max_tokens:
            return "token_limit"
        if self.elapsed_seconds() > self.budget.max_seconds:
            return "time_limit"
        return None

    def check_tool_call(self) -> str | None:
        if self.budget.max_tool_calls >= 0 and self.tool_calls >= self.budget.max_tool_calls:
            return "tool_call_limit"
        if self.elapsed_seconds() > self.budget.max_seconds:
            return "time_limit"
        return None

    def record_model_call(self, usage: TokenUsage) -> None:
        self.model_calls += 1
        self.usage = self.usage + usage

    def record_tool_call(self) -> None:
        self.tool_calls += 1

    def elapsed_seconds(self) -> float:
        return time.monotonic() - self.started_at

    def snapshot(self) -> dict[str, Any]:
        return {
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
            "prompt_tokens": self.usage.prompt_tokens,
            "completion_tokens": self.usage.completion_tokens,
            "total_tokens": self.usage.total_tokens,
            "elapsed_seconds": round(self.elapsed_seconds(), 3),
            "limits": {
                "max_model_calls": self.budget.max_model_calls,
                "max_tool_calls": self.budget.max_tool_calls,
                "max_repair_rounds": self.budget.max_repair_rounds,
                "max_tokens": self.budget.max_tokens,
                "max_seconds": self.budget.max_seconds,
                "max_execute_turns": self.budget.max_execute_turns,
                "max_plan_attempts": self.budget.max_plan_attempts,
                "max_tool_failures": self.budget.max_tool_failures,
                "max_context_chars": self.budget.max_context_chars,
                "max_repeated_calls": self.budget.max_repeated_calls,
            },
        }
