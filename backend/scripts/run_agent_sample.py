"""Run the single-task agent against the fixed Pydantic sample."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.runner import AgentRunConfig, run_agent

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK = BACKEND / "benchmarks" / "pydantic-v2"
SOURCE = BENCHMARK / "source"
CONTRACT = BENCHMARK / "acceptance" / "test_sample_contract.py"
TARGET_ENV = BENCHMARK / "environments" / "target"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["host", "docker"], default="host")
    parser.add_argument("--workspace", type=Path, default=BACKEND / "work" / "agent-tasks")
    parser.add_argument("--image", default="migration-agent-runner:py312")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--model", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--max-model-calls", type=int, default=12)
    parser.add_argument("--max-tool-calls", type=int, default=30)
    parser.add_argument("--max-repair-rounds", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=200_000)
    parser.add_argument("--max-seconds", type=float, default=600.0)
    parser.add_argument("--max-execute-turns", type=int, default=10)
    parser.add_argument("--max-plan-attempts", type=int, default=2)
    parser.add_argument("--max-tool-failures", type=int, default=4)
    parser.add_argument("--max-context-chars", type=int, default=120_000)
    args = parser.parse_args(argv)

    if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
        parser.error("DEEPSEEK_API_KEY is not set; configure it before running the agent.")
    config = AgentRunConfig(
        source=SOURCE,
        workspace_root=args.workspace,
        acceptance=CONTRACT,
        validation_mode=args.mode,
        target_project=TARGET_ENV if args.mode == "host" else None,
        image=args.image,
        timeout_seconds=300.0,
        budget=AgentBudget(
            max_model_calls=args.max_model_calls,
            max_tool_calls=args.max_tool_calls,
            max_repair_rounds=args.max_repair_rounds,
            max_tokens=args.max_tokens,
            max_seconds=args.max_seconds,
            max_execute_turns=args.max_execute_turns,
            max_plan_attempts=args.max_plan_attempts,
            max_tool_failures=args.max_tool_failures,
            max_context_chars=args.max_context_chars,
        ),
        auto_confirm=args.yes,
        model_name=args.model,
        base_url=args.base_url,
    )
    result = run_agent(config)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "success" and result["source_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
