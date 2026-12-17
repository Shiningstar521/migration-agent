"""Worker dispatch tests: Celery config, eager execution, idempotency and broker failures.

Eager mode (``task_always_eager``) is enabled only in these tests; production
config keeps it off.  Real Redis integration tests are opt-in through
``MIGRATION_AGENT_TEST_REDIS_URL`` and only touch keys under a unique test
prefix.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.exc import OperationalError

from migration_agent.agent import service as service_module
from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.dispatcher import NullDispatcher
from migration_agent.agent.model import ModelReply, TokenUsage, ToolCall
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService
from migration_agent.agent.validation import ValidationOutcome
from migration_agent.api import deps as deps_module
from migration_agent.api.app import create_app
from migration_agent.storage import (
    Database,
    RunStatus,
    TaskRepository,
    open_database,
)
from migration_agent.storage.models import Base
from migration_agent.worker import runtime
from migration_agent.worker.celery_app import (
    DEFAULT_KEY_PREFIX,
    QUEUE_MAINTENANCE,
    QUEUE_RESUME,
    QUEUE_START,
    TASK_EXECUTE_RESUME,
    TASK_EXECUTE_START,
    TASK_RECONCILE,
    VISIBILITY_TIMEOUT_SECONDS,
    create_celery_app,
    reset_celery_apps,
)
from migration_agent.worker.dispatcher import CeleryDispatcher

REDIS_TEST_URL = os.environ.get("MIGRATION_AGENT_TEST_REDIS_URL")
UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"


@pytest.fixture(autouse=True)
def _reset_celery_app_cache():
    reset_celery_apps()
    yield
    reset_celery_apps()


class ScriptedModel:
    def __init__(self, replies: list[ModelReply], *, delay: float = 0.0, hook=None) -> None:
        self.replies = list(replies)
        self.requests: list[dict] = []
        self.delay = delay
        self.hook = hook

    def complete(self, messages, tools=None) -> ModelReply:
        self.requests.append({"messages": list(messages), "tools": tools})
        if self.hook is not None:
            self.hook(len(self.requests))
        if self.delay:
            time.sleep(self.delay)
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


def _patch_reply() -> ModelReply:
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"
    return ModelReply(
        content=None,
        tool_calls=(ToolCall("patch-1", "apply_patch", json.dumps({"patch": patch})),),
        usage=TokenUsage(5, 2, 7),
    )


def _done_reply() -> ModelReply:
    return ModelReply(content="done", tool_calls=(), usage=TokenUsage(3, 1, 4))


@dataclass
class WorkerHarness:
    app: object
    dispatcher: CeleryDispatcher
    client: TestClient
    service: AgentService
    repository: TaskRepository
    database: Database
    model: ScriptedModel
    validation: ScriptedValidation
    source: Path
    contract: Path
    target: Path
    workspace: Path
    key_prefix: str
    redis_url: str

    def payload(self, **overrides) -> dict:
        payload = {
            "source": str(self.source),
            "workspace_root": str(self.workspace),
            "acceptance": str(self.contract),
            "validation_mode": "host",
            "target_project": str(self.target),
            "timeout_seconds": 30.0,
            "budget": {
                "max_model_calls": 10,
                "max_tool_calls": 10,
                "max_seconds": 300.0,
            },
            "max_context_files": 5,
            "max_context_bytes": 10_000,
        }
        payload.update(overrides)
        return payload

    def config(self) -> AgentRunConfig:
        return AgentRunConfig(
            source=self.source,
            workspace_root=self.workspace,
            acceptance=self.contract,
            validation_mode="host",
            target_project=self.target,
            budget=AgentBudget(max_model_calls=10, max_tool_calls=10),
            max_context_files=5,
            max_context_bytes=10_000,
            timeout_seconds=30.0,
        )


@pytest.fixture()
def worker_factory(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    (target / "pyproject.toml").write_text('[project]\nname = "target"\n', encoding="utf-8")
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")

    url = f"sqlite+pysqlite:///{(tmp_path / 'worker.db').as_posix()}"
    database = open_database(url)
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    saver = InMemorySaver()

    @contextmanager
    def fake_checkpointer(_url=None):
        yield saver

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", fake_checkpointer)
    clients: list[TestClient] = []

    def build(
        replies: list[ModelReply],
        *,
        eager: bool = True,
        redis_url: str = UNREACHABLE_REDIS_URL,
        key_prefix: str | None = None,
        publish_retry: bool = False,
        lease_seconds: float = 60.0,
        heartbeat_interval_seconds: float | None = None,
        heartbeat_enabled: bool = True,
        delay_seconds: float = 0.0,
        hook=None,
        recovery_max_attempts: int = 3,
        recovery_backoff_seconds: float = 0.0,
    ) -> WorkerHarness:
        model = ScriptedModel(list(replies), delay=delay_seconds, hook=hook)
        validation = ScriptedValidation()
        service = AgentService(
            repository,
            checkpointer_url="postgresql+psycopg://unused",
            model=model,
            validation_runner=validation,
            lease_seconds=lease_seconds,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
            heartbeat_enabled=heartbeat_enabled,
            recovery_max_attempts=recovery_max_attempts,
            recovery_backoff_seconds=recovery_backoff_seconds,
        )
        runtime.configure_service_factory(lambda: service)
        prefix = key_prefix or f"migration_agent_test:{uuid4().hex}:"
        app = create_celery_app(redis_url=redis_url, key_prefix=prefix)
        if eager:
            app.conf.task_always_eager = True
            app.conf.task_eager_propagates = True
        if not publish_retry:
            app.conf.task_publish_retry = False
        dispatcher = CeleryDispatcher(app)
        client = TestClient(create_app(service=service, dispatcher=dispatcher))
        clients.append(client)
        return WorkerHarness(
            app=app,
            dispatcher=dispatcher,
            client=client,
            service=service,
            repository=repository,
            database=database,
            model=model,
            validation=validation,
            source=source,
            contract=contract,
            target=target,
            workspace=tmp_path / "tasks",
            key_prefix=prefix,
            redis_url=redis_url,
        )

    try:
        yield build
    finally:
        for client in clients:
            client.close()
        runtime.configure_service_factory(None)
        runtime.reset_runtime()
        reset_celery_apps()
        database.engine.dispose()


# --------------------------------------------------------------------- config


def test_dispatcher_routes_jobs_with_only_run_id() -> None:
    calls: list[tuple[str, dict]] = []

    class FakeTask:
        def __init__(self, name: str) -> None:
            self.name = name

        def apply_async(self, **kwargs) -> None:
            calls.append((self.name, kwargs))

    fake_app = SimpleNamespace(
        tasks={
            TASK_EXECUTE_START: FakeTask(TASK_EXECUTE_START),
            TASK_EXECUTE_RESUME: FakeTask(TASK_EXECUTE_RESUME),
        }
    )
    dispatcher = CeleryDispatcher(fake_app)
    run_id = str(uuid4())

    dispatcher.enqueue_start(run_id)
    dispatcher.enqueue_resume(run_id, countdown=12.5)

    assert calls == [
        (
            TASK_EXECUTE_START,
            {
                "args": [run_id],
                "task_id": f"start:{run_id}",
                "queue": "migration.start",
                "retry": False,
            },
        ),
        (
            TASK_EXECUTE_RESUME,
            {
                "args": [run_id],
                "task_id": f"resume:{run_id}",
                "queue": "migration.resume",
                "retry": False,
                "countdown": 12.5,
            },
        ),
    ]


def test_celery_app_keeps_reliability_configuration() -> None:
    app = create_celery_app(redis_url="redis://127.0.0.1:6379/0")
    conf = app.conf

    assert conf.task_serializer == "json"
    assert conf.accept_content == ["json"]
    assert conf.task_acks_late is True
    assert conf.worker_prefetch_multiplier == 1
    assert conf.task_reject_on_worker_lost is True
    assert conf.broker_connection_retry_on_startup is True
    assert conf.task_always_eager is False
    assert not conf.result_backend
    assert conf.task_ignore_result is True
    assert conf.task_routes == {
        TASK_EXECUTE_START: {"queue": QUEUE_START},
        TASK_EXECUTE_RESUME: {"queue": QUEUE_RESUME},
        TASK_RECONCILE: {"queue": QUEUE_MAINTENANCE},
    }
    assert conf.beat_schedule == {
        "migration-agent-reconcile": {
            "task": TASK_RECONCILE,
            "schedule": 60.0,
        }
    }
    assert conf.broker_transport_options == {
        "global_keyprefix": DEFAULT_KEY_PREFIX,
        "visibility_timeout": VISIBILITY_TIMEOUT_SECONDS,
        "socket_connect_timeout": 4,
        "socket_timeout": 10,
    }
    assert conf.task_publish_retry is True
    assert conf.task_publish_retry_policy == {
        "max_retries": 1,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 0.5,
    }
    assert VISIBILITY_TIMEOUT_SECONDS > 3_600
    assert TASK_EXECUTE_START in app.tasks
    assert TASK_EXECUTE_RESUME in app.tasks
    assert TASK_RECONCILE in app.tasks


def test_tasks_retry_only_infrastructure_errors() -> None:
    app = create_celery_app(redis_url=UNREACHABLE_REDIS_URL)
    for name in (TASK_EXECUTE_START, TASK_EXECUTE_RESUME):
        task = app.tasks[name]
        assert task.acks_late is True
        assert task.reject_on_worker_lost is True
        assert task.max_retries == 3
        assert task.retry_backoff is True
        assert OperationalError in task.autoretry_for
        assert not any(
            issubclass(cls, Exception) and cls.__name__ in {"ServiceError", "StorageError"}
            for cls in task.autoretry_for
        )


def test_importing_api_app_does_not_import_worker() -> None:
    backend = Path(__file__).resolve().parents[1]
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("MIGRATION_AGENT_")
    }
    script = (
        "import sys; import migration_agent.api.app; "
        "leaked = sorted(m for m in sys.modules if m.startswith('migration_agent.worker')); "
        "assert not leaked, leaked"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_get_dispatcher_selects_backend_from_environment(monkeypatch) -> None:
    app = create_app()
    request = SimpleNamespace(app=app)
    monkeypatch.delenv("MIGRATION_AGENT_REDIS_URL", raising=False)
    assert isinstance(deps_module.get_dispatcher(request), NullDispatcher)

    app.state.dispatcher = None
    monkeypatch.setenv("MIGRATION_AGENT_REDIS_URL", "redis://127.0.0.1:6379/0")
    dispatcher = deps_module.get_dispatcher(request)
    assert isinstance(dispatcher, CeleryDispatcher)
    assert TASK_EXECUTE_START in dispatcher.app.tasks
    assert TASK_EXECUTE_RESUME in dispatcher.app.tasks


# ------------------------------------------------------------- eager execution


def test_eager_worker_runs_start_confirm_and_resume(worker_factory) -> None:
    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()])

    created = harness.client.post("/tasks", json=harness.payload())
    assert created.status_code == 202, created.text
    body = created.json()
    run_id = body["run_id"]
    assert body["status"] == "queued"
    assert body["enqueued"] == "start"

    paused = harness.client.get(f"/runs/{run_id}").json()
    assert paused["run"]["status"] == "awaiting_confirmation"
    assert paused["run"]["plan"]["summary"] == "Change the value assignment."
    assert len(harness.model.requests) == 1

    confirmed = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert confirmed.status_code == 202, confirmed.text
    assert confirmed.json()["enqueued"] == "resume"

    finished = harness.client.get(f"/runs/{run_id}").json()
    assert finished["run"]["status"] == "succeeded"
    assert finished["run"]["source_unchanged"] is True
    assert len(harness.model.requests) == 3
    assert harness.validation.calls >= 1
    kinds = {artifact["kind"] for artifact in finished["artifacts"]}
    assert {"analysis", "context", "initial_snapshot", "trace", "result", "diff"} <= kinds
    event_types = {event["type"] for event in finished["events"]}
    assert {
        "run_claimed",
        "start_checkpoint_recorded",
        "plan_ready",
        "plan_approved",
        "run_finished",
    } <= event_types


def test_duplicate_start_delivery_does_not_repeat_model_calls(worker_factory) -> None:
    harness = worker_factory([_plan_reply()])
    created = harness.client.post("/tasks", json=harness.payload())
    run_id = created.json()["run_id"]
    assert len(harness.model.requests) == 1

    start_task = harness.app.tasks[TASK_EXECUTE_START]
    duplicate = start_task.apply(args=[run_id], task_id=f"start:{run_id}")
    assert duplicate.result["claimed"] is False
    assert duplicate.result["status"] == RunStatus.AWAITING_CONFIRMATION.value
    assert len(harness.model.requests) == 1
    assert harness.client.get(f"/runs/{run_id}").json()["run"]["status"] == "awaiting_confirmation"


def test_duplicate_resume_delivery_after_success_is_noop(worker_factory) -> None:
    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()])
    created = harness.client.post("/tasks", json=harness.payload())
    run_id = created.json()["run_id"]
    harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert harness.client.get(f"/runs/{run_id}").json()["run"]["status"] == "succeeded"
    calls_after_success = len(harness.model.requests)

    resume_task = harness.app.tasks[TASK_EXECUTE_RESUME]
    duplicate_resume = resume_task.apply(args=[run_id], task_id=f"resume:{run_id}")
    assert duplicate_resume.result["claimed"] is False
    start_task = harness.app.tasks[TASK_EXECUTE_START]
    duplicate_start = start_task.apply(args=[run_id], task_id=f"start:{run_id}")
    assert duplicate_start.result["claimed"] is False
    assert len(harness.model.requests) == calls_after_success


def test_cancelled_queued_run_is_not_executed_by_worker(worker_factory) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    assert harness.repository.cancel_task(prepared["task_id"]) is True

    result = harness.app.tasks[TASK_EXECUTE_START].apply(args=[prepared["run_id"]])
    assert result.result["claimed"] is False
    assert result.result["status"] == RunStatus.CANCELLED.value
    assert harness.model.requests == []
    assert harness.repository.get_run(prepared["run_id"]).status == RunStatus.CANCELLED.value


def test_transient_infrastructure_error_is_retried(worker_factory) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    attempts = {"count": 0}
    original = harness.service

    def flaky_factory():
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise OperationalError("SELECT 1", {}, Exception("database temporarily unavailable"))
        return original

    runtime.configure_service_factory(flaky_factory)
    result = harness.app.tasks[TASK_EXECUTE_START].apply(args=[prepared["run_id"]])

    assert attempts["count"] == 2
    assert result.result["status"] == RunStatus.AWAITING_CONFIRMATION.value
    assert len(harness.model.requests) == 1


def test_claim_then_non_retryable_execution_error_is_failed(worker_factory, monkeypatch) -> None:
    harness = worker_factory([], eager=False)
    prepared = harness.service.prepare_start(harness.config())

    def failing_checkpointer(_url=None):
        raise RuntimeError("unexpected graph backend error")

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", failing_checkpointer)
    result = harness.app.tasks[TASK_EXECUTE_START].apply(args=[prepared["run_id"]])

    assert result.result["status"] == "service_error"
    assert result.result["run_id"] == prepared["run_id"]
    assert harness.repository.get_run(prepared["run_id"]).status == RunStatus.FAILED.value
    assert harness.repository.get_task(prepared["task_id"]).status == "failed"
    assert harness.model.requests == []


def test_claim_then_retryable_execution_error_releases_run_to_queue(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([], eager=False)
    prepared = harness.service.prepare_start(harness.config())

    def failing_checkpointer(_url=None):
        raise OperationalError("SELECT 1", {}, Exception("database temporarily unavailable"))

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", failing_checkpointer)
    with pytest.raises(OperationalError):
        harness.service.execute_start(prepared["run_id"])

    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.QUEUED.value
    assert run.worker_id is None
    assert run.lease_expires_at is None
    assert harness.repository.get_task(prepared["task_id"]).status == "queued"
    event_types = [
        event.type for event in harness.repository.list_events(run_id=prepared["run_id"])
    ]
    assert event_types[-1] == "run_released"
    assert harness.model.requests == []


def test_fail_run_tolerates_database_failures(worker_factory, monkeypatch) -> None:
    harness = worker_factory([], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    original_get_task = harness.repository.get_task
    lookups = {"count": 0}

    def fail(*_args, **_kwargs):
        raise OperationalError("SELECT 1", {}, Exception("database unavailable"))

    def flaky_get_task(task_id):
        lookups["count"] += 1
        if lookups["count"] > 1:
            raise OperationalError("SELECT 1", {}, Exception("database unavailable"))
        return original_get_task(task_id)

    def failing_checkpointer(_url=None):
        raise RuntimeError("unexpected graph backend error")

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", failing_checkpointer)
    monkeypatch.setattr(harness.repository, "finish_run", fail)
    monkeypatch.setattr(harness.repository, "upsert_artifact_file", fail)
    monkeypatch.setattr(harness.repository, "get_task", flaky_get_task)

    result = harness.app.tasks[TASK_EXECUTE_START].apply(args=[prepared["run_id"]])

    assert result.result["status"] == "service_error"
    assert result.result["run_id"] == prepared["run_id"]
    assert result.result["task_id"] == prepared["task_id"]
    assert result.result["stop_reason"] == "service_error"
    assert harness.repository.get_run(prepared["run_id"]).status == RunStatus.RUNNING.value
    assert harness.model.requests == []
    assert lookups["count"] == 2
    artifacts_dir = Path(prepared["workspace_path"]).parent / "artifacts"
    result_data = json.loads((artifacts_dir / "agent-result.json").read_text(encoding="utf-8"))
    assert result_data["status"] == "service_error"
    assert "artifact_record_error" in result_data


def test_configure_service_factory_clears_cached_state() -> None:
    first = SimpleNamespace(name="first")
    second = SimpleNamespace(name="second")
    try:
        runtime.configure_service_factory(lambda: first)
        assert runtime.get_service() is first
        runtime.configure_service_factory(lambda: second)
        assert runtime.get_service() is second
    finally:
        runtime.configure_service_factory(None)
        runtime.reset_runtime()


def test_configure_service_factory_disposes_owned_engine(monkeypatch) -> None:
    class FakeEngine:
        def __init__(self) -> None:
            self.disposed = False

        def dispose(self) -> None:
            self.disposed = True

    engine = FakeEngine()
    fake_database = SimpleNamespace(engine=engine, sessions=object())
    monkeypatch.setattr(runtime, "open_database", lambda: fake_database)
    monkeypatch.setattr(runtime, "AgentService", lambda _repository: SimpleNamespace(name="owned"))
    runtime.configure_service_factory(None)
    runtime.reset_runtime()
    try:
        owned = runtime.get_service()
        assert owned.name == "owned"
        assert engine.disposed is False
        runtime.configure_service_factory(lambda: SimpleNamespace(name="injected"))
        assert engine.disposed is True
        assert runtime.get_service().name == "injected"
    finally:
        runtime.configure_service_factory(None)
        runtime.reset_runtime()


def test_unreachable_redis_returns_503_and_cancels_queued_run(worker_factory) -> None:
    harness = worker_factory([_plan_reply()], eager=False, redis_url=UNREACHABLE_REDIS_URL)

    response = harness.client.post("/tasks", json=harness.payload())

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "dispatch_failed"
    assert "127.0.0.1" not in response.text
    runs = []
    for task in harness.repository.list_tasks(limit=10):
        runs.extend(harness.repository.list_runs(task.id))
    assert runs, "a task row should exist before compensation"
    assert [run.status for run in runs] == [RunStatus.CANCELLED.value]
    assert all(task.status == "cancelled" for task in harness.repository.list_tasks(limit=10))


# --------------------------------------------- Step 4 recovery and heartbeat


def test_heartbeat_renews_lease_during_long_model_call(worker_factory) -> None:
    harness = worker_factory(
        [_plan_reply()],
        eager=True,
        lease_seconds=0.3,
        heartbeat_interval_seconds=0.05,
        delay_seconds=0.5,
    )

    response = harness.client.post("/tasks", json=harness.payload())

    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    run = harness.repository.get_run(run_id)
    assert run.status == RunStatus.AWAITING_CONFIRMATION.value
    assert run.worker_id is None
    assert run.heartbeat_at is not None
    assert len(harness.model.requests) == 1


def test_finalize_infrastructure_error_releases_and_retries_without_model(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    original = harness.repository.mark_awaiting_confirmation
    calls = {"count": 0}

    def flaky(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise OperationalError("UPDATE runs", {}, Exception("database temporarily unavailable"))
        return original(*args, **kwargs)

    monkeypatch.setattr(harness.repository, "mark_awaiting_confirmation", flaky)

    with pytest.raises(OperationalError):
        harness.service.execute_start(prepared["run_id"])

    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.QUEUED.value
    assert run.worker_id is None
    assert run.start_checkpoint is not None
    assert len(harness.model.requests) == 1
    workspace = Path(run.workspace_path)
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    event_types = [event.type for event in harness.repository.list_events(run_id=run.id)]
    assert "run_released" in event_types

    recovered = harness.service.execute_start(prepared["run_id"])

    assert recovered["status"] == "awaiting_confirmation"
    assert len(harness.model.requests) == 1
    assert harness.repository.get_run(prepared["run_id"]).status == (
        RunStatus.AWAITING_CONFIRMATION.value
    )
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert len(list((harness.workspace).iterdir())) == 1


def test_retry_after_workspace_creation_failure_recreates_incomplete_workspace(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    original = harness.repository.set_run_start_checkpoint

    def fail_once(*args, **kwargs):
        raise OperationalError("UPDATE runs", {}, Exception("database temporarily unavailable"))

    monkeypatch.setattr(harness.repository, "set_run_start_checkpoint", fail_once)
    with pytest.raises(OperationalError):
        harness.service.execute_start(prepared["run_id"])

    released = harness.repository.get_run(prepared["run_id"])
    assert released.status == RunStatus.QUEUED.value
    assert released.start_checkpoint is None
    assert Path(released.workspace_path).exists()

    monkeypatch.setattr(harness.repository, "set_run_start_checkpoint", original)
    recovered = harness.service.execute_start(prepared["run_id"])

    assert recovered["status"] == "awaiting_confirmation"
    assert harness.repository.get_run(prepared["run_id"]).start_checkpoint is not None
    assert (Path(released.workspace_path) / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert len(list(harness.workspace.iterdir())) == 1


def test_resume_finalize_infrastructure_error_recovers_completed_checkpoint(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    started = harness.service.execute_start(prepared["run_id"])
    assert started["status"] == "awaiting_confirmation"
    harness.service.request_confirmation(prepared["run_id"], approved=True)
    original = harness.repository.finish_run
    calls = {"count": 0}

    def flaky(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise OperationalError("UPDATE runs", {}, Exception("database temporarily unavailable"))
        return original(*args, **kwargs)

    monkeypatch.setattr(harness.repository, "finish_run", flaky)
    with pytest.raises(OperationalError):
        harness.service.execute_resume(prepared["run_id"])

    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.QUEUED.value
    assert run.worker_id is None
    assert len(harness.model.requests) == 3

    recovered = harness.service.execute_resume(prepared["run_id"])

    assert recovered["status"] == "success"
    assert len(harness.model.requests) == 3
    assert harness.repository.get_run(prepared["run_id"]).status == RunStatus.SUCCEEDED.value
    assert harness.validation.calls == 1
    events = harness.repository.list_events(run_id=prepared["run_id"])
    assert sum(1 for event in events if event.type == "model_response") == 3
    assert any(event.type == "run_end" for event in events)
    trace_path = Path(recovered["trace"])
    trace_events = json.loads(trace_path.read_text(encoding="utf-8"))["events"]
    assert sum(1 for event in trace_events if event["event"] == "model_response") == 3
    assert trace_events[-1]["event"] == "run_end"


@pytest.mark.parametrize("kind", ["start", "resume"])
def test_retryable_error_before_execution_try_releases_claimed_run(
    worker_factory, monkeypatch, kind
) -> None:
    replies = (
        [_plan_reply(), _patch_reply(), _done_reply()] if kind == "resume" else [_plan_reply()]
    )
    harness = worker_factory(replies, eager=False)
    prepared = harness.service.prepare_start(harness.config())
    run_id = prepared["run_id"]
    if kind == "resume":
        assert harness.service.execute_start(run_id)["status"] == "awaiting_confirmation"
        harness.service.request_confirmation(run_id, approved=True)

    def failing_get_task(_task_id):
        raise OperationalError("SELECT", {}, Exception("database temporarily unavailable"))

    monkeypatch.setattr(harness.repository, "get_task", failing_get_task)
    with pytest.raises(OperationalError):
        if kind == "start":
            harness.service.execute_start(run_id)
        else:
            harness.service.execute_resume(run_id)

    run = harness.repository.get_run(run_id)
    assert run.status == RunStatus.QUEUED.value
    assert run.worker_id is None
    assert run.lease_expires_at is None
    event_types = [event.type for event in harness.repository.list_events(run_id=run_id)]
    assert event_types[-1] == "run_released"


def _takeover_after_first_finish_call(harness, monkeypatch) -> dict:
    from datetime import UTC, datetime, timedelta

    original = harness.repository.finish_run
    state = {"taken_over": False, "events_before_takeover": None}

    def finish_after_takeover(run_id, status, **kwargs):
        if not state["taken_over"]:
            state["taken_over"] = True
            state["events_before_takeover"] = len(harness.repository.list_events(run_id=run_id))
            future = datetime.now(UTC) + timedelta(seconds=120)
            harness.repository.interrupt_expired_leases(now=future)
            harness.repository.requeue_run(run_id)
            harness.repository.claim_run(run_id, worker_id="worker-2", lease_seconds=60)
        return original(run_id, status, **kwargs)

    monkeypatch.setattr(harness.repository, "finish_run", finish_after_takeover)
    return state


def test_finalize_ownership_conflict_returns_lease_lost_without_artifacts(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    run_id = prepared["run_id"]
    assert harness.service.execute_start(run_id)["status"] == "awaiting_confirmation"
    harness.service.request_confirmation(run_id, approved=True)
    run = harness.repository.get_run(run_id)
    artifacts_dir = Path(run.workspace_path).parent / "artifacts"
    artifacts_before = {
        artifact.kind: artifact.sha256 for artifact in harness.repository.list_artifacts(run_id)
    }
    state = _takeover_after_first_finish_call(harness, monkeypatch)

    result = harness.service.execute_resume(run_id)

    assert result["claimed"] is False
    assert result["stop_reason"] == "lease_lost"
    assert result["status"] == RunStatus.RUNNING.value
    current = harness.repository.get_run(run_id)
    assert current.status == RunStatus.RUNNING.value
    assert current.worker_id == "worker-2"
    result_data = json.loads((artifacts_dir / "agent-result.json").read_text(encoding="utf-8"))
    assert result_data["status"] == "awaiting_confirmation"
    assert {
        artifact.kind: artifact.sha256 for artifact in harness.repository.list_artifacts(run_id)
    } == artifacts_before
    events = harness.repository.list_events(run_id=run_id)
    assert len(events) == state["events_before_takeover"] + 3
    assert [event.type for event in events[-3:]] == [
        "lease_expired",
        "run_requeued",
        "run_claimed",
    ]


def test_fail_run_ownership_conflict_skips_artifacts(worker_factory, monkeypatch) -> None:
    harness = worker_factory([], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    run_id = prepared["run_id"]
    artifacts_dir = Path(prepared["workspace_path"]).parent / "artifacts"
    _takeover_after_first_finish_call(harness, monkeypatch)

    result = harness.service.execute_start(run_id)

    assert result["claimed"] is False
    assert result["stop_reason"] == "lease_lost"
    current = harness.repository.get_run(run_id)
    assert current.status == RunStatus.RUNNING.value
    assert current.worker_id == "worker-2"
    assert harness.repository.list_artifacts(run_id) == []
    assert not (artifacts_dir / "agent-result.json").exists()
    event_types = [event.type for event in harness.repository.list_events(run_id=run_id)]
    assert event_types[-3:] == ["lease_expired", "run_requeued", "run_claimed"]


def test_trace_events_are_projected_into_events_table_without_duplicates(worker_factory) -> None:
    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()], eager=True)

    created = harness.client.post("/tasks", json=harness.payload())
    assert created.status_code == 202, created.text
    run_id = created.json()["run_id"]
    assert harness.client.get(f"/runs/{run_id}").json()["run"]["status"] == (
        "awaiting_confirmation"
    )
    harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert harness.client.get(f"/runs/{run_id}").json()["run"]["status"] == "succeeded"

    events = harness.repository.list_events(run_id=run_id)
    trace_events = [event for event in events if event.dedup_key == "trace:1"]
    assert trace_events, "trace projection should store dedup keys"
    types = [event.type for event in events]
    assert {
        "run_start",
        "model_response",
        "plan",
        "interrupt",
        "run_paused",
        "confirmation",
        "tool_call",
        "validation",
        "finalize",
        "run_end",
    } <= set(types)
    assert sum(1 for event in events if event.type == "model_response") == 3
    event_ids = [event.id for event in events]
    assert event_ids == sorted(event_ids)

    count_after = len(events)
    harness.app.tasks[TASK_EXECUTE_RESUME].apply(args=[run_id])
    assert len(harness.repository.list_events(run_id=run_id)) == count_after


def test_cancel_before_tool_execution_prevents_edits(worker_factory) -> None:
    task_id_ref = {"value": None}
    harness_holder = {}

    def hook(call_number: int) -> None:
        if call_number == 2:
            harness_holder["harness"].service.repository.cancel_task(task_id_ref["value"])

    harness = worker_factory(
        [_plan_reply(), _patch_reply(), _done_reply()],
        eager=True,
        hook=hook,
    )
    harness_holder["harness"] = harness

    created = harness.client.post("/tasks", json=harness.payload())
    assert created.status_code == 202, created.text
    body = created.json()
    task_id_ref["value"] = body["task_id"]
    run_id = body["run_id"]
    assert harness.client.get(f"/runs/{run_id}").json()["run"]["status"] == (
        "awaiting_confirmation"
    )

    confirmed = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert confirmed.status_code == 202, confirmed.text

    run = harness.repository.get_run(run_id)
    assert run.status == RunStatus.CANCELLED.value
    workspace = Path(run.workspace_path)
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert harness.validation.calls == 0
    assert len(harness.model.requests) == 2
    result_data = json.loads(
        (workspace.parent / "artifacts" / "agent-result.json").read_text(encoding="utf-8")
    )
    assert result_data["status"] == "cancelled"


def test_cancel_during_plan_stops_before_another_model_call(worker_factory) -> None:
    task_ref = {"id": None}
    holder = {}

    def hook(call_number: int) -> None:
        if call_number == 1:
            holder["harness"].service.repository.cancel_task(task_ref["id"])

    harness = worker_factory(
        [ModelReply(content="still thinking", tool_calls=(), usage=TokenUsage(1, 1, 2))],
        eager=False,
        hook=hook,
    )
    holder["harness"] = harness
    prepared = harness.service.prepare_start(harness.config())
    task_ref["id"] = prepared["task_id"]

    result = harness.service.execute_start(prepared["run_id"])

    assert result["status"] == "cancelled"
    assert len(harness.model.requests) == 1
    assert harness.repository.get_run(prepared["run_id"]).status == RunStatus.CANCELLED.value
    assert harness.validation.calls == 0


def test_stale_worker_stops_when_lease_is_taken_over(worker_factory) -> None:
    harness_holder = {}
    run_ref = {"id": None}

    def hook(call_number: int) -> None:
        if call_number == 2:
            repository = harness_holder["harness"].repository
            from datetime import UTC, datetime, timedelta

            future = datetime.now(UTC) + timedelta(seconds=120)
            repository.interrupt_expired_leases(now=future)
            repository.requeue_run(run_ref["id"])
            repository.claim_run(run_ref["id"], worker_id="worker-2", lease_seconds=60)

    harness = worker_factory(
        [_plan_reply(), _patch_reply(), _done_reply()],
        eager=False,
        hook=hook,
    )
    harness_holder["harness"] = harness
    prepared = harness.service.prepare_start(harness.config())
    run_ref["id"] = prepared["run_id"]
    harness.service.execute_start(prepared["run_id"])
    harness.service.request_confirmation(prepared["run_id"], approved=True)

    result = harness.service.execute_resume(prepared["run_id"])

    assert result.get("status") != "success"
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.RUNNING.value
    assert run.worker_id == "worker-2"
    workspace = Path(run.workspace_path)
    assert (workspace / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert harness.validation.calls == 0


def test_reconcile_task_requeues_and_redispatches_expired_start(worker_factory) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from migration_agent.storage.models import Run

    harness = worker_factory([_plan_reply()], eager=True)
    prepared = harness.service.prepare_start(harness.config())
    claimed = harness.repository.claim_run(
        prepared["run_id"],
        worker_id="dead-worker",
        lease_seconds=60,
    )
    assert claimed is not None
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == claimed.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )

    result = harness.app.tasks[TASK_RECONCILE].apply()

    assert result.result["actions"] == [
        {"run_id": prepared["run_id"], "action": "start"},
    ]
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.AWAITING_CONFIRMATION.value
    assert run.recovery_attempts == 1
    assert len(harness.model.requests) == 1
    event_types = [event.type for event in harness.repository.list_events(run_id=run.id)]
    assert {"lease_expired", "run_requeued", "run_claimed"} <= set(event_types)


def test_reconcile_task_resumes_approved_run_after_lease_expiry(worker_factory) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from migration_agent.storage.models import Run

    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()], eager=True)
    prepared = harness.service.prepare_start(harness.config())
    assert harness.service.execute_start(prepared["run_id"])["status"] == ("awaiting_confirmation")
    harness.service.request_confirmation(prepared["run_id"], approved=True)
    claimed = harness.repository.claim_run(
        prepared["run_id"],
        worker_id="dead-worker",
        lease_seconds=60,
    )
    assert claimed is not None
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == claimed.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )

    result = harness.app.tasks[TASK_RECONCILE].apply()

    assert result.result["actions"] == [
        {"run_id": prepared["run_id"], "action": "resume"},
    ]
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.SUCCEEDED.value
    assert len(harness.model.requests) == 3
    assert harness.validation.calls == 1


def test_reconcile_respects_backoff_and_attempt_limit(worker_factory) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from migration_agent.storage.models import Run, Task

    harness = worker_factory(
        [],
        eager=False,
        recovery_max_attempts=2,
        recovery_backoff_seconds=30.0,
    )
    first = harness.service.prepare_start(harness.config())
    second = harness.service.prepare_start(
        harness.config().__class__(
            **{
                **harness.config().__dict__,
                "workspace_root": harness.workspace / "second",
            }
        )
    )
    for prepared in (first, second):
        assert harness.repository.claim_run(
            prepared["run_id"],
            worker_id="dead-worker",
            lease_seconds=60,
        )
        with harness.database.sessions.begin() as session:
            session.execute(
                update(Run)
                .where(Run.id == UUID(prepared["run_id"]))
                .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
            )

    actions = harness.service.recover_interrupted_runs()
    assert {item["run_id"] for item in actions} == {first["run_id"], second["run_id"]}
    first_run = harness.repository.get_run(first["run_id"])
    assert first_run.status == RunStatus.QUEUED.value
    assert first_run.recovery_attempts == 1
    not_before = first_run.recovery_not_before
    if not_before is not None and not_before.tzinfo is None:
        not_before = not_before.replace(tzinfo=UTC)
    assert not_before is not None and not_before > datetime.now(UTC)
    assert harness.service.recover_interrupted_runs() == []

    # Simulate another crash after the backoff window and the retry cap.
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == UUID(first["run_id"]))
            .values(
                status=RunStatus.INTERRUPTED.value,
                worker_id=None,
                lease_expires_at=None,
                recovery_attempts=2,
                recovery_not_before=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        session.execute(
            update(Run)
            .where(Run.id == UUID(second["run_id"]))
            .values(
                status=RunStatus.INTERRUPTED.value,
                worker_id=None,
                lease_expires_at=None,
                recovery_attempts=1,
                recovery_not_before=datetime.now(UTC) - timedelta(seconds=1),
            )
        )
        session.execute(
            update(Task)
            .where(Task.id.in_([UUID(first["task_id"]), UUID(second["task_id"])]))
            .values(status="interrupted")
        )
    actions = harness.service.recover_interrupted_runs()
    assert {item["run_id"]: item["action"] for item in actions} == {
        first["run_id"]: "failed",
        second["run_id"]: "start",
    }
    assert harness.repository.get_run(first["run_id"]).status == RunStatus.FAILED.value
    assert harness.repository.get_run(first["run_id"]).stop_reason == "recovery_exhausted"
    assert harness.repository.get_run(second["run_id"]).status == RunStatus.QUEUED.value
    assert harness.repository.get_run(second["run_id"]).recovery_attempts == 2


def test_reconcile_fails_when_workspace_is_missing(worker_factory) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from migration_agent.storage.models import Run

    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    assert harness.service.execute_start(prepared["run_id"])["status"] == ("awaiting_confirmation")
    harness.service.request_confirmation(prepared["run_id"], approved=True)
    claimed = harness.repository.claim_run(
        prepared["run_id"],
        worker_id="dead-worker",
        lease_seconds=60,
    )
    assert claimed is not None
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == claimed.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )
    workspace = Path(claimed.workspace_path)
    workspace.rename(workspace.with_name("repo-missing"))

    actions = harness.service.recover_interrupted_runs()

    assert actions == [{"run_id": prepared["run_id"], "action": "failed"}]
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.FAILED.value
    assert run.stop_reason == "recovery_unavailable"


# --------------------------------------------- review fixes: races and robustness


def _takeover_requeue_only_after_first_call(harness, monkeypatch, method_name: str) -> dict:
    from datetime import UTC, datetime, timedelta

    original = getattr(harness.repository, method_name)
    state = {"done": False, "events_before_takeover": None}

    def wrapped(run_id, *args, **kwargs):
        if not state["done"]:
            state["done"] = True
            state["events_before_takeover"] = len(harness.repository.list_events(run_id=run_id))
            future = datetime.now(UTC) + timedelta(seconds=120)
            harness.repository.interrupt_expired_leases(now=future)
            harness.repository.requeue_run(run_id)
        return original(run_id, *args, **kwargs)

    monkeypatch.setattr(harness.repository, method_name, wrapped)
    return state


def test_finalize_state_conflict_after_requeue_does_not_write_stale_artifacts(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    run_id = prepared["run_id"]
    assert harness.service.execute_start(run_id)["status"] == "awaiting_confirmation"
    harness.service.request_confirmation(run_id, approved=True)
    run = harness.repository.get_run(run_id)
    artifacts_dir = Path(run.workspace_path).parent / "artifacts"
    artifacts_before = {
        artifact.kind: artifact.sha256 for artifact in harness.repository.list_artifacts(run_id)
    }
    state = _takeover_requeue_only_after_first_call(harness, monkeypatch, "finish_run")

    result = harness.service.execute_resume(run_id)

    assert result["claimed"] is False
    assert result["stop_reason"] == "lease_lost"
    assert result["status"] == RunStatus.QUEUED.value
    current = harness.repository.get_run(run_id)
    assert current.status == RunStatus.QUEUED.value
    assert current.worker_id is None
    assert harness.repository.get_task(prepared["task_id"]).status == "queued"
    assert {
        artifact.kind: artifact.sha256 for artifact in harness.repository.list_artifacts(run_id)
    } == artifacts_before
    events = harness.repository.list_events(run_id=run_id)
    assert [event.type for event in events[state["events_before_takeover"] :]] == [
        "lease_expired",
        "run_requeued",
    ]
    result_data = json.loads((artifacts_dir / "agent-result.json").read_text(encoding="utf-8"))
    assert result_data["status"] == "awaiting_confirmation"


def test_fail_run_state_conflict_after_requeue_skips_artifacts(worker_factory, monkeypatch) -> None:
    harness = worker_factory([], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    run_id = prepared["run_id"]
    artifacts_dir = Path(prepared["workspace_path"]).parent / "artifacts"
    state = _takeover_requeue_only_after_first_call(harness, monkeypatch, "finish_run")

    result = harness.service.execute_start(run_id)

    assert result["claimed"] is False
    assert result["stop_reason"] == "lease_lost"
    assert result["status"] == RunStatus.QUEUED.value
    current = harness.repository.get_run(run_id)
    assert current.status == RunStatus.QUEUED.value
    assert harness.repository.list_artifacts(run_id) == []
    assert not (artifacts_dir / "agent-result.json").exists()
    events = harness.repository.list_events(run_id=run_id)
    assert [event.type for event in events[state["events_before_takeover"] :]] == [
        "lease_expired",
        "run_requeued",
    ]


def test_mark_awaiting_state_conflict_after_requeue_skips_artifacts(
    worker_factory, monkeypatch
) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    run_id = prepared["run_id"]
    artifacts_dir = Path(prepared["workspace_path"]).parent / "artifacts"
    state = _takeover_requeue_only_after_first_call(
        harness, monkeypatch, "mark_awaiting_confirmation"
    )

    result = harness.service.execute_start(run_id)

    assert result["claimed"] is False
    assert result["stop_reason"] == "lease_lost"
    assert result["status"] == RunStatus.QUEUED.value
    assert harness.repository.list_artifacts(run_id) == []
    assert not (artifacts_dir / "agent-result.json").exists()
    events = harness.repository.list_events(run_id=run_id)
    assert [event.type for event in events[state["events_before_takeover"] :]] == [
        "lease_expired",
        "run_requeued",
    ]


def test_lease_heartbeat_stop_has_bounded_join_timeout() -> None:
    import threading

    from migration_agent.agent.lease import LeaseHeartbeat

    entered = threading.Event()
    release = threading.Event()

    class BlockingRepository:
        def heartbeat(self, *_args, **_kwargs) -> bool:
            entered.set()
            release.wait(timeout=5.0)
            return True

    guard = LeaseHeartbeat(
        BlockingRepository(),
        "run-1",
        "worker-1",
        lease_seconds=3_600.0,
        interval_seconds=1.0,
    )
    guard.start()
    try:
        assert entered.wait(2.0)
        stopped = threading.Event()

        def stop_guard() -> None:
            guard.stop()
            stopped.set()

        stopper = threading.Thread(target=stop_guard, daemon=True)
        stopper.start()
        try:
            assert stopped.wait(1.5), "LeaseHeartbeat.stop blocked on the lease interval"
            assert guard._thread is not None and guard._thread.is_alive()
        finally:
            release.set()
            stopper.join(timeout=2.0)
    finally:
        release.set()
        guard.stop()


def test_worker_and_service_share_retryable_database_errors() -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError
    from redis.exceptions import TimeoutError as RedisTimeoutError
    from sqlalchemy.exc import IntegrityError

    from migration_agent.agent.control import DB_RETRYABLE_ERRORS
    from migration_agent.worker import tasks

    assert set(tasks.RETRYABLE_ERRORS) == set(DB_RETRYABLE_ERRORS) | {
        RedisConnectionError,
        RedisTimeoutError,
    }
    assert IntegrityError not in tasks.RETRYABLE_ERRORS


def test_dispose_runtime_clears_injected_service_factory(monkeypatch) -> None:
    class FakeEngine:
        def dispose(self) -> None:
            pass

    fake_database = SimpleNamespace(engine=FakeEngine(), sessions=object())
    monkeypatch.setattr(runtime, "open_database", lambda: fake_database)
    monkeypatch.setattr(
        runtime,
        "AgentService",
        lambda _repository: SimpleNamespace(name="owned"),
    )
    try:
        runtime.configure_service_factory(lambda: SimpleNamespace(name="injected"))
        assert runtime.get_service().name == "injected"
        runtime.dispose_runtime()
        assert runtime.get_service().name == "owned"
    finally:
        runtime.configure_service_factory(None)
        runtime.dispose_runtime()


def test_trace_hydration_handles_projection_gap(tmp_path: Path) -> None:
    from migration_agent.agent.service import AgentService
    from migration_agent.agent.trace import TraceRecorder

    class FakeRepository:
        def __init__(self) -> None:
            self.appended: list[tuple[int, str, dict]] = []

        def list_trace_events(self, _run_id):
            payloads = []
            for seq in (1, 2, 3, 5, 7):
                payloads.append(
                    SimpleNamespace(
                        payload={
                            "at": "2026-12-15T00:00:00+00:00",
                            "event": f"e{seq}",
                            "value": seq,
                            "trace_seq": seq,
                        }
                    )
                )
            return payloads

        def append_trace_event(self, _run_id, *, trace_seq, event, payload):
            self.appended.append((trace_seq, event, payload))
            return 1

    artifacts_dir = tmp_path / "artifacts"
    trace = TraceRecorder()
    for index in range(1, 6):
        trace.record(f"e{index}", value=index)
    trace.write(artifacts_dir / "agent-trace.json")
    repository = FakeRepository()
    service = AgentService(repository)  # type: ignore[arg-type]

    loaded = service._trace_for_run(SimpleNamespace(id=uuid4()), artifacts_dir)
    loaded.record("after_gap", value=8)

    assert [event["trace_seq"] for event in loaded.events] == [1, 2, 3, 4, 5, 7, 8]
    assert [seq for seq, _event, _payload in repository.appended] == [4, 8]
    assert repository.appended[0][1] == "e4"
    assert repository.appended[-1][1] == "after_gap"


def test_reconcile_delays_dispatch_until_backoff_elapses(worker_factory, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from migration_agent.storage.models import Run

    harness = worker_factory([], eager=False, recovery_backoff_seconds=30.0)
    prepared = harness.service.prepare_start(harness.config())
    assert harness.repository.claim_run(
        prepared["run_id"],
        worker_id="dead-worker",
        lease_seconds=60,
    )
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == UUID(prepared["run_id"]))
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )
    scheduled: list[dict] = []

    def record_dispatch(_self, run_id: str, *, countdown: float | None = None) -> None:
        scheduled.append({"run_id": run_id, "countdown": countdown})

    monkeypatch.setattr(CeleryDispatcher, "enqueue_start", record_dispatch)

    result = harness.app.tasks[TASK_RECONCILE].apply()

    assert result.result["actions"] == [{"run_id": prepared["run_id"], "action": "start"}]
    assert len(scheduled) == 1
    assert scheduled[0]["run_id"] == prepared["run_id"]
    assert scheduled[0]["countdown"] is not None
    assert 0 < scheduled[0]["countdown"] <= 30.0


def test_reconcile_dispatch_failure_cancels_requeued_run(worker_factory, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from migration_agent.storage.models import Run

    harness = worker_factory([], eager=True)
    prepared = harness.service.prepare_start(harness.config())
    claimed = harness.repository.claim_run(
        prepared["run_id"],
        worker_id="dead-worker",
        lease_seconds=60,
    )
    assert claimed is not None
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == claimed.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )

    def failing_dispatch(_self, _run_id) -> None:
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(CeleryDispatcher, "enqueue_start", failing_dispatch)

    result = harness.app.tasks[TASK_RECONCILE].apply()

    assert result.result["actions"] == [{"run_id": prepared["run_id"], "action": "start"}]
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.CANCELLED.value
    task = harness.repository.get_task(prepared["task_id"])
    assert task.status == "cancelled"
    event_types = [event.type for event in harness.repository.list_events(run_id=run.id)]
    assert "reconcile_dispatch_failed" in event_types
    assert "run_cancelled" in event_types


def test_reconcile_transient_dispatch_failure_keeps_run_queued(worker_factory, monkeypatch) -> None:
    from datetime import UTC, datetime, timedelta

    from redis.exceptions import ConnectionError as RedisConnectionError
    from sqlalchemy import update

    from migration_agent.storage.models import Run

    harness = worker_factory([], eager=True)
    prepared = harness.service.prepare_start(harness.config())
    claimed = harness.repository.claim_run(
        prepared["run_id"],
        worker_id="dead-worker",
        lease_seconds=60,
    )
    assert claimed is not None
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == claimed.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )

    def failing_dispatch(_self, _run_id, *, countdown=None) -> None:
        raise RedisConnectionError("broker temporarily unavailable")

    monkeypatch.setattr(CeleryDispatcher, "enqueue_start", failing_dispatch)

    result = harness.app.tasks[TASK_RECONCILE].apply()

    assert result.result["actions"] == [{"run_id": prepared["run_id"], "action": "start"}]
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.QUEUED.value
    task = harness.repository.get_task(prepared["task_id"])
    assert task.status == "queued"
    events = harness.repository.list_events(run_id=run.id)
    event_types = [event.type for event in events]
    assert "reconcile_dispatch_failed" in event_types
    assert "run_cancelled" not in event_types
    failed = [event for event in events if event.type == "reconcile_dispatch_failed"]
    assert failed[-1].payload["transient"] is True


def test_worker_logs_database_task_id_separately_from_request_id(worker_factory, caplog) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())

    with caplog.at_level(logging.INFO, logger="migration_agent.worker.tasks"):
        result = harness.app.tasks[TASK_EXECUTE_START].apply(args=[prepared["run_id"]])

    received = [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("worker task received:")
    ]
    assert received
    assert f"run_id={prepared['run_id']}" in received[0]
    assert f"task_id={prepared['task_id']}" in received[0]
    assert "request_id=" in received[0]
    assert result.result["task_id"] == prepared["task_id"]


def test_worker_rejects_task_outside_allowed_roots(worker_factory, monkeypatch, tmp_path) -> None:
    harness = worker_factory([_plan_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    monkeypatch.setenv("MIGRATION_AGENT_ALLOWED_ROOTS", str(tmp_path / "only-allowed"))

    result = harness.app.tasks[TASK_EXECUTE_START].apply(args=[prepared["run_id"]])

    assert result.result["status"] == "service_error"
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.FAILED.value
    assert run.error_code == "path_not_allowed"
    assert harness.model.requests == []
    assert not Path(run.workspace_path).exists()


@pytest.mark.parametrize(
    ("confirmation", "confirmed_at"),
    [(None, None), ("approved", None)],
)
def test_resume_requires_recorded_confirmation(worker_factory, confirmation, confirmed_at) -> None:
    from sqlalchemy import update

    from migration_agent.storage.models import Run, Task

    harness = worker_factory([_plan_reply(), _patch_reply(), _done_reply()], eager=False)
    prepared = harness.service.prepare_start(harness.config())
    started = harness.service.execute_start(prepared["run_id"])
    assert started["status"] == "awaiting_confirmation"
    with harness.database.sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == UUID(prepared["run_id"]))
            .values(status="queued", confirmation=confirmation, confirmed_at=confirmed_at)
        )
        session.execute(
            update(Task).where(Task.id == UUID(prepared["task_id"])).values(status="queued")
        )
    calls_before = len(harness.model.requests)

    result = harness.app.tasks[TASK_EXECUTE_RESUME].apply(args=[prepared["run_id"]])

    assert result.result["status"] == "service_error"
    run = harness.repository.get_run(prepared["run_id"])
    assert run.status == RunStatus.FAILED.value
    assert run.error_code == "confirmation_required"
    assert len(harness.model.requests) == calls_before


def test_graph_continue_detects_pending_tasks_without_next() -> None:
    from migration_agent.agent.service import AgentService

    assert AgentService._graph_has_pending_work(
        SimpleNamespace(next=(), tasks=(SimpleNamespace(name="execute"),))
    )
    assert AgentService._graph_has_pending_work(SimpleNamespace(next=("verify",), tasks=()))
    assert not AgentService._graph_has_pending_work(SimpleNamespace(next=(), tasks=()))


def test_budget_restores_counters_from_trace_after_crash() -> None:
    from migration_agent.agent.trace import TraceRecorder

    trace = TraceRecorder()
    trace.record(
        "model_response",
        usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    )
    trace.record("tool_call", name="read_file", ok=True)
    trace.record("tool_call", name="replace_text", ok=True)
    trace.events[0]["at"] = "2026-01-01T00:00:00+00:00"
    trace.events[-1]["at"] = "2026-01-01T01:00:00+00:00"
    config = SimpleNamespace(
        budget=AgentBudget(max_model_calls=10, max_tool_calls=10, max_tokens=10_000)
    )

    restored = AgentService._restore_budget(config, SimpleNamespace(usage=None), trace)
    assert restored.model_calls == 1
    assert restored.tool_calls == 2
    assert restored.usage.total_tokens == 120
    assert restored.elapsed_seconds() < 1.0

    # A persisted snapshot that is ahead of the trace stays authoritative.
    stored = {"model_calls": 4, "tool_calls": 9, "total_tokens": 900, "elapsed_seconds": 12.5}
    kept = AgentService._restore_budget(config, SimpleNamespace(usage=stored), trace)
    assert kept.model_calls == 4
    assert kept.tool_calls == 9
    assert kept.elapsed_seconds() >= 12.5

    stored_elapsed = {"model_calls": 0, "tool_calls": 0, "elapsed_seconds": 7.5}
    restored_elapsed = AgentService._restore_budget(
        config, SimpleNamespace(usage=stored_elapsed), trace
    )
    assert 7.5 <= restored_elapsed.elapsed_seconds() < 8.5


# --------------------------------------------------- real Redis (opt-in only)


def _decode_message(raw: str) -> dict:
    message = json.loads(raw)
    body = json.loads(base64.b64decode(message["body"]).decode("utf-8"))
    # Celery protocol v2: [args, kwargs, embed]
    return {"message": message, "args": body[0], "kwargs": body[1], "embed": body[2]}


def _delete_prefixed_keys(client, prefix: str) -> None:
    keys = list(client.scan_iter(match=f"{prefix}*"))
    if keys:
        client.delete(*keys)


@pytest.fixture()
def redis_client():
    if not REDIS_TEST_URL:
        pytest.skip("MIGRATION_AGENT_TEST_REDIS_URL is not set")
    redis = pytest.importorskip("redis")
    client = redis.Redis.from_url(REDIS_TEST_URL, socket_connect_timeout=2, socket_timeout=2)
    try:
        client.ping()
    except Exception as error:  # pragma: no cover - environment dependent
        client.close()
        pytest.skip(f"Redis is not reachable: {error}")
    yield client
    client.close()


def test_redis_dispatcher_publishes_only_run_id(worker_factory, redis_client) -> None:
    prefix = f"migration_agent_test:{uuid4().hex}:"
    harness = worker_factory(
        [_plan_reply()],
        eager=False,
        redis_url=REDIS_TEST_URL,
        key_prefix=prefix,
    )
    try:
        prepared = harness.service.prepare_start(harness.config())
        run_id = prepared["run_id"]
        harness.dispatcher.enqueue_start(run_id)

        queue_key = f"{prefix}{QUEUE_START}"
        assert redis_client.llen(queue_key) == 1
        raw = redis_client.lindex(queue_key, 0)
        decoded = _decode_message(raw)
        assert decoded["message"]["headers"]["id"] == f"start:{run_id}"
        assert decoded["message"]["headers"]["task"] == TASK_EXECUTE_START
        assert decoded["args"] == [run_id]
        assert decoded["kwargs"] == {}
        assert str(harness.workspace) not in json.dumps(decoded)
        assert str(harness.source) not in json.dumps(decoded)

        harness.dispatcher.enqueue_resume(run_id)
        resume_key = f"{prefix}{QUEUE_RESUME}"
        assert redis_client.llen(resume_key) == 1
        resume_message = _decode_message(redis_client.lindex(resume_key, 0))
        assert resume_message["message"]["headers"]["id"] == f"resume:{run_id}"
        assert resume_message["args"] == [run_id]
    finally:
        _delete_prefixed_keys(redis_client, prefix)


def test_redis_redelivered_message_does_not_repeat_model_calls(
    worker_factory, redis_client
) -> None:
    prefix = f"migration_agent_test:{uuid4().hex}:"
    harness = worker_factory(
        [_plan_reply(), _patch_reply(), _done_reply()],
        eager=False,
        redis_url=REDIS_TEST_URL,
        key_prefix=prefix,
    )
    try:
        prepared = harness.service.prepare_start(harness.config())
        run_id = prepared["run_id"]
        harness.dispatcher.enqueue_start(run_id)

        start_key = f"{prefix}{QUEUE_START}"
        raw = redis_client.lpop(start_key)
        delivered = _decode_message(raw)
        assert delivered["args"] == [run_id]

        start_task = harness.app.tasks[TASK_EXECUTE_START]
        first = start_task.apply(args=[run_id], task_id=f"start:{run_id}")
        assert first.result["status"] == RunStatus.AWAITING_CONFIRMATION.value
        assert len(harness.model.requests) == 1

        redelivered = start_task.apply(args=[run_id], task_id=f"start:{run_id}")
        assert redelivered.result["claimed"] is False
        assert len(harness.model.requests) == 1

        harness.service.request_confirmation(run_id, approved=True)
        harness.dispatcher.enqueue_resume(run_id)
        resume_key = f"{prefix}{QUEUE_RESUME}"
        resume_raw = redis_client.lpop(resume_key)
        resume_delivered = _decode_message(resume_raw)
        assert resume_delivered["message"]["headers"]["id"] == f"resume:{run_id}"

        resume_task = harness.app.tasks[TASK_EXECUTE_RESUME]
        resumed = resume_task.apply(args=[run_id], task_id=f"resume:{run_id}")
        assert resumed.result["status"] == "success"
        assert harness.repository.get_run(run_id).status == RunStatus.SUCCEEDED.value
        assert len(harness.model.requests) == 3

        duplicate_resume = resume_task.apply(args=[run_id], task_id=f"resume:{run_id}")
        assert duplicate_resume.result["claimed"] is False
        assert len(harness.model.requests) == 3
    finally:
        _delete_prefixed_keys(redis_client, prefix)
