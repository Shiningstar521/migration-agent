"""Shared LangGraph state for one migration task."""

from __future__ import annotations

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    messages: list[dict[str, Any]]
    plan: dict[str, Any] | None
    confirmed: bool
    repair_round: int
    status: str
    stop_reason: str | None
    validation: dict[str, Any] | None
    diff: str | None
    checkpoint: str | None
    workspace_checkpoint: str | None
    tool_failures: int
    completed_execute_turns: int
    repeated_call_signature: str | None
    repeated_call_count: int
    error: str | None
