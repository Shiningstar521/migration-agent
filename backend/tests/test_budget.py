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


def test_budget_snapshot_rejects_invalid_values():
    with pytest.raises(ValueError):
        BudgetTracker.from_snapshot(AgentBudget(), {"model_calls": -1})
    with pytest.raises(ValueError):
        BudgetTracker.from_snapshot(AgentBudget(), {"elapsed_seconds": "slow"})
