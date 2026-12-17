"""Stage 6.5 fault-injection acceptance tests.

Each test kills the worker abruptly (``WorkerCrash`` derives from
``BaseException`` so the service's ``except Exception`` handling is bypassed,
matching a real process loss), then recovers through lease expiry and
reconciliation.  The three injection points are:

* before a tool executes (model reply received, workspace untouched);
* after a tool effect but before the graph checkpoint is written;
* after the graph checkpoint is written (validation not yet run).

Every recovery asserts database state, graph progress, workspace files and
artifacts stay consistent.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from migration_agent.agent import service as service_module
from migration_agent.agent import toolbox as toolbox_module
from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.model import ModelReply, TokenUsage, ToolCall
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService
from migration_agent.agent.validation import ValidationOutcome
from migration_agent.storage import Database, RunStatus, TaskRepository, open_database
from migration_agent.storage.models import Base

PATCH = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"


class WorkerCrash(BaseException):
    """Abrupt worker loss that bypasses service error handling."""


class ScriptedModel:
    def __init__(self, replies: list[ModelReply]) -> None:
        self.replies = list(replies)
        self.requests: list[dict] = []

    def complete(self, messages, tools=None) -> ModelReply:
        self.requests.append({"messages": list(messages), "tools": tools})
        if not self.replies:
            raise AssertionError("The scripted model has no reply left.")
        return self.replies.pop(0)


class ScriptedValidation:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, repository: Path, artifacts_dir: Path) -> ValidationOutcome:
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


def _patch_reply(call_id: str = "patch-1") -> ModelReply:
    return ModelReply(
        content=None,
        tool_calls=(ToolCall(call_id, "apply_patch", json.dumps({"patch": PATCH})),),
        usage=TokenUsage(5, 2, 7),
    )


def _new_file_reply(call_id: str, value: int) -> ModelReply:
    patch = f"--- /dev/null\n+++ b/new_module.py\n@@ -0,0 +1 @@\n+created = {value}\n"
    return ModelReply(
        content=None,
        tool_calls=(ToolCall(call_id, "apply_patch", json.dumps({"patch": patch})),),
        usage=TokenUsage(5, 2, 7),
    )


def _done_reply() -> ModelReply:
    return ModelReply(content="done", tool_calls=(), usage=TokenUsage(3, 1, 4))


@dataclass
class FaultHarness:
    service: AgentService
    repository: TaskRepository
    database: Database
    model: ScriptedModel
    validation: ScriptedValidation
    workspace: Path
    run_id: str

    @property
    def artifacts_dir(self) -> Path:
        return self.workspace.parent / "artifacts"

    def events(self) -> list:
        return self.repository.list_events(run_id=self.run_id)

    def event_types(self) -> list[str]:
        return [event.type for event in self.events()]

    def app_text(self) -> str:
        return (self.workspace / "app.py").read_text(encoding="utf-8")


@pytest.fixture()
def fault_env(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    (target / "pyproject.toml").write_text('[project]\nname = "target"\n', encoding="utf-8")
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'fault.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    saver = InMemorySaver()

    @contextmanager
    def fake_checkpointer(_url=None):
        yield saver

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", fake_checkpointer)

    def build(replies: list[ModelReply]) -> FaultHarness:
        model = ScriptedModel(list(replies))
        validation = ScriptedValidation()
        service = AgentService(
            repository,
            checkpointer_url="postgresql+psycopg://unused",
            model=model,
            validation_runner=validation,
            lease_seconds=60.0,
            heartbeat_enabled=False,
        )
        config = AgentRunConfig(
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
        prepared = service.prepare_start(config)
        run_id = prepared["run_id"]
        assert service.execute_start(run_id)["status"] == "awaiting_confirmation"
        service.request_confirmation(run_id, approved=True)
        run = repository.get_run(run_id)
        return FaultHarness(
            service=service,
            repository=repository,
            database=database,
            model=model,
            validation=validation,
            workspace=Path(run.workspace_path),
            run_id=run_id,
        )

    try:
        yield build
    finally:
        database.engine.dispose()


def _recover(harness: FaultHarness) -> dict:
    future = datetime.now(UTC) + timedelta(seconds=120)
    assert harness.repository.interrupt_expired_leases(now=future)
    actions = harness.service.recover_interrupted_runs(now=future)
    assert actions == [{"run_id": harness.run_id, "action": "resume"}]
    assert harness.repository.get_run(harness.run_id).status == RunStatus.QUEUED.value
    return harness.service.execute_resume(harness.run_id)


def test_crash_before_tool_execution_recovers_without_partial_effect(
    fault_env, monkeypatch
) -> None:
    harness = fault_env(
        [_plan_reply(), _patch_reply("patch-1"), _patch_reply("patch-2"), _done_reply()]
    )
    original = toolbox_module.apply_patch

    def crash_before(root: Path, patch: str):
        raise WorkerCrash("crash before tool effect")

    monkeypatch.setattr(toolbox_module, "apply_patch", crash_before)
    with pytest.raises(WorkerCrash):
        harness.service.execute_resume(harness.run_id)
    monkeypatch.setattr(toolbox_module, "apply_patch", original)

    crashed = harness.repository.get_run(harness.run_id)
    assert crashed.status == RunStatus.RUNNING.value
    assert crashed.worker_id is not None
    assert harness.app_text() == "value = 1\n"

    result = _recover(harness)

    assert result["status"] == "success"
    run = harness.repository.get_run(harness.run_id)
    assert run.status == RunStatus.SUCCEEDED.value
    assert run.worker_id is None
    assert run.source_unchanged is True
    assert harness.app_text() == "value = 2\n"
    assert len(harness.model.requests) == 4
    assert harness.validation.calls == 1
    types = harness.event_types()
    assert {"lease_expired", "run_requeued", "run_claimed", "tool_call"} <= set(types)
    assert "workspace_restored" not in types
    tool_events = [event for event in harness.events() if event.type == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0].payload["ok"] is True
    result_data = json.loads(
        (harness.artifacts_dir / "agent-result.json").read_text(encoding="utf-8")
    )
    assert result_data["status"] == "success"
    assert result_data["changed_files"] == ["app.py"]


def test_crash_after_tool_effect_restores_checkpoint_and_replays(fault_env, monkeypatch) -> None:
    harness = fault_env(
        [_plan_reply(), _patch_reply("patch-1"), _patch_reply("patch-2"), _done_reply()]
    )
    original = toolbox_module.apply_patch

    def crash_after(root: Path, patch: str):
        original(root, patch)
        raise WorkerCrash("crash after tool effect, before checkpoint")

    monkeypatch.setattr(toolbox_module, "apply_patch", crash_after)
    with pytest.raises(WorkerCrash):
        harness.service.execute_resume(harness.run_id)
    monkeypatch.setattr(toolbox_module, "apply_patch", original)

    crashed = harness.repository.get_run(harness.run_id)
    assert crashed.status == RunStatus.RUNNING.value
    assert harness.app_text() == "value = 2\n"

    result = _recover(harness)

    assert result["status"] == "success"
    assert harness.repository.get_run(harness.run_id).status == RunStatus.SUCCEEDED.value
    assert harness.app_text() == "value = 2\n"
    assert len(harness.model.requests) == 4
    assert harness.validation.calls == 1
    events = harness.events()
    restored = [event for event in events if event.type == "workspace_restored"]
    assert len(restored) == 1
    assert restored[0].payload["checkpoint"] == crashed.start_checkpoint
    tool_events = [event for event in events if event.type == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0].payload["ok"] is True
    assert "workspace_checkpoint" in harness.event_types()

    duplicate = harness.service.execute_resume(harness.run_id)
    assert duplicate["claimed"] is False
    assert len(harness.model.requests) == 4
    assert harness.validation.calls == 1


def test_crash_after_checkpoint_resumes_without_replaying_model(fault_env, monkeypatch) -> None:
    harness = fault_env([_plan_reply(), _patch_reply(), _done_reply()])

    def crash_in_validation(_repository: Path, _artifacts_dir: Path):
        raise WorkerCrash("crash after execute checkpoint, before validation")

    monkeypatch.setattr(harness.service, "validation_runner", crash_in_validation)
    with pytest.raises(WorkerCrash):
        harness.service.execute_resume(harness.run_id)
    monkeypatch.setattr(harness.service, "validation_runner", harness.validation)

    crashed = harness.repository.get_run(harness.run_id)
    assert crashed.status == RunStatus.RUNNING.value
    assert harness.app_text() == "value = 2\n"
    assert len(harness.model.requests) == 3

    result = _recover(harness)

    assert result["status"] == "success"
    assert harness.repository.get_run(harness.run_id).status == RunStatus.SUCCEEDED.value
    assert harness.app_text() == "value = 2\n"
    assert len(harness.model.requests) == 3
    assert harness.validation.calls == 1
    types = harness.event_types()
    assert "workspace_checkpoint" in types
    assert "workspace_restored" not in types
    assert types.count("validation") == 1
    result_data = json.loads(
        (harness.artifacts_dir / "agent-result.json").read_text(encoding="utf-8")
    )
    assert result_data["status"] == "success"
    assert result_data["validation"]["passed"] is True


def test_crash_after_new_file_effect_removes_untracked_file_before_replay(
    fault_env, monkeypatch
) -> None:
    harness = fault_env(
        [_plan_reply(), _new_file_reply("new-1", 1), _new_file_reply("new-2", 2), _done_reply()]
    )
    original = toolbox_module.apply_patch

    def crash_after(root: Path, patch: str):
        original(root, patch)
        raise WorkerCrash("crash after new file effect, before checkpoint")

    monkeypatch.setattr(toolbox_module, "apply_patch", crash_after)
    with pytest.raises(WorkerCrash):
        harness.service.execute_resume(harness.run_id)
    monkeypatch.setattr(toolbox_module, "apply_patch", original)

    assert (harness.workspace / "new_module.py").read_text(encoding="utf-8") == "created = 1\n"
    assert _git_dirty(harness.workspace) is False

    result = _recover(harness)

    assert result["status"] == "success"
    assert (harness.workspace / "new_module.py").read_text(encoding="utf-8") == "created = 2\n"
    events = harness.event_types()
    assert "workspace_restored" in events
    assert len(harness.model.requests) == 4


def _git_dirty(workspace: Path) -> bool:
    import subprocess

    completed = subprocess.run(
        ["git", "-C", str(workspace), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(completed.stdout.strip())


def test_verify_checkpoint_is_recorded_as_workspace_checkpoint(fault_env, monkeypatch) -> None:
    import subprocess

    harness = fault_env([_plan_reply(), _patch_reply(), _done_reply()])

    def validating_with_side_effect(repository: Path, _artifacts_dir: Path):
        (repository / "app.py").write_text("value = 2\n# verified\n", encoding="utf-8")
        return ValidationOutcome(True, 0, False, "passed", "", mode="host")

    harness.service.validation_runner = validating_with_side_effect
    original = harness.repository.finish_run
    crash = {"done": False}

    def crash_before_finalize(run_id, status, **kwargs):
        if not crash["done"]:
            crash["done"] = True
            raise WorkerCrash("crash after verify checkpoint, before finalize")
        return original(run_id, status, **kwargs)

    monkeypatch.setattr(harness.repository, "finish_run", crash_before_finalize)
    with pytest.raises(WorkerCrash):
        harness.service.execute_resume(harness.run_id)
    monkeypatch.setattr(harness.repository, "finish_run", original)

    result = _recover(harness)

    assert result["status"] == "success"
    assert "# verified" in harness.app_text()
    run = harness.repository.get_run(harness.run_id)
    head = subprocess.run(
        ["git", "-C", str(harness.workspace), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert run.result_checkpoint == head


def test_committed_fault_injection_evidence_is_archived() -> None:
    root = Path(__file__).resolve().parents[2]
    result_path = root / "docs/阶段6/故障注入验收结果.json"
    data = json.loads(result_path.read_text(encoding="utf-8"))

    assert data["summary"]["all_passed"] is True
    assert "work/fault-injection" not in json.dumps(data, ensure_ascii=False)
    for experiment in data["experiments"]:
        evidence = experiment["evidence"]
        for relative in evidence.values():
            path = root / relative
            assert path.is_file(), relative
            assert path.is_relative_to(root / "docs/阶段6/故障注入证据")
            text = path.read_text(encoding="utf-8")
            assert str(root) not in text
        validation = json.loads((root / evidence["validation"]).read_text(encoding="utf-8"))
        assert validation["passed"] is True
        assert validation["returncode"] == 0
