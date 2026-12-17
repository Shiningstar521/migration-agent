"""Deterministic backend server and state helpers for frontend E2E tests.

This script is test-only.  It runs the real FastAPI app, real AgentService and
real host acceptance against the registered sample, with SQLite storage, an
in-memory LangGraph checkpointer, a scripted model and an in-process dispatcher.
It never opens Redis or calls DeepSeek and does not add production routes.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import queue
import shutil
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import unified_diff
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI
from langgraph.checkpoint.memory import InMemorySaver

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.model import (
    ModelReply,
    StreamChunk,
    TokenUsage,
    ToolCall,
)
from migration_agent.agent.model_settings import ModelTestError
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService
from migration_agent.api import service_adapter as adapter_module
from migration_agent.api.app import create_app
from migration_agent.storage import Database, TaskRepository, open_database
from migration_agent.storage.models import Base

logger = logging.getLogger(__name__)

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK_ROOT = BACKEND / "benchmarks" / "pydantic-v2"
SOURCE = BENCHMARK_ROOT / "source"
CONTRACT = BENCHMARK_ROOT / "acceptance" / "test_sample_contract.py"
TARGET = BENCHMARK_ROOT / "environments" / "target"


def _load_workflow_module():
    path = BACKEND / "scripts" / "run_sample_workflow.py"
    spec = importlib.util.spec_from_file_location("run_sample_workflow", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _unified_patch(relative: str, original: str, migrated: str) -> str:
    return "".join(
        unified_diff(
            original.splitlines(keepends=True),
            migrated.splitlines(keepends=True),
            fromfile=f"a/{relative}",
            tofile=f"b/{relative}",
        )
    )


def _patch() -> str:
    workflow = _load_workflow_module()
    models = (SOURCE / "sample_app" / "models.py").read_text(encoding="utf-8")
    service = (SOURCE / "sample_app" / "service.py").read_text(encoding="utf-8")
    return _unified_patch(
        "sample_app/models.py", models, workflow.MIGRATED_MODELS
    ) + _unified_patch("sample_app/service.py", service, workflow.MIGRATED_SERVICE)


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


def _tool_names(tools: Sequence[Mapping[str, Any]] | None) -> set[str]:
    names: set[str] = set()
    for tool in tools or ():
        if not isinstance(tool, Mapping):
            continue
        name = tool.get("name")
        if not isinstance(name, str):
            function = tool.get("function")
            if isinstance(function, Mapping):
                name = function.get("name")
        if isinstance(name, str):
            names.add(name)
    return names


def _has_successful_apply_patch(messages: Sequence[Mapping[str, Any]]) -> bool:
    for message in messages:
        if message.get("role") != "tool":
            continue
        content = message.get("content")
        if not isinstance(content, str):
            continue
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            continue
        if (
            isinstance(parsed, dict)
            and parsed.get("tool") == "apply_patch"
            and parsed.get("ok") is True
        ):
            return True
    return False


class ScriptedModel:
    """Stateless model replies so multiple E2E tasks can share one service."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls = 0

    def complete(self, messages, tools=None) -> ModelReply:
        self.calls += 1
        if self.delay > 0:
            time.sleep(self.delay)
        if "submit_plan" in _tool_names(tools):
            return ModelReply(
                content=None,
                tool_calls=(ToolCall("plan-1", "submit_plan", json.dumps(_plan())),),
                usage=TokenUsage(100, 50, 150),
            )
        if _has_successful_apply_patch(messages):
            return ModelReply("Migration complete.", (), TokenUsage(10, 5, 15))
        return ModelReply(
            content=None,
            tool_calls=(ToolCall("patch-1", "apply_patch", json.dumps({"patch": _patch()})),),
            usage=TokenUsage(100, 50, 150),
        )


