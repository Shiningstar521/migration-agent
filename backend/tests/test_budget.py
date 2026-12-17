"""Budget snapshot and restore tests."""

from __future__ import annotations

import pytest

from migration_agent.agent.budget import AgentBudget, BudgetTracker
from migration_agent.agent.model import TokenUsage


def test_budget_snapshot_round_trip():
    budget = AgentBudget(max_model_calls=5, max_tool_calls=7)
    tracker = BudgetTracker(budget)
    tracker.record_model_call(TokenUsage(10, 5, 15))
    tracker.record_tool_call()

    restored = BudgetTracker.from_snapshot(budget, tracker.snapshot())

    assert restored.model_calls == 1
    assert restored.tool_calls == 1
    assert restored.usage == TokenUsage(10, 5, 15)
    assert restored.elapsed_seconds() >= 0
    assert restored.check_model_call() is None


def test_unlimited_budget_ignores_call_and_token_limits():
    tracker = BudgetTracker(AgentBudget(max_model_calls=-1, max_tool_calls=-1, max_tokens=-1))
    tracker.record_model_call(TokenUsage(5_000_000, 0, 5_000_000))
    for _ in range(200):
        tracker.record_tool_call()

    assert tracker.check_model_call() is None
    assert tracker.check_tool_call() is None


def test_zero_limit_still_stops_immediately():
    tracker = BudgetTracker(AgentBudget(max_model_calls=0, max_tokens=0))
    assert tracker.check_model_call() == "model_call_limit"


def test_budget_snapshot_rejects_invalid_values():
    with pytest.raises(ValueError):
        BudgetTracker.from_snapshot(AgentBudget(), {"model_calls": -1})
    with pytest.raises(ValueError):
        BudgetTracker.from_snapshot(AgentBudget(), {"elapsed_seconds": "slow"})


def test_api_budget_defaults_match_agent_budget_defaults():
    import dataclasses

    from migration_agent.api.schemas import BudgetRequest

    assert BudgetRequest().model_dump() == dataclasses.asdict(AgentBudget())
