"""In-memory execution trace with a JSON export used by the CLI runner."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TraceSink = Callable[[int, str, dict[str, Any]], None]


@dataclass
class TraceRecorder:
    events: list[dict[str, Any]] = field(default_factory=list)
    _sink: TraceSink | None = field(default=None, init=False, repr=False, compare=False)
    _last_seq: int = field(default=0, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        last = 0
        for position, event in enumerate(self.events, start=1):
            seq = event.get("trace_seq")
            if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
                seq = position
                event["trace_seq"] = seq
            last = max(last, seq)
        self._last_seq = max(last, len(self.events))

    def set_sink(self, sink: TraceSink | None) -> None:
        self._sink = sink

    def reserve_sequence(self, last_used: int) -> None:
        """Ensure future events use sequence numbers greater than ``last_used``."""

        if last_used > self._last_seq:
            self._last_seq = last_used

    def record(self, event: str, **fields: Any) -> None:
        self._last_seq += 1
        seq = self._last_seq
        entry = {
            "at": datetime.now(UTC).isoformat(),
            "event": event,
            "trace_seq": seq,
            **fields,
        }
        self.events.append(entry)
        if self._sink is not None:
            self._sink(seq, event, dict(entry))

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": 1, "events": self.events}

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)

    @classmethod
    def load(cls, path: Path) -> TraceRecorder:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Could not load trace {path}: {error}") from error
        if not isinstance(payload, dict) or payload.get("schema_version") != 1:
            raise ValueError("Unsupported trace schema.")
        events = payload.get("events")
        if not isinstance(events, list) or not all(isinstance(event, dict) for event in events):
            raise ValueError("Trace events must be a list of objects.")
        return cls(events=list(events))

    def calls_for(self, event: str) -> list[dict[str, Any]]:
        return [item for item in self.events if item["event"] == event]
