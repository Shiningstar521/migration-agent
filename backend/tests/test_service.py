"""Cross-process Agent service tests backed by PostgreSQL."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import delete, update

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
from migration_agent.storage.models import Run, Task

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
    (target / "pyproject.toml").write_text('[project]\nname = "target"\n', encoding="utf-8")
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")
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
def service(monkeypatch):
    if not POSTGRES_URL:
        pytest.skip("MIGRATION_AGENT_TEST_DATABASE_URL is not set")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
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
    final_status = service2.status(first["run_id"], include_preflight=True)
    assert final_status["run"]["source_unchanged"] is True
    assert final_status["preflight"]["required_action"] == "none"
    assert final_status["preflight"]["resumable"] is False
    database2.engine.dispose()


def test_service_prepare_execute_and_deferred_confirm(service, tmp_path: Path):
    service_object, _database, created_tasks, thread_ids = service
    source, contract, target = _setup(tmp_path)
    config = _config(tmp_path, source, contract, target)
    model = ScriptedModel([_plan_reply(), _patch_reply(), _done_reply()])
    validation = ScriptedValidation()

    prepared = service_object.prepare_start(config)
    created_tasks.append(prepared["task_id"])
    thread_ids.append(prepared["thread_id"])

    assert prepared["status"] == RunStatus.QUEUED.value
    assert prepared["run_id"]
    assert prepared["thread_id"]
    run = service_object.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.QUEUED.value
    workspace = Path(run.workspace_path)
    assert not workspace.exists()
    assert model.requests == []

    started = service_object.execute_start(
        prepared["run_id"],
        model=model,
        validation_runner=validation,
    )
    assert started["status"] == "awaiting_confirmation"
    assert workspace.is_dir()
    assert service_object.repository.get_run(prepared["run_id"]).start_checkpoint
    assert len(model.requests) == 1

    duplicate_start = service_object.execute_start(
        prepared["run_id"],
        model=model,
        validation_runner=validation,
    )
    assert duplicate_start["claimed"] is False
    assert duplicate_start["status"] == RunStatus.AWAITING_CONFIRMATION.value
    assert len(model.requests) == 1

    confirmed = service_object.request_confirmation(prepared["run_id"], approved=True)
    assert confirmed["status"] == RunStatus.QUEUED.value
    assert len(model.requests) == 1
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"

    resumed = service_object.execute_resume(
        prepared["run_id"],
        model=model,
        validation_runner=validation,
    )
    assert resumed["status"] == "success"
    assert validation.calls == 1
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 2\n"

    duplicate_resume = service_object.execute_resume(
        prepared["run_id"],
        model=model,
        validation_runner=validation,
    )
    assert duplicate_resume["claimed"] is False
    assert duplicate_resume["status"] == RunStatus.SUCCEEDED.value
    assert validation.calls == 1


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

    status = service_object.status(first["run_id"], include_preflight=True)

    assert status["run"]["status"] == "awaiting_confirmation"
    assert status["run"]["thread_id"] == first["thread_id"]
    assert status["run"]["plan"]["summary"] == "Change the value assignment."
    assert any(event["type"] == "plan_ready" for event in status["events"])
    assert any(artifact["kind"] == "initial_snapshot" for artifact in status["artifacts"])
    assert status["preflight"]["required_action"] == "confirm"
    assert status["preflight"]["resumable"] is True


def test_preflight_accepts_paused_and_queued_run(service, tmp_path: Path):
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

    paused = service_object.preflight_resume(first["run_id"])
    assert paused["status"] == "awaiting_confirmation"
    assert paused["resumable"] is True
    assert paused["required_action"] == "confirm"
    assert paused["errors"] == []
    assert paused["graph"]["next"] == ["confirm"]
    assert paused["graph"]["interrupts"] > 0
    assert paused["graph"]["plan"] == service_object.repository.get_run(first["run_id"]).plan
    schema = paused["graph"]["response_schema"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["approved"]["type"] == "boolean"
    assert schema["required"] == ["approved"]
    assert {
        "db_status",
        "workspace",
        "initial_snapshot",
        "source_fingerprint",
        "start_checkpoint",
        "graph_thread",
        "graph_interrupt",
        "plan",
    } <= {check["name"] for check in paused["checks"]}

    service_object.repository.record_confirmation(first["run_id"], approved=True)
    queued = service_object.preflight_resume(first["run_id"])
    assert queued["status"] == "queued"
    assert queued["resumable"] is True
    assert queued["required_action"] == "resume"
    assert queued["graph"]["next"] == ["confirm"]


def test_preflight_treats_cancelled_run_as_terminal(service, tmp_path: Path):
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
    service_object.confirm(first["run_id"], approved=False)

    preflight = service_object.preflight_resume(first["run_id"])

    assert preflight["status"] == "cancelled"
    assert preflight["resumable"] is False
    assert preflight["required_action"] == "none"
    assert preflight["graph"] is None
    db_check = next(check for check in preflight["checks"] if check["name"] == "db_status")
    assert db_check["ok"] is False


def test_preflight_detects_missing_workspace(service, tmp_path: Path):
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
    workspace = Path(first["repository"])
    workspace.rename(workspace.with_name("repo-missing"))

    preflight = service_object.preflight_resume(first["run_id"])

    assert preflight["resumable"] is False
    workspace = next(check for check in preflight["checks"] if check["name"] == "workspace")
    assert workspace["ok"] is False


def test_preflight_detects_plan_mismatch(service, tmp_path: Path):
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
    service_object.repository.set_run_plan(
        first["run_id"],
        plan={"summary": "different plan"},
    )

    preflight = service_object.preflight_resume(first["run_id"])

    assert preflight["resumable"] is False
    plan_check = next(check for check in preflight["checks"] if check["name"] == "plan")
    assert plan_check["ok"] is False
    assert plan_check["detail"]["reason"] == "plan_mismatch"


def test_preflight_backfills_missing_db_plan(service, tmp_path: Path):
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
    with database.sessions.begin() as session:
        session.execute(update(Run).where(Run.id == UUID(first["run_id"])).values(plan=None))

    preflight = service_object.preflight_resume(first["run_id"])
    assert preflight["resumable"] is True
    assert "backfill_plan" in preflight["repair_actions"]

    result = service_object.confirm(
        first["run_id"],
        approved=True,
        model=ScriptedModel([_patch_reply(), _done_reply()]),
        validation_runner=ScriptedValidation(),
    )
    assert result["status"] == "success"
    assert service_object.repository.get_run(first["run_id"]).plan == (preflight["graph"]["plan"])


def test_preflight_reports_expired_lease_and_reconciles(service, tmp_path: Path):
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
    with database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == UUID(first["run_id"]))
            .values(
                status="running",
                worker_id="stale-worker",
                lease_expires_at=datetime.now(UTC) - timedelta(seconds=5),
            )
        )
        session.execute(
            update(Task).where(Task.id == UUID(first["task_id"])).values(status="running")
        )

    before = service_object.preflight_resume(first["run_id"])
    assert before["resumable"] is False
    assert before["required_action"] == "reconcile"
    lease_check = next(check for check in before["checks"] if check["name"] == "lease")
    assert lease_check["ok"] is False

    interrupted = service_object.reconcile_expired_leases()
    assert first["run_id"] in interrupted
    after = service_object.preflight_resume(first["run_id"])
    assert after["resumable"] is True
    assert after["required_action"] == "requeue"
    assert service_object.repository.get_run(first["run_id"]).status == (
        RunStatus.INTERRUPTED.value
    )


def test_agent_service_uses_injected_checkpointer_factory(tmp_path: Path) -> None:
    from contextlib import contextmanager

    from langgraph.checkpoint.memory import InMemorySaver

    from migration_agent.storage.models import Base

    source, contract, target = _setup(tmp_path)
    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'inject.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    saver = InMemorySaver()
    calls: list[str | None] = []

    @contextmanager
    def factory(url=None):
        calls.append(url)
        yield saver

    service = AgentService(
        repository,
        checkpointer_url="postgresql+psycopg://unused",
        checkpointer_factory=factory,
        model=ScriptedModel([_plan_reply()]),
        validation_runner=ScriptedValidation(),
        lease_seconds=60.0,
        heartbeat_enabled=False,
    )
    try:
        prepared = service.prepare_start(_config(tmp_path, source, contract, target))
        result = service.execute_start(prepared["run_id"])
        assert result["status"] == "awaiting_confirmation"
        assert calls == ["postgresql+psycopg://unused"]
    finally:
        database.engine.dispose()