class ScriptedChatModel:
    """Deterministic streaming chat model for E2E tests."""

    def __init__(self) -> None:
        self.calls = 0

    def stream_chat(self, messages, *, temperature=0.3, max_tokens=1024):
        self.calls += 1
        question = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                question = str(message.get("content", ""))
                break
        if "怎么用" in question or "流程" in question or "使用说明" in question:
            reply = "使用流程：新建草稿 → 开始任务 → 确认计划 → 执行与验收 → 结果审查 → 导出补丁。"
        else:
            reply = f"脚本化对话回复：已收到「{question[:60]}」。"
        midpoint = max(1, len(reply) // 2)
        yield StreamChunk(text=reply[:midpoint])
        yield StreamChunk(text=reply[midpoint:])
        yield StreamChunk(usage=TokenUsage(20, 10, 30))


def _scripted_test_model_connection(config) -> int:
    key = config.api_key
    if key.startswith("sk-test"):
        return 12
    if "model_not_found" in key:
        raise ModelTestError("model_not_found")
    if "timeout" in key:
        raise ModelTestError("timeout")
    if "unreachable" in key:
        raise ModelTestError("unreachable")
    if "badurl" in key:
        raise ModelTestError("invalid_url")
    raise ModelTestError("invalid_key")


class InProcessDispatcher:
    """Serial in-process JobDispatcher for deterministic E2E execution."""

    def __init__(self, service: AgentService) -> None:
        self.service = service
        self._queue: queue.Queue[tuple[str, str] | None] = queue.Queue()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run,
            name="frontend-e2e-dispatcher",
            daemon=True,
        )
        self._thread.start()

    def enqueue_start(self, run_id: str) -> None:
        self._queue.put(("start", run_id))

    def enqueue_resume(self, run_id: str) -> None:
        self._queue.put(("resume", run_id))

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            kind, run_id = item
            try:
                if kind == "start":
                    self.service.execute_start(run_id)
                else:
                    self.service.execute_resume(run_id)
            except Exception:
                logger.exception("e2e dispatcher job failed kind=%s run_id=%s", kind, run_id)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put(None)
        self._thread.join(timeout=5)


@dataclass
class E2EContext:
    app: FastAPI
    service: AgentService
    repository: TaskRepository
    database: Database
    dispatcher: InProcessDispatcher
    work_dir: Path
    _previous_model_test: Any = None

    def close(self) -> None:
        if self._previous_model_test is not None:
            adapter_module.test_model_connection = self._previous_model_test
            self._previous_model_test = None
        self.dispatcher.close()
        self.database.engine.dispose()


def _database_url(work_dir: Path) -> str:
    return f"sqlite+pysqlite:///{(work_dir / 'e2e.db').as_posix()}"


def open_state_database(work_dir: Path) -> Database:
    work_dir.mkdir(parents=True, exist_ok=True)
    database = open_database(_database_url(work_dir))
    Base.metadata.create_all(database.engine)
    return database


def task_repository(database: Database) -> TaskRepository:
    return TaskRepository(database.sessions)


def task_payload(work_dir: Path) -> dict[str, Any]:
    return {
        "source": str(SOURCE),
        "acceptance": str(CONTRACT),
        "workspace_root": str((work_dir / "tasks").resolve()),
        "validation_mode": "host",
        "target_project": str(TARGET),
        "timeout_seconds": 120.0,
        "budget": {
            "max_model_calls": 12,
            "max_tool_calls": 30,
            "max_repair_rounds": 2,
            "max_tokens": 200_000,
            "max_seconds": 600.0,
            "max_execute_turns": 10,
            "max_plan_attempts": 2,
            "max_tool_failures": 4,
            "max_context_chars": 120_000,
        },
        "max_context_files": 5,
        "max_context_bytes": 10_000,
    }


E2E_FIXTURE_BUDGET = AgentBudget(
    max_model_calls=12,
    max_tool_calls=30,
    max_repair_rounds=2,
    max_tokens=200_000,
    max_seconds=600,
    max_execute_turns=10,
    max_plan_attempts=2,
    max_tool_failures=4,
    max_context_chars=120_000,
)


def _run_config(work_dir: Path) -> AgentRunConfig:
    return AgentRunConfig(
        source=SOURCE,
        workspace_root=(work_dir / "tasks").resolve(),
        acceptance=CONTRACT,
        validation_mode="host",
        target_project=TARGET,
        timeout_seconds=120.0,
        budget=E2E_FIXTURE_BUDGET,
        max_context_files=5,
        max_context_bytes=10_000,
    )


