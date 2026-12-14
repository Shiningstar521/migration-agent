"""Tests for the explicit LangGraph checkpointer factory."""

from __future__ import annotations

import os
from typing import TypedDict
from uuid import uuid4

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from migration_agent.agent.checkpointer import (
    open_postgres_checkpointer,
    postgres_dsn,
    setup_postgres_checkpointer,
)
from migration_agent.storage import DatabaseConfigError

POSTGRES_URL = os.environ.get("MIGRATION_AGENT_TEST_DATABASE_URL")


class _InterruptState(TypedDict, total=False):
    value: str
    decision: dict


def _ask_node(state: _InterruptState) -> _InterruptState:
    decision = interrupt({"question": "approve?"})
    return {"decision": decision}


def test_postgres_dsn_conversion():
    assert (
        postgres_dsn("postgresql+psycopg://user:pass@host:5432/db")
        == "postgresql://user:pass@host:5432/db"
    )
    assert postgres_dsn("postgresql://user:pass@host:5432/db") == (
        "postgresql://user:pass@host:5432/db"
    )
    with pytest.raises(DatabaseConfigError):
        postgres_dsn("sqlite+pysqlite:///:memory:")


def test_postgres_checkpointer_round_trip():
    if not POSTGRES_URL:
        pytest.skip("MIGRATION_AGENT_TEST_DATABASE_URL is not set")
    setup_postgres_checkpointer(POSTGRES_URL)
    thread_id = f"checkpointer-test-{uuid4()}"

    with open_postgres_checkpointer(POSTGRES_URL) as saver:
        try:
            builder = StateGraph(_InterruptState)
            builder.add_node("ask", _ask_node)
            builder.add_edge(START, "ask")
            builder.add_edge("ask", END)
            graph = builder.compile(checkpointer=saver)
            config = {"configurable": {"thread_id": thread_id}}

            first = graph.invoke({"value": "test"}, config=config)
            assert "__interrupt__" in first
            assert graph.get_state(config).next == ("ask",)

            resumed = graph.invoke(
                Command(resume={"approved": True}),
                config=config,
            )
            assert resumed["decision"] == {"approved": True}
        finally:
            saver.delete_thread(thread_id)
