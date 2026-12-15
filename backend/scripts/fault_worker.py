"""Worker entry for deterministic fault-injection experiments.

Launched by ``scripts/run_fault_injection.py``.  The model replies and the
call counter live in files so a restarted worker continues the same scripted
conversation.  Fault modes call ``os._exit`` to emulate an abrupt process
loss; production code contains no fault hooks.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from migration_agent.agent import service as service_module
from migration_agent.agent import toolbox as toolbox_module
from migration_agent.agent.model import ModelReply, TokenUsage, ToolCall
from migration_agent.agent.service import AgentService
from migration_agent.storage import TaskRepository, open_database
from migration_agent.worker import runtime
from migration_agent.worker.celery_app import (
    QUEUE_MAINTENANCE,
    QUEUE_RESUME,
    QUEUE_START,
    create_celery_app,
)


class FileScriptedModel:
    """Deterministic replies shared by successive worker processes."""

    def __init__(self, replies_path: Path, state_path: Path) -> None:
        self.replies_path = replies_path
        self.state_path = state_path

    def complete(self, messages, tools=None) -> ModelReply:
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        replies = json.loads(self.replies_path.read_text(encoding="utf-8"))
        index = int(state["index"])
        if index >= len(replies):
            raise AssertionError("fault-injection reply script is exhausted")
        item = replies[index]
        next_state = {"index": index + 1, "calls": int(state["calls"]) + 1}
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(next_state), encoding="utf-8")
        temporary.replace(self.state_path)
        return ModelReply(
            content=item.get("content"),
            tool_calls=tuple(
                ToolCall(str(call["id"]), str(call["name"]), str(call["arguments"]))
                for call in item.get("tool_calls", ())
            ),
            usage=TokenUsage(*item.get("usage", (1, 1, 2))),
            finish_reason=item.get("finish_reason"),
        )


def _install_fault(mode: str) -> None:
    if mode in {"before_tool", "after_tool"}:
        original = toolbox_module.apply_patch

        def patched_apply_patch(root: Path, patch: str):
            if mode == "before_tool":
                os._exit(137)
            original(root, patch)
            os._exit(137)

        toolbox_module.apply_patch = patched_apply_patch
    elif mode == "after_checkpoint":

        def stop_before_validation(repository, artifacts_dir, config):
            os._exit(137)

        service_module.run_acceptance = stop_before_validation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("none", "before_tool", "after_tool", "after_checkpoint"),
        default="none",
    )
    parser.add_argument("--replies", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--lease", type=float, default=6.0)
    parser.add_argument("--heartbeat", type=float, default=1.5)
    args = parser.parse_args()

    _install_fault(args.mode)
    model = FileScriptedModel(args.replies, args.state)

    def service_factory() -> AgentService:
        database = open_database()
        return AgentService(
            TaskRepository(database.sessions),
            model=model,
            lease_seconds=args.lease,
            heartbeat_interval_seconds=args.heartbeat,
        )

    runtime.configure_service_factory(service_factory)
    app = create_celery_app()
    app.worker_main(
        [
            "worker",
            "--pool=solo",
            "--loglevel=INFO",
            "-Q",
            ",".join((QUEUE_START, QUEUE_RESUME, QUEUE_MAINTENANCE)),
        ]
    )


if __name__ == "__main__":
    main()
