"""Replay the agent graph with a scripted model and the real acceptance contract.

This does not call an external model. It is a deterministic check that the graph,
tool dispatch, task copy, real acceptance command and artifacts work together.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
from dataclasses import replace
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


def _patches(*, repair: bool) -> tuple[str, ...]:
    workflow = _load_workflow()
    models = (SOURCE / "sample_app" / "models.py").read_text(encoding="utf-8")
    service = (SOURCE / "sample_app" / "service.py").read_text(encoding="utf-8")
    final_models = workflow.MIGRATED_MODELS
    first_models = (
        final_models.replace("nickname: Optional[str] = None", "nickname: Optional[str]")
        if repair
        else final_models
    )
    first_patch = _unified_patch("sample_app/models.py", models, first_models) + _unified_patch(
        "sample_app/service.py", service, workflow.MIGRATED_SERVICE
    )
    if repair:
        return first_patch, _unified_patch("sample_app/models.py", first_models, final_models)
    return (first_patch,)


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
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument(
        "--repair", action="store_true", help="replay a failed check and its repair"
    )
    scenario.add_argument(
        "--compare-repair",
        action="store_true",
        help="compare the same failure with repair on and off",
    )
    args = parser.parse_args(argv)

    if args.mode == "host":
        sync = subprocess.run(["uv", "sync", "--locked", "--project", str(TARGET_ENV)], check=False)
        if sync.returncode != 0:
            return sync.returncode

    replies = [
        ModelReply(
            None,
            (ToolCall("plan-1", "submit_plan", json.dumps(_plan())),),
            TokenUsage(100, 50, 150),
        ),
    ]
    repair_rounds = int(args.repair or args.compare_repair)
    for index, patch in enumerate(_patches(repair=bool(repair_rounds)), start=1):
        replies.extend(
            [
                ModelReply(
                    None,
                    (ToolCall(f"patch-{index}", "apply_patch", json.dumps({"patch": patch})),),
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
        budget=AgentBudget(max_repair_rounds=repair_rounds),
        auto_confirm=True,
    )
    result = run_agent(config, model=ScriptedModel(replies), confirm=lambda plan: True)
    passed = (
        result["status"] == "success"
        and result["source_unchanged"]
        and result["repair_round"] == repair_rounds
    )
    if args.compare_repair:
        control_config = replace(config, budget=replace(config.budget, max_repair_rounds=0))
        control = run_agent(control_config, model=ScriptedModel(replies), confirm=lambda plan: True)
        passed = (
            passed
            and control["status"] == "validation_failed"
            and control["stop_reason"] == "max_repair_rounds"
            and control["source_unchanged"]
            and control["repair_round"] == 0
            and "nickname" in control["validation"]["stdout"]
        )
        fields = ("status", "repair_round", "validation", "source_unchanged", "usage", "trace")
        result = {
            "with_repair": {field: result[field] for field in fields},
            "without_repair": {field: control[field] for field in fields},
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