def build_e2e_context(
    work_dir: Path,
    *,
    model_delay: float = 0.0,
    reset: bool = True,
) -> E2EContext:
    work_dir = work_dir.expanduser().resolve()
    if reset:
        shutil.rmtree(work_dir, ignore_errors=True)
    database = open_state_database(work_dir)
    repository = task_repository(database)
    saver = InMemorySaver()

    @contextmanager
    def checkpointer_factory(_url=None):
        yield saver

    service = AgentService(
        repository,
        checkpointer_url="postgresql+psycopg://unused",
        checkpointer_factory=checkpointer_factory,
        model=ScriptedModel(delay=model_delay),
        lease_seconds=60.0,
    )
    repository.delete_app_settings()
    os.environ.pop("DEEPSEEK_API_KEY", None)
    previous_model_test = adapter_module.test_model_connection
    adapter_module.test_model_connection = _scripted_test_model_connection
    dispatcher = InProcessDispatcher(service)
    app = create_app(
        service=service,
        dispatcher=dispatcher,
        chat_model_factory=lambda _config: ScriptedChatModel(),
    )
    return E2EContext(
        app=app,
        service=service,
        repository=repository,
        database=database,
        dispatcher=dispatcher,
        work_dir=work_dir,
        _previous_model_test=previous_model_test,
    )


def create_run_state(
    work_dir: Path,
    state: Literal["queued", "interrupted", "paused", "budget_exhausted"],
) -> dict[str, str]:
    if state not in {"queued", "interrupted", "paused", "budget_exhausted"}:
        raise ValueError(f"unsupported state: {state}")
    work_dir = work_dir.expanduser().resolve()
    database = open_state_database(work_dir)
    try:
        repository = task_repository(database)
        service = AgentService(
            repository,
            checkpointer_url="postgresql+psycopg://unused",
        )
        prepared = service.prepare_start(_run_config(work_dir))
        run_id = prepared["run_id"]
        if state == "interrupted":
            claimed = repository.claim_run(
                run_id,
                worker_id="dead-worker",
                lease_seconds=60,
            )
            if claimed is None:
                raise RuntimeError(f"could not claim run {run_id}")
            repository.interrupt_expired_leases(
                run_id=run_id,
                now=datetime.now(UTC) + timedelta(seconds=120),
            )
        elif state == "paused":
            claimed = repository.claim_run(
                run_id,
                worker_id="e2e-pause",
                lease_seconds=60,
            )
            if claimed is None:
                raise RuntimeError(f"could not claim run {run_id}")
            repository.request_pause(run_id)
            paused = repository.mark_paused(
                run_id,
                worker_id="e2e-pause",
                usage={
                    "model_calls": 2,
                    "tool_calls": 1,
                    "total_tokens": 300,
                    "max_model_calls": 12,
                    "max_tokens": 200_000,
                },
                source_unchanged=True,
            )
            if paused is None:
                raise RuntimeError(f"could not pause run {run_id}")
        elif state == "budget_exhausted":
            claimed = repository.claim_run(
                run_id,
                worker_id="e2e-budget",
                lease_seconds=60,
            )
            if claimed is None:
                raise RuntimeError(f"could not claim run {run_id}")
            repository.finish_run(
                run_id,
                "failed",
                stop_reason="model_call_limit",
                error_code="budget_exhausted",
                error_message="模型调用次数达到上限（12/12），任务已停止并保留已完成的修改。",
                usage={
                    "model_calls": 12,
                    "tool_calls": 21,
                    "total_tokens": 196_400,
                    "max_model_calls": 12,
                    "max_tokens": 200_000,
                },
                source_unchanged=True,
                worker_id="e2e-budget",
            )
        return {"task_id": prepared["task_id"], "run_id": run_id}
    finally:
        database.engine.dispose()


def _serve(port: int, work_dir: Path, model_delay: float) -> int:
    work_dir = work_dir.expanduser().resolve()
    context = build_e2e_context(work_dir, model_delay=model_delay)
    os.environ["MIGRATION_AGENT_ALLOWED_ROOTS"] = os.pathsep.join(
        [str(BENCHMARK_ROOT), str(work_dir)]
    )
    try:
        import uvicorn

        uvicorn.run(context.app, host="127.0.0.1", port=port, log_level="info")
    finally:
        context.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Run the deterministic E2E backend.")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--work-dir", type=Path, required=True)
    serve.add_argument("--model-delay", type=float, default=0.0)
    create = commands.add_parser(
        "create-run",
        help="Create a queued/interrupted/paused/budget_exhausted run.",
    )
    create.add_argument("--work-dir", type=Path, required=True)
    create.add_argument(
        "--state",
        choices=("queued", "interrupted", "paused", "budget_exhausted"),
        required=True,
    )
    args = parser.parse_args(argv)

    if args.command == "create-run":
        print(json.dumps(create_run_state(args.work_dir, args.state), ensure_ascii=False))
        return 0
    return _serve(args.port, args.work_dir, args.model_delay)


if __name__ == "__main__":
    raise SystemExit(main())
