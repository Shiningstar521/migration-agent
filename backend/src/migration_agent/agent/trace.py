"""In-memory execution trace with a JSON export used by the CLI runner."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass
class TraceRecorder:
    events: list[dict[str, Any]] = field(default_factory=list)

    def record(self, event: str, **fields: Any) -> None:
        self.events.append(
            {
                "at": datetime.now(UTC).isoformat(),
                "event": event,
                **fields,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": 1, "events": self.events}

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def calls_for(self, event: str) -> list[dict[str, Any]]:
        return [item for item in self.events if item["event"] == event]
