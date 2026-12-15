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


def test_trace_projects_events_with_sequence_and_resumes_after_load(tmp_path: Path):
    seen: list[tuple[int, str, dict]] = []
    trace = TraceRecorder()
    trace.set_sink(lambda seq, event, payload: seen.append((seq, event, payload)))
    trace.record("first", value=1)
    trace.record("second", value=2)

    path = tmp_path / "agent-trace.json"
    trace.write(path)
    loaded = TraceRecorder.load(path)
    resumed: list[tuple[int, str, dict]] = []
    loaded.set_sink(lambda seq, event, payload: resumed.append((seq, event, payload)))
    loaded.record("third", value=3)

    assert [item[0] for item in seen] == [1, 2]
    assert [item[1] for item in seen] == ["first", "second"]
    assert seen[0][2]["value"] == 1
    assert seen[0][2]["event"] == "first"
    assert resumed == [(3, "third", resumed[0][2])]
    assert resumed[0][2]["value"] == 3
