"""Replay the agent graph with a scripted model and the real acceptance contract.

This does not call an external model. It is a deterministic check that the graph,
tool dispatch, task copy, real acceptance command and artifacts work together.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from difflib import unified_diff
from pathlib import Path

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.model import ModelReply, TokenUsage, ToolCall
from migration_agent.agent.runner import AgentRunConfig, run_agent

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK = BACKEND / "benchmarks" / "pydantic-v2"
SOURCE = BENCHMARK / "source"
CONTRACT = BENCHMARK / "acceptance" / "test_sample_contract.py"
TARGET_ENV = BENCHMARK / "environments" / "target"


def _unified_patch(relative: str, original: str, migrated: str) -> str:
    return "".join(
        unified_diff(
            original.splitlines(keepends=True),
            migrated.splitlines(keepends=True),
            fromfile=f"a/{relative}",
            tofile=f"b/{relative}",
        )
    )


def _load_workflow():
    spec = importlib.util.spec_from_file_location(
        "run_sample_workflow", BACKEND / "scripts" / "run_sample_workflow.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScriptedModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def complete(self, messages, tools=None):
        self.calls += 1
        return self.replies.pop(0)


def _patch() -> str:
    workflow = _load_workflow()
    models = (SOURCE / "sample_app" / "models.py").read_text(encoding="utf-8")
    service = (SOURCE / "sample_app" / "service.py").read_text(encoding="utf-8")
    return _unified_patch("sample_app/models.py", models, workflow.MIGRATED_MODELS) + (
        _unified_patch("sample_app/service.py", service, workflow.MIGRATED_SERVICE)
    )


def _plan() -> dict[str, object]:
    return {
        "summary": "Migrate the sample models and service to Pydantic V2.",
        "files": ["sample_app/models.py", "sample_app/service.py"],
        "steps": [
            "Replace V1 validators and Config with V2 APIs.",
            "Use model_validate and model_dump in the service.",
        ],
        "validation": "Run the registered acceptance contract.",
        "risks": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["host", "docker"], default="host")
    parser.add_argument("--workspace", type=Path, default=BACKEND / "work" / "agent-tasks")
    parser.add_argument("--image", default="migration-agent-runner:py312")
    args = parser.parse_args(argv)

    plan = _plan()
    model = ScriptedModel(
        [
            ModelReply(
                None,
                (ToolCall("plan-1", "submit_plan", json.dumps(plan)),),
                TokenUsage(100, 50, 150),
            ),
            ModelReply(
                None,
                (ToolCall("patch-1", "apply_patch", json.dumps({"patch": _patch()})),),
                TokenUsage(100, 50, 150),
            ),
            ModelReply("Migration complete.", (), TokenUsage(10, 5, 15)),
        ]
    )
    config = AgentRunConfig(
        source=SOURCE,
        workspace_root=args.workspace,
        acceptance=CONTRACT,
        validation_mode=args.mode,
        target_project=TARGET_ENV if args.mode == "host" else None,
        image=args.image,
        budget=AgentBudget(max_repair_rounds=0),
        auto_confirm=True,
    )
    result = run_agent(config, model=model, confirm=lambda plan: True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "success" and result["source_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
