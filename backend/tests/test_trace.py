"""Trace persistence tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from migration_agent.agent.trace import TraceRecorder


def test_trace_round_trip(tmp_path: Path):
    trace = TraceRecorder()
    trace.record("first", value=1)
    trace.record("second", text="你好")
    path = tmp_path / "agent-trace.json"

    trace.write(path)
    loaded = TraceRecorder.load(path)

    assert loaded.events == trace.events
    assert loaded.calls_for("first") == [trace.events[0]]


def test_trace_rejects_invalid_schema(tmp_path: Path):
    path = tmp_path / "agent-trace.json"
    path.write_text('{"schema_version": 2, "events": []}', encoding="utf-8")

    with pytest.raises(ValueError):
        TraceRecorder.load(path)
