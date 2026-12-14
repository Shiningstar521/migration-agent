"""Cross-process Agent service tests backed by PostgreSQL."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import delete

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.checkpointer import (
    open_postgres_checkpointer,
    setup_postgres_checkpointer,
)
from migration_agent.agent.model import ModelReply, TokenUsage, ToolCall
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService
from migration_agent.agent.validation import ValidationOutcome
from migration_agent.storage import (
    RunStatus,
    TaskRepository,
    open_database,
)
from migration_agent.storage.models import Task

POSTGRES_URL = os.environ.get("MIGRATION_AGENT_TEST_DATABASE_URL")


class ScriptedModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def complete(self, messages, tools=None):
        self.requests.append({"messages": list(messages), "tools": tools})
        if not self.replies:
            raise AssertionError("The scripted model has no reply left.")
        return self.replies.pop(0)


class ScriptedValidation:
    def __init__(self):
        self.calls = 0

    def __call__(self, repository, artifacts_dir):
        self.calls += 1
        return ValidationOutcome(True, 0, False, "passed", "", mode="host")


def _plan_reply() -> ModelReply:
    plan = {
        "summary": "Change the value assignment.",
        "files": ["app.py"],
        "steps": ["Replace the value."],
        "validation": "Run the registered acceptance command.",
        "risks": [],
    }
    return ModelReply(
        content=None,
        tool_calls=(ToolCall("plan-1", "submit_plan", json.dumps(plan)),),
        usage=TokenUsage(5, 2, 7),
    )


def _patch_reply() -> ModelReply:
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"
    return ModelReply(
        content=None,
        tool_calls=(ToolCall("patch-1", "apply_patch", json.dumps({"patch": patch})),),
        usage=TokenUsage(5, 2, 7),
    )


def _done_reply() -> ModelReply:
    return ModelReply(content="done", tool_calls=(), usage=TokenUsage(3, 1, 4))


def _setup(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    return source, contract, target


def _config(tmp_path: Path, source: Path, contract: Path, target: Path) -> AgentRunConfig:
    return AgentRunConfig(
        source=source,
        workspace_root=tmp_path / "tasks",
        acceptance=contract,
        validation_mode="host",
        target_project=target,
        budget=AgentBudget(max_model_calls=10, max_tool_calls=10),
        max_context_files=5,
        max_context_bytes=10_000,
        timeout_seconds=30.0,
    )


@pytest.fixture()
def service():
    if not POSTGRES_URL:
        pytest.skip("MIGRATION_AGENT_TEST_DATABASE_URL is not set")
    setup_postgres_checkpointer(POSTGRES_URL)
    database = open_database(POSTGRES_URL)
    repository = TaskRepository(database.sessions)
    service = AgentService(repository, checkpointer_url=POSTGRES_URL)
    created_tasks: list[str] = []
    thread_ids: list[str] = []
    try:
        yield service, database, created_tasks, thread_ids
    finally:
        with database.sessions.begin() as session:
            for task_id in created_tasks:
                session.execute(delete(Task).where(Task.id == UUID(task_id)))
        if thread_ids:
            with open_postgres_checkpointer(POSTGRES_URL) as saver:
                for thread_id in thread_ids:
                    saver.delete_thread(thread_id)
        database.engine.dispose()


def test_service_pauses_and_resumes_in_new_instance(service, tmp_path: Path):
    service_object, database, created_tasks, thread_ids = service
    source, contract, target = _setup(tmp_path)
    config = _config(tmp_path, source, contract, target)

    first = service_object.start(
        config,
        model=ScriptedModel([_plan_reply()]),
        validation_runner=ScriptedValidation(),
    )
    created_tasks.append(first["task_id"])
    thread_ids.append(first["thread_id"])

    assert first["status"] == "awaiting_confirmation"
    assert first["plan"]["summary"] == "Change the value assignment."
    run = service_object.repository.get_run(first["run_id"])
    assert run.status == RunStatus.AWAITING_CONFIRMATION.value
    assert run.start_checkpoint
    workspace = Path(first["repository"])
    task_directory = Path(first["task_directory"])
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert (task_directory / "artifacts" / "initial-snapshot.json").is_file()
    artifact_kinds = {
        artifact.kind for artifact in service_object.repository.list_artifacts(first["run_id"])
    }
    assert {"analysis", "context", "initial_snapshot", "source_fingerprint"} <= (artifact_kinds)
    assert {"trace", "result"} <= artifact_kinds
    trace_data = json.loads(
        (task_directory / "artifacts" / "agent-trace.json").read_text(encoding="utf-8")
    )
    trace_events = [event["event"] for event in trace_data["events"]]
    assert {"run_start", "interrupt", "run_paused"} <= set(trace_events)

    database.engine.dispose()
    database2 = open_database(POSTGRES_URL)
    repository2 = TaskRepository(database2.sessions)
    service2 = AgentService(repository2, checkpointer_url=POSTGRES_URL)
    validation = ScriptedValidation()
    second = service2.confirm(
        first["run_id"],
        approved=True,
        model=ScriptedModel([_patch_reply(), _done_reply()]),
        validation_runner=validation,
    )

    assert second["status"] == "success"
    assert second["source_unchanged"] is True
    assert second["checkpoint"]
    assert second["task_directory"] == first["task_directory"]
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    assert len(list((tmp_path / "tasks").iterdir())) == 1
    assert second["usage"]["model_calls"] == 3
    assert validation.calls == 1
    finished_run = repository2.get_run(first["run_id"])
    assert finished_run.status == RunStatus.SUCCEEDED.value
    assert finished_run.result_checkpoint
    final_artifacts = {artifact.kind for artifact in repository2.list_artifacts(first["run_id"])}
    assert "diff" in final_artifacts
    trace_data = json.loads(
        (task_directory / "artifacts" / "agent-trace.json").read_text(encoding="utf-8")
    )
    assert trace_data["events"][-1]["event"] == "run_end"
    database2.engine.dispose()


def test_service_rejects_plan_without_resuming(service, tmp_path: Path):
    service_object, _database, created_tasks, thread_ids = service
    source, contract, target = _setup(tmp_path)
    config = _config(tmp_path, source, contract, target)

    first = service_object.start(
        config,
        model=ScriptedModel([_plan_reply()]),
        validation_runner=ScriptedValidation(),
    )
    created_tasks.append(first["task_id"])
    thread_ids.append(first["thread_id"])

    result = service_object.confirm(first["run_id"], approved=False)

    assert result["status"] == "plan_rejected"
    assert result["confirmed"] is False
    assert service_object.repository.get_run(first["run_id"]).status == (RunStatus.CANCELLED.value)
    workspace = Path(first["repository"])
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"


def test_service_status_reports_paused_run(service, tmp_path: Path):
    service_object, _database, created_tasks, thread_ids = service
    source, contract, target = _setup(tmp_path)
    config = _config(tmp_path, source, contract, target)

    first = service_object.start(
        config,
        model=ScriptedModel([_plan_reply()]),
        validation_runner=ScriptedValidation(),
    )
    created_tasks.append(first["task_id"])
    thread_ids.append(first["thread_id"])

    status = service_object.status(first["run_id"])

    assert status["run"]["status"] == "awaiting_confirmation"
    assert status["run"]["thread_id"] == first["thread_id"]
    assert status["run"]["plan"]["summary"] == "Change the value assignment."
    assert any(event["type"] == "plan_ready" for event in status["events"])
    assert any(artifact["kind"] == "initial_snapshot" for artifact in status["artifacts"])
