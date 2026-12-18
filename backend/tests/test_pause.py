"""Cooperative pause/resume tests across repository, preflight and worker flow."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from migration_agent.agent import service as service_module
from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.model import (
    ModelConnectionError,
    ModelError,
    ModelReply,
    TokenUsage,
    ToolCall,
)
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService, ServiceError
from migration_agent.agent.validation import ValidationOutcome
from migration_agent.storage import (
    ACTIVE_RUN_STATUSES,
    RunStatus,
    TaskRepository,
    TaskStatus,
    open_database,
)
from migration_agent.storage.models import Base


class ScriptedModel:
    def __init__(self, replies: list[ModelReply | ModelError]) -> None:
        self.replies = list(replies)
        self.on_complete = None

    def complete(self, messages, tools=None) -> ModelReply:
        if self.on_complete is not None:
            self.on_complete()
        if not self.replies:
            raise AssertionError("scripted model ran out of replies")
        reply = self.replies.pop(0)
        if isinstance(reply, ModelError):
            raise reply
        return reply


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


def _patch_reply() -> ModelReply:
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"
    return ModelReply(
        content=None,
        tool_calls=(ToolCall("patch-1", "apply_patch", json.dumps({"patch": patch})),),
        usage=TokenUsage(5, 2, 7),
    )


def _done_reply() -> ModelReply:
    return ModelReply(content="done", tool_calls=(), usage=TokenUsage(3, 1, 4))


@pytest.fixture()
def env(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    (target / "pyproject.toml").write_text('[project]\nname = "target"\n', encoding="utf-8")
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    workspace_root = tmp_path / "tasks"

    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'pause.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    saver = InMemorySaver()

    @contextmanager
    def fake_checkpointer(_url=None):
        yield saver

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", fake_checkpointer)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    service = AgentService(
        repository,
        checkpointer_url="postgresql+psycopg://unused",
        lease_seconds=60.0,
    )
    config = AgentRunConfig(
        source=source,
        workspace_root=workspace_root,
        acceptance=contract,
        validation_mode="host",
        target_project=target,
        budget=AgentBudget(),
    )
    try:
        yield {
            "service": service,
            "repository": repository,
            "config": config,
            "source": source,
        }
    finally:
        database.engine.dispose()


def test_paused_is_active_and_state_transitions_are_allowed() -> None:
    assert "paused" in ACTIVE_RUN_STATUSES
    assert TaskStatus.PAUSED.value == "paused"
    assert RunStatus.PAUSED.value == "paused"


def test_model_connection_loss_preserves_completed_edits_and_resumes_same_run(env) -> None:
    service = env["service"]
    validation = ScriptedValidation()
    model = ScriptedModel(
        [_plan_reply(), _patch_reply(), ModelConnectionError("connection lost"), _done_reply()]
    )
    started = service.start(env["config"], model=model)
    run_id = started["run_id"]
    paused = service.confirm(run_id, approved=True, model=model, validation_runner=validation)
    assert paused["status"] == "paused"
    assert paused["stop_reason"] == "model_unavailable"
    assert paused["usage"]["model_calls"] == 2
    assert paused["usage"]["tool_calls"] == 1
    assert validation.calls == 0

    stored = env["repository"].get_run(run_id)
    assert stored.result_checkpoint and stored.result_checkpoint != stored.start_checkpoint
    assert (Path(stored.workspace_path) / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    assert service.request_resume(run_id)["enqueued"] == "resume"
    resumed = service.resume(run_id, model=model, validation_runner=validation)
    assert resumed["run_id"] == run_id
    assert resumed["status"] == "success"
    assert resumed["changed_files"] == ["app.py"]
    assert resumed["usage"]["model_calls"] == 3
    assert resumed["usage"]["tool_calls"] == 1
    assert validation.calls == 1


def test_model_connection_loss_before_approval_requeues_planning(env) -> None:
    service = env["service"]
    model = ScriptedModel([ModelConnectionError("connection lost"), _plan_reply()])
    paused = service.start(env["config"], model=model)
    run_id = paused["run_id"]
    assert paused["status"] == "paused"
    assert paused["stop_reason"] == "model_unavailable"
    assert service.request_resume(run_id)["enqueued"] == "start"
    resumed = service.execute_start(run_id, model=model)
    assert resumed["run_id"] == run_id
    assert resumed["status"] == "awaiting_confirmation"


def test_repository_pause_requeue_revert_and_cancel_rules(env) -> None:
    repo = env["repository"]
    task = repo.create_task(
        source_path="/tmp/source",
        acceptance_path="/tmp/contract.py",
        workspace_root="/tmp/tasks",
        target_project="/tmp/target",
    )
    run = repo.create_run(task.id, workspace_path="/tmp/tasks/repo")
    claimed = repo.claim_run(run.id, worker_id="worker-1", lease_seconds=60.0)
    assert claimed is not None

    requested = repo.request_pause(run.id)
    assert requested is not None and requested.pause_requested is True
    assert requested.pause_requested_at is not None
    again = repo.request_pause(run.id)
    assert again is not None and again.pause_requested is True

    paused = repo.mark_paused(
        run.id,
        worker_id="worker-1",
        usage={"model_calls": 2},
        source_unchanged=True,
        result_checkpoint="abc",
    )
    assert paused is not None
    assert paused.status == RunStatus.PAUSED.value
    assert paused.pause_requested is False
    assert paused.pause_requested_at is None
    assert paused.worker_id is None
    assert paused.stop_reason == "paused"
    assert repo.get_task(task.id).status == TaskStatus.PAUSED.value
    assert repo.mark_paused(run.id, worker_id="worker-1") is None

    events = repo.list_events(run_id=run.id)
    assert [event.type for event in events].count("run_pause_requested") == 1
    assert [event.type for event in events].count("run_paused_by_user") == 1
    pause_event = next(event for event in events if event.type == "run_paused_by_user")
    assert pause_event.payload["reason"] == "paused"
    assert pause_event.payload["usage"] == {"model_calls": 2}

    requeued = repo.requeue_paused(run.id, action="resume")
    assert requeued.status == RunStatus.QUEUED.value
    assert requeued.stop_reason is None
    assert requeued.error_code is None
    assert requeued.pause_requested is False
    assert repo.get_task(task.id).status == TaskStatus.QUEUED.value
    resumed_event = [e for e in repo.list_events(run_id=run.id) if e.type == "run_resumed_by_user"]
    assert resumed_event[-1].payload["action"] == "resume"

    assert repo.revert_paused_resume(run.id) is True
    reverted = repo.get_run(run.id)
    assert reverted.status == RunStatus.PAUSED.value
    assert reverted.stop_reason == "paused"
    assert reverted.error_code is None
    assert repo.get_task(task.id).status == TaskStatus.PAUSED.value
    assert any(
        event.type == "run_resume_dispatch_failed" for event in repo.list_events(run_id=run.id)
    )

    assert repo.cancel_task(task.id) is True
    assert repo.get_run(run.id).status == RunStatus.CANCELLED.value
    assert repo.get_run(run.id).pause_requested is False
    assert repo.get_task(task.id).status == TaskStatus.CANCELLED.value


def test_explicit_resume_clears_stale_pause_request_after_interruption(env) -> None:
    repo = env["repository"]
    task = repo.create_task(
        source_path="/tmp/source",
        acceptance_path="/tmp/contract.py",
        workspace_root="/tmp/tasks",
        target_project="/tmp/target",
    )
    run = repo.create_run(task.id, workspace_path="/tmp/tasks/repo")
    repo.claim_run(run.id, worker_id="worker-1", lease_seconds=60.0)
    repo.request_pause(run.id)
    expired = datetime.now(UTC) + timedelta(seconds=120)
    repo.interrupt_expired_leases(now=expired, run_id=run.id)
    assert repo.get_run(run.id).status == RunStatus.INTERRUPTED.value

    requeued = repo.requeue_run(run.id, clear_pause_request=True)
    assert requeued.pause_requested is False
    assert requeued.pause_requested_at is None

    # Automatic recovery keeps a pending pause request.
    task2 = repo.create_task(
        source_path="/tmp/source",
        acceptance_path="/tmp/contract.py",
        workspace_root="/tmp/tasks",
        target_project="/tmp/target",
    )
    run2 = repo.create_run(task2.id, workspace_path="/tmp/tasks/repo2")
    repo.claim_run(run2.id, worker_id="worker-2", lease_seconds=60.0)
    repo.request_pause(run2.id)
    repo.interrupt_expired_leases(now=expired, run_id=run2.id)
    recovered = repo.requeue_run(run2.id)
    assert recovered.pause_requested is True


def test_pause_cleanup_rules_for_finish_awaiting_and_requeue(env) -> None:
    repo = env["repository"]
    task = repo.create_task(
        source_path="/tmp/source",
        acceptance_path="/tmp/contract.py",
        workspace_root="/tmp/tasks",
        target_project="/tmp/target",
    )
    run = repo.create_run(task.id, workspace_path="/tmp/tasks/repo")
    repo.claim_run(run.id, worker_id="worker-1", lease_seconds=60.0)
    repo.request_pause(run.id)

    released = repo.release_run(run.id, worker_id="worker-1")
    assert released is not None
    assert released.status == RunStatus.QUEUED.value
    assert released.pause_requested is True

    claimed = repo.claim_run(run.id, worker_id="worker-2", lease_seconds=60.0)
    assert claimed is not None and claimed.pause_requested is True
    paused = repo.mark_paused(run.id, worker_id="worker-2")
    assert paused is not None

    # Requeue paused run, then simulate awaiting confirmation / finish cleanup paths.
    repo.requeue_paused(run.id, action="resume")
    repo.claim_run(run.id, worker_id="worker-3", lease_seconds=60.0)
    awaiting = repo.mark_awaiting_confirmation(
        run.id,
        plan={"summary": "s"},
        worker_id="worker-3",
    )
    assert awaiting.status == RunStatus.AWAITING_CONFIRMATION.value
    assert awaiting.pause_requested is False


def test_preflight_paused_start_and_resumable_formula(env) -> None:
    service = env["service"]
    repo = env["repository"]
    config = env["config"]

    prepared = service.prepare_start(config)
    run_id = prepared["run_id"]
    # Fresh queued run remains not resumable (existing contract).
    fresh = service.preflight_resume(run_id)
    assert fresh["required_action"] == "start"
    assert fresh["resumable"] is False
    assert fresh["errors"] == []

    model = ScriptedModel([_plan_reply()])
    service.execute_start(run_id, model=model, validation_runner=ScriptedValidation())
    run = repo.get_run(run_id)
    assert run.status == RunStatus.AWAITING_CONFIRMATION.value
    assert run.start_checkpoint

    # Real flow: execute_start and pause during the plan model call.
    model2 = ScriptedModel([_plan_reply()])
    prepared2 = service.prepare_start(config)
    run2_id = prepared2["run_id"]

    def request_pause() -> None:
        repo.request_pause(run2_id)

    model2.on_complete = request_pause
    paused_result = service.execute_start(
        run2_id,
        model=model2,
        validation_runner=ScriptedValidation(),
    )
    assert paused_result["status"] == "paused"
    paused_run = repo.get_run(run2_id)
    assert paused_run.result_checkpoint is None or re.fullmatch(
        r"[0-9a-f]{40}", paused_run.result_checkpoint
    )
    assert paused_run.status == RunStatus.PAUSED.value
    assert paused_run.confirmation is None
    assert paused_run.stop_reason == "paused"

    preflight = service.preflight_resume(run2_id)
    assert preflight["required_action"] == "start"
    assert preflight["resumable"] is True
    assert preflight["errors"] == []
    assert any(
        check["name"] == "graph_check" and check["detail"].get("skipped") is True
        for check in preflight["checks"]
    )

    # Unapproved paused start must not call _inspect_graph at all.
    original_inspect = service._inspect_graph
    service._inspect_graph = lambda *_args, **_kwargs: (None, "boom")  # type: ignore[method-assign]
    try:
        decision, reason = service._pause_resume_decision(paused_run)
        assert (decision, reason) == ("start", None)
        preflight_with_broken_graph = service.preflight_resume(run2_id)
        assert preflight_with_broken_graph["required_action"] == "start"
        assert preflight_with_broken_graph["resumable"] is True
    finally:
        service._inspect_graph = original_inspect  # type: ignore[method-assign]

    # Resume the paused plan-stage run through request_resume + execute_start.
    model3 = ScriptedModel([_plan_reply()])
    resumed = service.request_resume(run2_id)
    assert resumed["enqueued"] == "start"
    requeued = repo.get_run(run2_id)
    assert requeued.status == RunStatus.QUEUED.value
    assert requeued.stop_reason is None
    result = service.execute_start(
        run2_id,
        model=model3,
        validation_runner=ScriptedValidation(),
    )
    assert result["status"] == "awaiting_confirmation"
    assert repo.get_run(run2_id).status == RunStatus.AWAITING_CONFIRMATION.value
    assert repo.get_run(run_id).status == RunStatus.AWAITING_CONFIRMATION.value


def test_paused_approved_run_resumes_with_budget_preserved_and_completes(env) -> None:
    service = env["service"]
    repo = env["repository"]
    config = env["config"]

    model = ScriptedModel([_plan_reply()])
    prepared = service.prepare_start(config)
    run_id = prepared["run_id"]
    service.execute_start(run_id, model=model, validation_runner=ScriptedValidation())
    service.request_confirmation(run_id, approved=True)

    pause_model = ScriptedModel([_patch_reply()])

    def request_pause() -> None:
        repo.request_pause(run_id)

    pause_model.on_complete = request_pause
    paused_result = service.execute_resume(
        run_id,
        model=pause_model,
        validation_runner=ScriptedValidation(),
    )
    assert paused_result["status"] == "paused"
    paused_run = repo.get_run(run_id)
    assert paused_run.result_checkpoint is None or re.fullmatch(
        r"[0-9a-f]{40}", paused_run.result_checkpoint
    )
    graph_info, graph_error = service._inspect_graph(
        paused_run, Path(paused_run.workspace_path).parent
    )
    assert graph_error is None and graph_info is not None
    assert "workspace_checkpoint" in graph_info
    assert "checkpoint" not in graph_info
    if graph_info["workspace_checkpoint"]:
        assert paused_run.result_checkpoint == graph_info["workspace_checkpoint"]
    assert paused_run.status == RunStatus.PAUSED.value
    assert paused_run.pause_requested is False
    assert paused_run.stop_reason == "paused"
    assert paused_run.usage is not None
    paused_model_calls = paused_run.usage.get("model_calls", 0)
    assert paused_model_calls >= 2
    assert repo.get_task(paused_run.task_id).status == TaskStatus.PAUSED.value

    events = repo.list_events(run_id=run_id)
    assert [e.type for e in events].count("run_paused_by_user") == 1

    preflight = service.preflight_resume(run_id)
    assert preflight["required_action"] == "resume"
    assert preflight["resumable"] is True

    resumed = service.request_resume(run_id)
    assert resumed["enqueued"] == "resume"
    assert repo.get_run(run_id).stop_reason is None

    finish_model = ScriptedModel([_patch_reply(), _done_reply()])
    final = service.execute_resume(
        run_id,
        model=finish_model,
        validation_runner=ScriptedValidation(),
    )
    assert final["status"] == "success"
    assert repo.get_run(run_id).status == RunStatus.SUCCEEDED.value
    assert repo.get_run(run_id).usage["model_calls"] > paused_model_calls
    assert (env["source"] / "app.py").read_text(encoding="utf-8") == "value = 1\n"


def test_paused_cancel_and_unrecoverable_are_handled(env) -> None:
    service = env["service"]
    repo = env["repository"]
    config = env["config"]

    prepared = service.prepare_start(config)
    run_id = prepared["run_id"]
    model = ScriptedModel([_plan_reply()])
    service.execute_start(run_id, model=model, validation_runner=ScriptedValidation())
    service.request_confirmation(run_id, approved=True)

    pause_model = ScriptedModel([_patch_reply()])
    pause_model.on_complete = lambda: repo.request_pause(run_id)
    service.execute_resume(run_id, model=pause_model, validation_runner=ScriptedValidation())
    assert repo.get_run(run_id).status == RunStatus.PAUSED.value

    # Delete the initial snapshot: paused recovery must be rejected without state change.
    snapshot = (
        Path(repo.get_run(run_id).workspace_path).parent / "artifacts" / "initial-snapshot.json"
    )
    original = snapshot.read_bytes()
    snapshot.unlink()
    with pytest.raises(ServiceError) as raised:
        service.request_resume(run_id)
    assert raised.value.code == "preflight_failed"
    assert "none" not in str(raised.value).lower() or "preflight failed for none" not in str(
        raised.value
    )
    assert repo.get_run(run_id).status == RunStatus.PAUSED.value
    snapshot.write_bytes(original)

    assert repo.cancel_task(repo.get_run(run_id).task_id) is True
    assert repo.get_run(run_id).status == RunStatus.CANCELLED.value
    assert repo.get_task(repo.get_run(run_id).task_id).status == TaskStatus.CANCELLED.value


class _Dispatcher:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.starts: list[str] = []
        self.resumes: list[str] = []

    def enqueue_start(self, run_id: str) -> None:
        if self.fail:
            raise RuntimeError("broker unavailable")
        self.starts.append(run_id)

    def enqueue_resume(self, run_id: str) -> None:
        if self.fail:
            raise RuntimeError("broker unavailable")
        self.resumes.append(run_id)


def test_api_pause_endpoint_states_and_idempotency(env) -> None:
    from fastapi.testclient import TestClient

    from migration_agent.api.app import create_app

    service = env["service"]
    repo = env["repository"]
    prepared = service.prepare_start(env["config"])
    run_id = prepared["run_id"]
    client = TestClient(create_app(service=service, dispatcher=_Dispatcher()))
    try:
        queued = client.post(f"/runs/{run_id}/pause")
        assert queued.status_code == 409
        assert queued.json()["error"]["code"] == "run_not_pausable"

        assert repo.claim_run(run_id, worker_id="worker-1", lease_seconds=60.0) is not None
        first = client.post(f"/runs/{run_id}/pause")
        assert first.status_code == 202, first.text
        assert first.json()["pause_requested"] is True
        assert first.json()["status"] == "running"

        second = client.post(f"/runs/{run_id}/pause")
        assert second.status_code == 200, second.text
        assert second.json()["pause_requested"] is True

        detail = client.get(f"/runs/{run_id}").json()
        assert detail["run"]["pause_requested"] is True
    finally:
        client.close()


def test_api_paused_resume_dispatch_failure_reverts_to_paused(env) -> None:
    from fastapi.testclient import TestClient

    from migration_agent.api.app import create_app

    service = env["service"]
    repo = env["repository"]
    config = env["config"]

    prepared = service.prepare_start(config)
    run_id = prepared["run_id"]
    model = ScriptedModel([_plan_reply()])
    model.on_complete = lambda: repo.request_pause(run_id)
    paused = service.execute_start(run_id, model=model, validation_runner=ScriptedValidation())
    assert paused["status"] == "paused"
    assert repo.get_run(run_id).status == RunStatus.PAUSED.value

    failing_client = TestClient(create_app(service=service, dispatcher=_Dispatcher(fail=True)))
    try:
        response = failing_client.post(f"/runs/{run_id}/resume")
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "dispatch_failed"
    finally:
        failing_client.close()
    reverted = repo.get_run(run_id)
    assert reverted.status == RunStatus.PAUSED.value
    assert reverted.stop_reason == "paused"
    assert reverted.error_code is None
    assert repo.get_task(reverted.task_id).status == TaskStatus.PAUSED.value
    assert any(
        event.type == "run_resume_dispatch_failed" for event in repo.list_events(run_id=run_id)
    )

    dispatcher = _Dispatcher()
    client = TestClient(create_app(service=service, dispatcher=dispatcher))
    try:
        response = client.post(f"/runs/{run_id}/resume")
        assert response.status_code == 202, response.text
        assert response.json()["enqueued"] == "start"
        assert dispatcher.starts == [run_id]
        assert repo.get_run(run_id).status == RunStatus.QUEUED.value
    finally:
        client.close()


def _create_interrupted_run(env, tmp_path: Path, *, start_checkpoint: str | None) -> str:
    repo = env["repository"]
    task = repo.create_task(
        source_path=str(tmp_path / "source"),
        acceptance_path=str(tmp_path / "test_contract.py"),
        workspace_root=str(tmp_path / "tasks"),
        budget={},
        run_config={},
    )
    run = repo.create_run(
        task.id,
        workspace_path=str(tmp_path / "tasks" / str(task.id) / "repo"),
        start_checkpoint=start_checkpoint,
    )
    repo.claim_run(run.id, worker_id="dead-worker", lease_seconds=60)
    repo.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))
    return str(run.id)


def test_interrupted_preflight_reports_start_without_graph_checkpoint(env, tmp_path: Path) -> None:
    from migration_agent.tools import create_task_workspace

    service = env["service"]
    repo = env["repository"]
    config = env["config"]
    prepared = service.prepare_start(config)
    run_id = prepared["run_id"]
    task_id = prepared["task_id"]
    created = create_task_workspace(config.source, config.workspace_root, task_id=task_id)
    assert created.ok and created.data is not None
    task_directory = config.workspace_root / task_id
    artifacts = task_directory / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "initial-snapshot.json").write_text("{}", encoding="utf-8")
    repo.claim_run(run_id, worker_id="dead-worker", lease_seconds=60)
    checkpoint = str(created.data["initial_checkpoint"])
    repo.set_run_start_checkpoint(run_id, checkpoint=checkpoint, worker_id="dead-worker")
    repo.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))

    run = repo.get_run(run_id)
    assert run.status == RunStatus.INTERRUPTED.value
    assert run.confirmation is None

    preflight = service.preflight_resume(run_id)

    assert preflight["required_action"] == "start"
    assert preflight["resumable"] is True
    assert preflight["errors"] == []


def test_interrupted_preflight_reports_exhausted_attempts(env, tmp_path: Path) -> None:
    service = env["service"]
    repo = env["repository"]
    run_id = _create_interrupted_run(env, tmp_path, start_checkpoint="a" * 40)

    for _ in range(service.recovery_max_attempts):
        repo.requeue_run(run_id)
        repo.claim_run(run_id, worker_id="dead-worker", lease_seconds=60)
        repo.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))

    run = repo.get_run(run_id)
    assert run.status == RunStatus.INTERRUPTED.value
    assert run.recovery_attempts == service.recovery_max_attempts

    preflight = service.preflight_resume(run_id)

    assert preflight["required_action"] == "exhausted"
    assert preflight["resumable"] is False
    assert "recovery_attempts" in preflight["errors"]


def test_interrupted_preflight_reports_failed_when_workspace_missing(env, tmp_path: Path) -> None:
    service = env["service"]
    run_id = _create_interrupted_run(env, tmp_path, start_checkpoint="a" * 40)

    preflight = service.preflight_resume(run_id)

    assert preflight["required_action"] == "failed"
    assert preflight["resumable"] is False
    assert "recovery" in preflight["errors"]
