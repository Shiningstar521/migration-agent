"""FastAPI contract-layer tests using SQLite and an in-memory checkpointer."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from migration_agent.agent import service as service_module
from migration_agent.agent.model import ModelReply, TokenUsage, ToolCall
from migration_agent.agent.service import AgentService, ServiceError
from migration_agent.agent.validation import ValidationOutcome
from migration_agent.api import deps as deps_module
from migration_agent.api.app import create_app
from migration_agent.api.errors import ApiError
from migration_agent.api.security import require_auth
from migration_agent.storage import (
    ConflictError,
    Database,
    InvalidTransitionError,
    NotFoundError,
    TaskRepository,
    open_database,
)
from migration_agent.storage.models import Base
from migration_agent.timeutil import iso_utc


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


class FailingService:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def status(self, run_id, include_preflight=False):
        raise self.error


class RecordingDispatcher:
    def __init__(self) -> None:
        self.starts: list[str] = []
        self.resumes: list[str] = []

    def enqueue_start(self, run_id: str) -> None:
        self.starts.append(run_id)

    def enqueue_resume(self, run_id: str) -> None:
        self.resumes.append(run_id)


class RaisingStartDispatcher(RecordingDispatcher):
    def enqueue_start(self, run_id: str) -> None:
        super().enqueue_start(run_id)
        raise RuntimeError("broker unavailable")


class RaisingResumeDispatcher(RecordingDispatcher):
    def enqueue_resume(self, run_id: str) -> None:
        super().enqueue_resume(run_id)
        raise RuntimeError("broker unavailable")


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
class ApiHarness:
    client: TestClient
    service: AgentService
    repository: TaskRepository
    database: Database
    dispatcher: RecordingDispatcher
    model: ScriptedModel
    validation: ScriptedValidation
    source: Path
    contract: Path
    target: Path
    workspace: Path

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

    def start(self, **overrides) -> dict:
        response = self.client.post("/tasks", json=self.payload(**overrides))
        assert response.status_code == 202, response.text
        return response.json()

    def execute_start(self, run_id: str) -> dict:
        return self.service.execute_start(run_id)

    def execute_resume(self, run_id: str) -> dict:
        return self.service.execute_resume(run_id)


@pytest.fixture()
def api_factory(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    (target / "pyproject.toml").write_text('[project]\nname = "target"\n', encoding="utf-8")
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")

    url = f"sqlite+pysqlite:///{(tmp_path / 'api.db').as_posix()}"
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
        dispatcher: RecordingDispatcher | None = None,
    ) -> ApiHarness:
        model = ScriptedModel(list(replies))
        validation = ScriptedValidation()
        dispatcher = dispatcher or RecordingDispatcher()
        service = AgentService(
            repository,
            checkpointer_url="postgresql+psycopg://unused",
            model=model,
            validation_runner=validation,
            lease_seconds=60.0,
        )
        client = TestClient(create_app(service=service, dispatcher=dispatcher))
        clients.append(client)
        return ApiHarness(
            client=client,
            service=service,
            repository=repository,
            database=database,
            dispatcher=dispatcher,
            model=model,
            validation=validation,
            source=source,
            contract=contract,
            target=target,
            workspace=tmp_path / "tasks",
        )

    try:
        yield build
    finally:
        for client in clients:
            client.close()
        database.engine.dispose()


def test_post_tasks_enqueues_start_without_running_model(api_factory) -> None:
    harness = api_factory([_plan_reply()])

    body = harness.start()

    assert body["status"] == "queued"
    assert body["enqueued"] == "start"
    assert body["run_id"]
    assert body["task_id"]
    assert body["thread_id"]
    assert harness.dispatcher.starts == [body["run_id"]]
    assert harness.dispatcher.resumes == []
    assert harness.model.requests == []
    run = harness.repository.get_run(body["run_id"])
    assert run.status == "queued"
    assert run.start_checkpoint is None
    assert not Path(run.workspace_path).exists()


def test_post_tasks_rejects_workspace_inside_source(api_factory) -> None:
    harness = api_factory([_plan_reply()])

    response = harness.client.post(
        "/tasks",
        json=harness.payload(workspace_root=str(harness.source / "tasks")),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_request"
    assert harness.dispatcher.starts == []
    assert harness.model.requests == []


def test_start_dispatch_failure_cancels_queued_run(api_factory) -> None:
    dispatcher = RaisingStartDispatcher()
    harness = api_factory([_plan_reply()], dispatcher=dispatcher)

    response = harness.client.post("/tasks", json=harness.payload())

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "dispatch_failed"
    tasks = harness.repository.list_tasks()
    assert len(tasks) == 1
    assert tasks[0].status == "cancelled"
    runs = harness.repository.list_runs(tasks[0].id)
    assert len(runs) == 1
    assert runs[0].status == "cancelled"
    assert dispatcher.starts == [str(runs[0].id)]
    assert harness.model.requests == []


def test_resume_dispatch_failure_cancels_queued_run(api_factory) -> None:
    dispatcher = RaisingResumeDispatcher()
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()], dispatcher=dispatcher)
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)

    response = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "dispatch_failed"
    assert harness.repository.get_run(run_id).status == "cancelled"
    assert harness.repository.get_task(started["task_id"]).status == "cancelled"
    assert dispatcher.resumes == [run_id]


def test_preflight_for_fresh_queued_run_reports_start_pending(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()

    response = harness.client.get(
        f"/runs/{started['run_id']}/status",
        params={"preflight": "true"},
    )

    assert response.status_code == 200, response.text
    preflight = response.json()["preflight"]
    assert preflight is not None
    assert preflight["required_action"] == "start"
    assert preflight["resumable"] is False
    assert preflight["errors"] == []
    assert preflight["graph"] is None


def test_worker_execute_start_pauses_at_confirmation(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()

    result = harness.execute_start(started["run_id"])

    assert result["status"] == "awaiting_confirmation"
    assert harness.repository.get_run(started["run_id"]).status == "awaiting_confirmation"
    assert Path(result["repository"]).is_dir()
    assert len(harness.model.requests) == 1


def test_status_reports_live_usage_during_run(api_factory) -> None:
    """Usage in status is aggregated from events so it updates while running."""
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start()
    harness.execute_start(started["run_id"])  # stops at confirmation, 1 model call

    status = harness.client.get(f"/runs/{started['run_id']}/status").json()

    assert status["run"]["usage"]["model_calls"] == 1
    assert status["run"]["usage"]["total_tokens"] == 7
    assert status["run"]["usage"]["limits"]["max_model_calls"] == 10


def test_status_live_usage_is_not_truncated_to_recent_events(api_factory) -> None:
    from uuid import UUID as _UUID

    from migration_agent.storage.models import Event as EventModel

    harness = api_factory([_plan_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)
    task_uuid = _UUID(started["task_id"])
    run_uuid = _UUID(run_id)
    with harness.database.sessions.begin() as session:
        session.add_all(
            [
                EventModel(
                    task_id=task_uuid,
                    run_id=run_uuid,
                    type="model_response",
                    payload={
                        "usage": {
                            "prompt_tokens": 2,
                            "completion_tokens": 3,
                            "total_tokens": 5,
                        }
                    },
                )
                for _ in range(1_100)
            ]
            + [
                EventModel(task_id=task_uuid, run_id=run_uuid, type="tool_call", payload={})
                for _ in range(3)
            ]
        )

    status = harness.client.get(f"/runs/{run_id}/status").json()

    usage = status["run"]["usage"]
    assert usage["model_calls"] == 1_101
    assert usage["tool_calls"] == 3
    assert usage["total_tokens"] == 7 + 1_100 * 5
    assert len(status["events"]) == 1_000


def test_task_run_and_terminal_preflight_views(api_factory) -> None:
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start()
    run_id = started["run_id"]
    task_id = started["task_id"]
    harness.execute_start(run_id)

    confirmed = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert confirmed.status_code == 202, confirmed.text
    assert confirmed.json()["status"] == "queued"
    assert confirmed.json()["enqueued"] == "resume"
    assert harness.dispatcher.resumes == [run_id]
    assert len(harness.model.requests) == 1

    resumed = harness.execute_resume(run_id)
    assert resumed["status"] == "success"

    task_response = harness.client.get(f"/tasks/{task_id}")
    assert task_response.status_code == 200, task_response.text
    task_body = task_response.json()
    assert task_body["task"]["id"] == task_id
    assert task_body["task"]["status"] == "succeeded"
    assert [item["id"] for item in task_body["runs"]] == [run_id]

    run_response = harness.client.get(f"/runs/{run_id}")
    assert run_response.status_code == 200, run_response.text
    run_body = run_response.json()
    assert run_body["run"]["id"] == run_id
    assert run_body["run"]["attempt"] == 1
    assert run_body["run"]["status"] == "succeeded"
    assert run_body["task"]["status"] == "succeeded"
    assert run_body["events"]
    assert any(item["kind"] == "result" for item in run_body["artifacts"])

    status_response = harness.client.get(
        f"/runs/{run_id}/status",
        params={"preflight": "true"},
    )
    assert status_response.status_code == 200, status_response.text
    preflight = status_response.json()["preflight"]
    assert preflight is not None
    assert preflight["required_action"] == "none"
    assert preflight["resumable"] is False


def test_events_after_id_returns_only_newer_events(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)

    initial = harness.client.get(f"/runs/{run_id}/events")
    assert initial.status_code == 200, initial.text
    events = initial.json()["events"]
    assert events
    ids = [event["id"] for event in events]
    assert ids == sorted(ids)

    appended_id = harness.repository.append_event(
        started["task_id"],
        "test_appended",
        {"sequence": 1},
        run_id=run_id,
    )
    newer = harness.client.get(
        f"/runs/{run_id}/events",
        params={"after_id": ids[-1]},
    )
    assert newer.status_code == 200, newer.text
    assert [event["id"] for event in newer.json()["events"]] == [appended_id]


def _parse_sse(lines: list[str]) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in lines:
        if not line:
            if current:
                messages.append(current)
                current = {}
            continue
        if line.startswith(":"):
            continue
        key, separator, value = line.partition(":")
        if separator:
            current[key] = value.lstrip(" ")
    if current:
        messages.append(current)
    return messages


def test_events_stream_replays_events_and_closes_on_terminal(api_factory) -> None:
    harness = api_factory([])
    started = harness.start()
    run_id = started["run_id"]
    assert harness.repository.cancel_task(started["task_id"]) is True

    with harness.client.stream("GET", f"/runs/{run_id}/events/stream") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        lines = list(response.iter_lines())

    messages = _parse_sse(lines)
    assert messages
    ids = [int(message["id"]) for message in messages]
    assert ids == sorted(ids)
    types = [message["event"] for message in messages]
    assert {"run_created", "run_cancelled", "task_cancelled"} <= set(types)
    last = messages[-1]
    data = json.loads(last["data"])
    assert data["id"] == int(last["id"])
    assert data["type"] == last["event"]
    assert isinstance(data["payload"], dict)


def test_events_stream_resumes_from_after_id_and_last_event_id(api_factory) -> None:
    harness = api_factory([])
    started = harness.start()
    run_id = started["run_id"]
    assert harness.repository.cancel_task(started["task_id"]) is True
    stored = harness.repository.list_events(run_id=run_id)
    assert len(stored) >= 3
    after_second = stored[1].id

    with harness.client.stream(
        "GET",
        f"/runs/{run_id}/events/stream",
        params={"after_id": after_second},
    ) as response:
        assert response.status_code == 200
        messages = _parse_sse(list(response.iter_lines()))
    assert [int(message["id"]) for message in messages] == [
        event.id for event in stored if event.id > after_second
    ]

    header_cursor = stored[2].id
    with harness.client.stream(
        "GET",
        f"/runs/{run_id}/events/stream",
        params={"after_id": 0},
        headers={"Last-Event-ID": str(header_cursor)},
    ) as response:
        assert response.status_code == 200
        messages = _parse_sse(list(response.iter_lines()))
    assert [int(message["id"]) for message in messages] == [
        event.id for event in stored if event.id > header_cursor
    ]


def test_events_stream_stays_open_until_terminal_with_heartbeat(api_factory) -> None:
    harness = api_factory([])
    started = harness.start()
    run_id = started["run_id"]
    lines: list[str] = []
    errors: list[BaseException] = []

    def reader() -> None:
        try:
            with harness.client.stream(
                "GET",
                f"/runs/{run_id}/events/stream",
                params={"poll_interval": 0.25, "heartbeat_interval": 0.1},
            ) as response:
                assert response.status_code == 200
                for line in response.iter_lines():
                    lines.append(line)
        except BaseException as error:  # pragma: no cover - surfaced in assertion
            errors.append(error)

    stream_thread = threading.Thread(target=reader, daemon=True)
    stream_thread.start()
    time.sleep(0.6)
    assert stream_thread.is_alive()
    assert harness.repository.cancel_task(started["task_id"]) is True
    stream_thread.join(timeout=5)
    assert not stream_thread.is_alive()
    assert errors == []
    assert any(line.startswith(": keep-alive") for line in lines)
    messages = _parse_sse(lines)
    assert "run_cancelled" in {message["event"] for message in messages}


def test_events_stream_rejects_too_small_poll_interval(api_factory) -> None:
    harness = api_factory([])
    started = harness.start()

    response = harness.client.get(
        f"/runs/{started['run_id']}/events/stream",
        params={"poll_interval": 0.05},
    )

    assert response.status_code == 422


def test_events_stream_closes_on_interrupted_run(api_factory) -> None:
    from datetime import UTC, datetime, timedelta

    harness = api_factory([])
    started = harness.start()
    run_id = started["run_id"]
    claimed = harness.repository.claim_run(run_id, worker_id="dead-worker", lease_seconds=60)
    assert claimed is not None
    interrupted = harness.repository.interrupt_expired_leases(
        now=datetime.now(UTC) + timedelta(seconds=120)
    )
    assert interrupted

    with harness.client.stream("GET", f"/runs/{run_id}/events/stream") as response:
        assert response.status_code == 200
        lines = list(response.iter_lines())

    messages = _parse_sse(lines)
    assert "lease_expired" in {message["event"] for message in messages}


def test_events_stream_accepts_bearer_token(api_factory, monkeypatch) -> None:
    harness = api_factory([])
    started = harness.start()
    run_id = started["run_id"]
    assert harness.repository.cancel_task(started["task_id"]) is True

    monkeypatch.setenv("MIGRATION_AGENT_API_TOKEN", "secret-token")
    with harness.client.stream(
        "GET",
        f"/runs/{run_id}/events/stream",
        headers={"Authorization": "Bearer secret-token"},
    ) as response:
        assert response.status_code == 200
        lines = list(response.iter_lines())
    assert _parse_sse(lines)
    assert harness.client.get(f"/runs/{run_id}/events/stream").status_code == 401


def test_resume_endpoint_dispatches_queued_approved_run(api_factory) -> None:
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)
    harness.service.request_confirmation(run_id, approved=True)
    assert harness.dispatcher.resumes == []

    response = harness.client.post(f"/runs/{run_id}/resume")

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["enqueued"] == "resume"
    assert harness.dispatcher.resumes == [run_id]
    resumed = harness.execute_resume(run_id)
    assert resumed["status"] == "success"


def test_resume_endpoint_requeues_interrupted_run(api_factory) -> None:
    from datetime import UTC, datetime, timedelta

    harness = api_factory([])
    started = harness.start()
    run_id = started["run_id"]
    claimed = harness.repository.claim_run(run_id, worker_id="dead-worker", lease_seconds=60)
    assert claimed is not None
    assert harness.repository.interrupt_expired_leases(
        now=datetime.now(UTC) + timedelta(seconds=120)
    )

    response = harness.client.post(f"/runs/{run_id}/resume")

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["enqueued"] == "start"
    assert harness.dispatcher.starts == [run_id, run_id]
    run = harness.repository.get_run(run_id)
    assert run.status == "queued"
    assert run.recovery_attempts == 1
    assert harness.repository.get_task(started["task_id"]).status == "queued"


def test_resume_endpoint_rejects_awaiting_confirmation_run(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    harness.execute_start(started["run_id"])

    response = harness.client.post(f"/runs/{started['run_id']}/resume")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "run_not_resumable"
    assert harness.dispatcher.resumes == []


def test_resume_endpoint_dispatch_failure_cancels_queued_run(api_factory) -> None:
    dispatcher = RaisingResumeDispatcher()
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()], dispatcher=dispatcher)
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)
    harness.service.request_confirmation(run_id, approved=True)

    response = harness.client.post(f"/runs/{run_id}/resume")

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "dispatch_failed"
    assert harness.repository.get_run(run_id).status == "cancelled"
    assert harness.repository.get_task(started["task_id"]).status == "cancelled"


def test_artifacts_index_download_and_path_escape(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)

    index = harness.client.get(f"/runs/{run_id}/artifacts")
    assert index.status_code == 200, index.text
    kinds = {item["kind"] for item in index.json()["artifacts"]}
    assert {"analysis", "initial_snapshot", "result"} <= kinds

    download = harness.client.get(f"/runs/{run_id}/artifacts/analysis")
    assert download.status_code == 200, download.text
    assert download.content

    harness.repository.record_artifact(
        run_id,
        kind="escape",
        relative_path="../escape.txt",
        sha256="0" * 64,
        byte_count=1,
    )
    escaped = harness.client.get(f"/runs/{run_id}/artifacts/escape")
    assert escaped.status_code == 400, escaped.text
    assert escaped.json()["error"]["code"] == "artifact_path_escape"

    missing = harness.client.get(f"/runs/{run_id}/artifacts/not-registered")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_confirm_reject_does_not_resume_or_need_model_key(api_factory, monkeypatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    harness = api_factory([_plan_reply()])
    started = harness.start()
    harness.execute_start(started["run_id"])

    response = harness.client.post(
        f"/runs/{started['run_id']}/confirm",
        json={"approved": False},
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "plan_rejected"
    assert harness.repository.get_run(started["run_id"]).status == "cancelled"
    assert harness.dispatcher.resumes == []
    assert (harness.source / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert len(harness.model.requests) == 1


def test_confirm_approval_requires_model_configuration(api_factory, monkeypatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    harness = api_factory([_plan_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)
    harness.service.model = None

    response = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "model_not_configured"
    assert harness.repository.get_run(run_id).status == "awaiting_confirmation"
    assert harness.dispatcher.resumes == []


def test_resume_queued_approved_run_requires_model_configuration(api_factory, monkeypatch) -> None:
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    run_id = harness.start()["run_id"]
    harness.execute_start(run_id)
    approved = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert approved.status_code == 202, approved.text
    harness.service.model = None
    harness.repository.delete_app_settings()
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    resumes_before = list(harness.dispatcher.resumes)

    response = harness.client.post(f"/runs/{run_id}/resume")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "model_not_configured"
    assert harness.repository.get_run(run_id).status == "queued"
    assert harness.dispatcher.resumes == resumes_before


def test_confirm_approval_enqueues_resume_and_worker_completes(api_factory) -> None:
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)

    response = harness.client.post(
        f"/runs/{run_id}/confirm",
        json={"approved": True},
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["enqueued"] == "resume"
    assert harness.dispatcher.resumes == [run_id]
    assert len(harness.model.requests) == 1

    resumed = harness.execute_resume(run_id)
    assert resumed["status"] == "success"
    assert resumed["source_unchanged"] is True
    assert (Path(resumed["repository"]) / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    assert harness.validation.calls == 1


def test_cancel_is_idempotent_for_terminal_tasks(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)

    first = harness.client.post(f"/runs/{run_id}/cancel")
    assert first.status_code == 200, first.text
    assert first.json()["cancelled"] is True
    assert harness.repository.get_run(run_id).status == "cancelled"
    assert harness.repository.get_task(started["task_id"]).status == "cancelled"

    second = harness.client.post(f"/runs/{run_id}/cancel")
    assert second.status_code == 200, second.text
    assert second.json()["cancelled"] is False


def test_cancel_before_worker_prevents_execution(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    run_id = started["run_id"]

    response = harness.client.post(f"/runs/{run_id}/cancel")

    assert response.status_code == 200, response.text
    assert response.json()["cancelled"] is True
    result = harness.execute_start(run_id)
    assert result["claimed"] is False
    assert result["status"] == "cancelled"
    assert harness.model.requests == []


def test_not_found_and_preflight_failed_are_mapped(api_factory, monkeypatch) -> None:
    harness = api_factory([_plan_reply()])

    missing = harness.client.get(f"/runs/{uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    started = harness.start()
    harness.execute_start(started["run_id"])

    def not_resumable(run_id, **_kwargs):
        return {
            "schema_version": 1,
            "run_id": str(run_id),
            "task_id": started["task_id"],
            "status": "awaiting_confirmation",
            "resumable": False,
            "required_action": "none",
            "checks": [],
            "errors": ["graph"],
            "repair_actions": [],
            "graph": None,
        }

    monkeypatch.setattr(harness.service, "preflight_resume", not_resumable)
    response = harness.client.post(
        f"/runs/{started['run_id']}/confirm",
        json={"approved": True},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "preflight_failed"
    assert harness.dispatcher.resumes == []


def test_task_request_rejects_secret_fields(api_factory) -> None:
    harness = api_factory([])

    response = harness.client.post("/tasks", json=harness.payload(api_key="secret"))

    assert response.status_code == 422


def test_importing_the_api_does_not_open_a_database() -> None:
    backend = Path(__file__).resolve().parents[1]
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("MIGRATION_AGENT_")
    }
    result = subprocess.run(
        [sys.executable, "-c", "import migration_agent.api.app"],
        cwd=backend,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        pytest.param(ServiceError("detail", code="invalid_transition"), 409, id="invalid"),
        pytest.param(
            ServiceError("detail", code="task_status_conflict"),
            409,
            id="task_conflict",
        ),
        pytest.param(
            ServiceError("detail", code="artifact_exists"),
            409,
            id="artifact_exists",
        ),
        pytest.param(
            ServiceError("detail", code="run_not_awaiting_confirmation"),
            409,
            id="not_awaiting",
        ),
        pytest.param(ServiceError("detail", code="run_not_queued"), 409, id="not_queued"),
        pytest.param(ServiceError("detail", code="run_not_claimable"), 409, id="not_claimable"),
        pytest.param(
            ServiceError("detail", code="preflight_failed"),
            409,
            id="preflight",
        ),
        pytest.param(
            ServiceError("detail", code="invalid_artifact"),
            500,
            id="invalid_artifact",
        ),
        pytest.param(ServiceError("detail", code="workspace_error"), 500, id="workspace"),
        pytest.param(NotFoundError("detail"), 404, id="storage_not_found"),
        pytest.param(
            ConflictError("detail", code="active_run_exists"),
            409,
            id="active_run",
        ),
        pytest.param(
            ConflictError("detail", code="task_status_conflict"),
            409,
            id="storage_task_conflict",
        ),
        pytest.param(InvalidTransitionError("detail"), 409, id="storage_invalid"),
    ],
)
def test_error_codes_map_to_stable_statuses(error, expected_status) -> None:
    client = TestClient(create_app(service=FailingService(error)))

    response = client.get(f"/runs/{uuid4()}")

    assert response.status_code == expected_status, response.text
    assert response.json()["error"]["code"] == error.code
    assert "detail" not in response.text


def test_error_messages_do_not_leak_internal_paths() -> None:
    error = ServiceError(
        "artifact C:\\private\\artifact.json is corrupted",
        code="invalid_artifact",
    )
    client = TestClient(create_app(service=FailingService(error)))

    response = client.get(f"/runs/{uuid4()}")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "invalid_artifact"
    assert "C:\\private" not in response.text
    assert "artifact.json" not in response.text


def test_concurrent_database_initialization_creates_one_engine(monkeypatch) -> None:
    app = FastAPI()
    app.state.database = None
    app.state.service = None
    release = threading.Event()
    both_ready = threading.Barrier(2)
    calls: list[int] = []
    calls_lock = threading.Lock()

    def fake_open_database():
        with calls_lock:
            calls.append(1)
        release.wait(timeout=5)
        return object()

    monkeypatch.setattr(deps_module, "open_database", fake_open_database)
    results: list[object] = []

    def worker() -> None:
        both_ready.wait(timeout=5)
        results.append(deps_module.ensure_database(app))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    release.set()
    for thread in threads:
        thread.join(timeout=5)

    assert len(calls) == 1
    assert len(results) == 2
    assert results[0] is results[1]
    assert app.state.database is results[0]


def test_confirm_twice_returns_conflict(api_factory) -> None:
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start()
    run_id = started["run_id"]
    harness.execute_start(run_id)

    first = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "queued"
    harness.execute_resume(run_id)

    second = harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "run_not_awaiting_confirmation"


def test_lifespan_releases_lazy_database_and_service(monkeypatch) -> None:
    app = create_app()

    class FakeEngine:
        def __init__(self) -> None:
            self.disposed = False

        def dispose(self) -> None:
            self.disposed = True

    engine = FakeEngine()
    database = SimpleNamespace(engine=engine, sessions=object())
    monkeypatch.setattr(deps_module, "open_database", lambda: database)

    service = deps_module.get_service(SimpleNamespace(app=app))
    assert app.state.service is service
    assert app.state.service_owned is True
    assert app.state.database is database

    async def run_lifespan() -> None:
        async with deps_module.lifespan(app):
            pass

    asyncio.run(run_lifespan())

    assert engine.disposed is True
    assert app.state.database is None
    assert app.state.service is None
    assert app.state.service_owned is False


def test_lifespan_preserves_injected_service() -> None:
    injected = FailingService(RuntimeError("unused"))
    app = create_app(service=injected)

    assert deps_module.get_service(SimpleNamespace(app=app)) is injected
    assert app.state.service_owned is False

    async def run_lifespan() -> None:
        async with deps_module.lifespan(app):
            pass

    asyncio.run(run_lifespan())

    assert app.state.service is injected


def test_concurrent_get_service_creates_one_service(monkeypatch) -> None:
    app = create_app()
    release = threading.Event()
    both_ready = threading.Barrier(2)
    database_calls: list[int] = []
    service_calls: list[int] = []
    calls_lock = threading.Lock()

    class FakeService:
        pass

    class FakeDatabase:
        sessions = object()

    def fake_open_database():
        with calls_lock:
            database_calls.append(1)
        release.wait(timeout=5)
        return FakeDatabase()

    def fake_agent_service(_repository):
        with calls_lock:
            service_calls.append(1)
        return FakeService()

    monkeypatch.setattr(deps_module, "open_database", fake_open_database)
    monkeypatch.setattr(deps_module, "AgentService", fake_agent_service)
    results: list[object] = []

    def worker() -> None:
        both_ready.wait(timeout=5)
        results.append(deps_module.get_service(SimpleNamespace(app=app)))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    release.set()
    for thread in threads:
        thread.join(timeout=5)

    assert len(database_calls) == 1
    assert len(service_calls) == 1
    assert len(results) == 2
    assert results[0] is results[1]
    assert app.state.service is results[0]


def test_api_token_is_enforced_when_configured(api_factory, monkeypatch) -> None:
    monkeypatch.setenv("MIGRATION_AGENT_API_TOKEN", "secret-token")
    harness = api_factory([_plan_reply()])

    missing = harness.client.post("/tasks", json=harness.payload())
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "unauthorized"

    wrong = harness.client.post(
        "/tasks",
        json=harness.payload(),
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert wrong.status_code == 401

    approved = harness.client.post(
        "/tasks",
        json=harness.payload(),
        headers={"Authorization": "Bearer secret-token"},
    )
    assert approved.status_code == 202, approved.text
    run_id = approved.json()["run_id"]

    authorized = harness.client.get(
        f"/runs/{run_id}",
        headers={"Authorization": "Bearer secret-token"},
    )
    assert authorized.status_code == 200
    assert harness.client.get(f"/runs/{run_id}").status_code == 401
    assert harness.client.get(f"/runs/{run_id}/events/stream").status_code == 401
    for path in ("/docs", "/openapi.json", "/redoc"):
        assert harness.client.get(path).status_code == 401
        assert (
            harness.client.get(
                path,
                headers={"Authorization": "Bearer secret-token"},
            ).status_code
            == 200
        )


def test_allowed_roots_restrict_task_paths(api_factory, monkeypatch) -> None:
    harness = api_factory([_plan_reply()])
    monkeypatch.setenv("MIGRATION_AGENT_ALLOWED_ROOTS", str(harness.source.parent))

    accepted = harness.client.post("/tasks", json=harness.payload())
    assert accepted.status_code == 202, accepted.text

    outside = str(harness.source.parent.parent)
    rejected = harness.client.post("/tasks", json=harness.payload(source=outside))
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error"]["code"] == "path_not_allowed"
    assert outside not in rejected.text


def test_allowed_images_restrict_task_image(api_factory, monkeypatch) -> None:
    harness = api_factory([_plan_reply()])
    monkeypatch.setenv("MIGRATION_AGENT_ALLOWED_IMAGES", "migration-agent-runner:py312")

    rejected = harness.client.post(
        "/tasks",
        json=harness.payload(image="untrusted/runner:latest"),
    )

    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error"]["code"] == "image_not_allowed"
    assert harness.dispatcher.starts == []


def test_start_draft_revalidates_allowed_roots(api_factory, monkeypatch) -> None:
    harness = api_factory([])
    created = harness.client.post("/tasks/drafts", json=harness.payload())
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]

    monkeypatch.setenv("MIGRATION_AGENT_ALLOWED_ROOTS", str(harness.workspace))
    rejected = harness.client.post(f"/tasks/{task_id}/start")

    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error"]["code"] == "path_not_allowed"
    assert harness.dispatcher.starts == []


def test_blank_required_paths_are_rejected(api_factory) -> None:
    harness = api_factory([])
    rejected = harness.client.post("/tasks", json=harness.payload(source="   "))
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    "overrides",
    [
        {"timeout_seconds": 99_999},
        {"max_context_files": 101},
        {"max_context_bytes": 1_000_001},
        {"max_context_bytes": 200_000},
        {"budget": {"max_context_chars": 10_000}, "max_context_bytes": 10_001},
        {"budget": {"max_model_calls": 100_000}},
        {"budget": {"max_seconds": 99_999}},
        {"image": "bad image name"},
    ],
)
def test_task_create_request_enforces_resource_limits(api_factory, overrides) -> None:
    harness = api_factory([])

    response = harness.client.post("/tasks", json=harness.payload(**overrides))

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_request"
    assert harness.dispatcher.starts == []


def test_task_create_request_rejects_context_bytes_over_chars(api_factory) -> None:
    harness = api_factory([])

    response = harness.client.post(
        "/tasks",
        json=harness.payload(max_context_bytes=200_000),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_request"
    assert (
        "max_context_bytes must not be greater than budget.max_context_chars"
        in (response.json()["error"]["message"])
    )
    assert harness.dispatcher.starts == []


def test_request_validation_error_uses_unified_envelope_without_echoing_input(api_factory) -> None:
    harness = api_factory([])
    response = harness.client.post(
        "/tasks",
        json=harness.payload(image="do-not-echo /invalid image"),
    )

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == "invalid_request"
    assert "body.image" in body["error"]["message"]
    assert "do-not-echo" not in response.text


def test_cors_origins_enable_preflight_and_headers(api_factory, monkeypatch) -> None:
    monkeypatch.setenv("MIGRATION_AGENT_CORS_ORIGINS", "http://localhost:5173")
    harness = api_factory([])

    preflight = harness.client.options(
        "/tasks",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )

    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "authorization" in preflight.headers["access-control-allow-headers"].lower()
    for method in ("PATCH", "PUT", "DELETE"):
        mutation = harness.client.options(
            "/settings/model",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "Authorization,Content-Type",
            },
        )
        assert mutation.status_code == 200
        assert method in mutation.headers["access-control-allow-methods"]
    simple = harness.client.get(
        "/openapi.json",
        headers={"Origin": "http://localhost:5173"},
    )
    assert simple.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_rejects_wildcard_origin(monkeypatch) -> None:
    from migration_agent.api.security import cors_origins_from_env

    monkeypatch.setenv("MIGRATION_AGENT_CORS_ORIGINS", "*")
    with pytest.raises(ValueError, match="explicit origins"):
        cors_origins_from_env()


def test_non_loopback_without_token_is_rejected(monkeypatch) -> None:
    monkeypatch.delenv("MIGRATION_AGENT_API_TOKEN", raising=False)

    local = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    require_auth(local)

    remote = SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.5"))
    with pytest.raises(ApiError) as excinfo:
        require_auth(remote)
    assert excinfo.value.status_code == 403
    assert excinfo.value.code == "remote_access_disabled"


def test_proxy_or_foreign_host_requires_token(monkeypatch) -> None:
    monkeypatch.delenv("MIGRATION_AGENT_API_TOKEN", raising=False)

    proxied = SimpleNamespace(
        headers={"host": "127.0.0.1:8000", "x-forwarded-for": "203.0.113.5"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    with pytest.raises(ApiError) as excinfo:
        require_auth(proxied)
    assert excinfo.value.status_code == 403
    assert excinfo.value.code == "proxy_access_requires_token"

    foreign = SimpleNamespace(
        headers={"host": "api.example.com"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    with pytest.raises(ApiError) as excinfo:
        require_auth(foreign)
    assert excinfo.value.status_code == 403
    assert excinfo.value.code == "proxy_access_requires_token"


def test_task_request_rejects_base_url(api_factory) -> None:
    harness = api_factory([])

    response = harness.client.post(
        "/tasks",
        json=harness.payload(base_url="https://example.invalid"),
    )

    assert response.status_code == 422


def test_list_tasks_returns_latest_run_and_paginates(api_factory) -> None:
    harness = api_factory([_plan_reply(), _plan_reply(), _plan_reply()])
    first = harness.start()
    second = harness.start()
    harness.execute_start(first["run_id"])
    expected = [str(task.id) for task in harness.repository.list_tasks(limit=50, offset=0)]

    response = harness.client.get("/tasks")

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["id"] for item in body["items"]] == expected
    assert body["limit"] == 50 and body["offset"] == 0
    match = next(item for item in body["items"] if item["id"] == first["task_id"])
    assert match["latest_run"]["id"] == first["run_id"]
    assert match["latest_run"]["status"] == "awaiting_confirmation"
    assert any(item["id"] == second["task_id"] for item in body["items"])

    page = harness.client.get("/tasks", params={"limit": 1, "offset": 1})
    assert page.status_code == 200
    assert len(page.json()["items"]) == 1
    assert harness.client.get("/tasks", params={"limit": 0}).status_code == 422
    assert harness.client.get("/tasks", params={"limit": 201}).status_code == 422


def test_list_tasks_requires_token_when_configured(api_factory, monkeypatch) -> None:
    monkeypatch.setenv("MIGRATION_AGENT_API_TOKEN", "secret-token")
    harness = api_factory([])

    assert harness.client.get("/tasks").status_code == 401
    authorized = harness.client.get("/tasks", headers={"Authorization": "Bearer secret-token"})
    assert authorized.status_code == 200
    assert authorized.json()["items"] == []


def test_iso_utc_marks_naive_datetimes_as_utc() -> None:
    assert iso_utc(None) is None
    assert iso_utc(datetime(2026, 12, 16, 7, 15, 8)) == "2026-12-16T07:15:08+00:00"
    aware = datetime(2026, 12, 16, 15, 15, 8, tzinfo=timezone(timedelta(hours=8)))
    assert iso_utc(aware) == "2026-12-16T15:15:08+08:00"
    assert iso_utc(datetime(2026, 12, 16, 7, 15, 8, tzinfo=UTC)).endswith("+00:00")


def test_sqlite_timestamps_serialize_with_utc_offset(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    harness.execute_start(started["run_id"])

    task = harness.client.get(f"/tasks/{started['task_id']}").json()["task"]
    assert task["created_at"].endswith("+00:00")
    assert task["updated_at"].endswith("+00:00")

    status = harness.client.get(f"/runs/{started['run_id']}/status").json()
    assert status["run"]["created_at"].endswith("+00:00")
    assert status["run"]["started_at"].endswith("+00:00")
    assert status["events"][0]["created_at"].endswith("+00:00")


def test_budget_topup_resumes_paused_run(api_factory, monkeypatch) -> None:
    """A budget-paused run resumes from its checkpoint after a topup."""
    monkeypatch.setattr(
        service_module,
        "resolve_model_config",
        lambda repository=None: SimpleNamespace(configured=True),
    )
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start(budget={"max_model_calls": 10, "max_tokens": 100_000})
    run_id = started["run_id"]
    harness.execute_start(run_id)  # stops at plan confirmation, checkpoint saved
    harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})

    # Simulate the budget-paused state that _finalize produces on exhaustion.
    from uuid import UUID as _UUID

    from sqlalchemy import update

    from migration_agent.storage.models import Run as RunModel
    from migration_agent.storage.models import Task as TaskModel

    with harness.database.sessions.begin() as session:
        session.execute(
            update(RunModel)
            .where(RunModel.id == _UUID(run_id))
            .values(status="paused", stop_reason="budget_topup")
        )
        session.execute(
            update(TaskModel)
            .where(TaskModel.id == _UUID(started["task_id"]))
            .values(status="paused")
        )

    topup = harness.client.post(f"/runs/{run_id}/budget-topup", json={"max_tokens": 1000})
    assert topup.status_code == 202, topup.text
    assert topup.json()["enqueued"] == "resume"
    task = harness.repository.get_task(started["task_id"])
    assert task.budget["max_tokens"] == 101_000

    resumed = harness.execute_resume(run_id)
    assert resumed["status"] == "success", resumed


def test_plan_budget_exhaustion_pauses_with_topup_reason(api_factory) -> None:
    """Budget exhaustion pauses with the real reason attached to stop_reason."""
    harness = api_factory([_plan_reply()])
    started = harness.start(budget={"max_model_calls": 0})
    result = harness.execute_start(started["run_id"])

    assert result["status"] == "paused"
    run = harness.repository.get_run(started["run_id"])
    assert run.status == "paused"
    assert run.stop_reason.startswith("budget_topup")
    assert "model_call_limit" in run.stop_reason


def test_execute_budget_topup_resumes_and_runs_model_again(api_factory, monkeypatch) -> None:
    """Regression: a budget pause during execution must resume real work.

    Previously graph stored a terminal ``budget_exhausted`` checkpoint, so every
    topup re-paused instantly with zero new model calls (an endless topup loop).
    """
    monkeypatch.setattr(
        service_module,
        "resolve_model_config",
        lambda repository=None: SimpleNamespace(configured=True),
    )
    # plan(1) + first execute call(2), then the next call is over budget.
    harness = api_factory([_plan_reply(), _patch_reply(), _done_reply()])
    started = harness.start(budget={"max_model_calls": 2, "max_tokens": 100_000})
    run_id = started["run_id"]
    harness.execute_start(run_id)
    harness.client.post(f"/runs/{run_id}/confirm", json={"approved": True})

    result = harness.execute_resume(run_id)
    assert result["status"] == "paused"
    assert len(harness.model.requests) == 2
    assert "model_call_limit" in str(harness.repository.get_run(run_id).stop_reason)

    topup = harness.client.post(f"/runs/{run_id}/budget-topup", json={"max_model_calls": 5})
    assert topup.status_code == 202, topup.text
    resumed = harness.execute_resume(run_id)

    # The number of model calls must grow after the topup.
    assert len(harness.model.requests) > 2
    assert resumed["status"] == "success", resumed


def test_budget_topup_rejects_non_budget_paused_run(api_factory) -> None:
    harness = api_factory([_plan_reply()])
    started = harness.start()
    harness.execute_start(started["run_id"])  # awaiting_confirmation

    topup = harness.client.post(f"/runs/{started['run_id']}/budget-topup", json={"max_tokens": 100})
    assert topup.status_code == 409


def _budget_paused_harness(api_factory) -> tuple[ApiHarness, dict]:
    harness = api_factory([_plan_reply()])
    started = harness.start(budget={"max_model_calls": 0, "max_tokens": 100_000})
    result = harness.execute_start(started["run_id"])
    assert result["status"] == "paused"
    assert harness.repository.get_run(started["run_id"]).stop_reason.startswith("budget_topup")
    harness.dispatcher.starts.clear()
    harness.dispatcher.resumes.clear()
    return harness, started


def test_budget_topup_preflight_failure_leaves_budget_unchanged(api_factory) -> None:
    harness, started = _budget_paused_harness(api_factory)
    run = harness.repository.get_run(started["run_id"])
    snapshot = Path(run.workspace_path).parent / "artifacts" / "initial-snapshot.json"
    snapshot.unlink()
    before = dict(harness.repository.get_task(started["task_id"]).budget)

    response = harness.client.post(
        f"/runs/{started['run_id']}/budget-topup",
        json={"max_tokens": 1000},
    )

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "preflight_failed"
    assert harness.repository.get_task(started["task_id"]).budget == before
    assert harness.repository.get_run(started["run_id"]).status == "paused"
    assert harness.dispatcher.starts == [] and harness.dispatcher.resumes == []


def test_budget_topup_model_not_configured_leaves_budget_unchanged(
    api_factory, monkeypatch
) -> None:
    harness, started = _budget_paused_harness(api_factory)
    monkeypatch.setattr(harness.service, "model_configured", lambda: False)
    before = dict(harness.repository.get_task(started["task_id"]).budget)

    response = harness.client.post(
        f"/runs/{started['run_id']}/budget-topup",
        json={"max_tokens": 1000},
    )

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "model_not_configured"
    assert harness.repository.get_task(started["task_id"]).budget == before
    assert harness.repository.get_run(started["run_id"]).status == "paused"


def test_budget_topup_allowlist_rejection_leaves_budget_unchanged(
    api_factory, monkeypatch, tmp_path
) -> None:
    harness, started = _budget_paused_harness(api_factory)
    before = dict(harness.repository.get_task(started["task_id"]).budget)
    monkeypatch.setenv("MIGRATION_AGENT_ALLOWED_ROOTS", str(tmp_path / "only"))

    response = harness.client.post(
        f"/runs/{started['run_id']}/budget-topup",
        json={"max_tokens": 1000},
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "path_not_allowed"
    assert harness.repository.get_task(started["task_id"]).budget == before
    assert harness.repository.get_run(started["run_id"]).status == "paused"


def test_concurrent_budget_topups_do_not_double_increment(api_factory) -> None:
    harness, started = _budget_paused_harness(api_factory)
    app = harness.client.app
    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    results_lock = threading.Lock()

    def request_topup() -> None:
        client = TestClient(app)
        barrier.wait(timeout=5)
        response = client.post(
            f"/runs/{started['run_id']}/budget-topup",
            json={"max_tokens": 1000},
        )
        with results_lock:
            results.append((response.status_code, response.json()))
        client.close()

    threads = [threading.Thread(target=request_topup) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    statuses = sorted(code for code, _ in results)
    assert statuses == [202, 409]
    assert harness.repository.get_task(started["task_id"]).budget["max_tokens"] == 101_000
    assert harness.dispatcher.starts == [started["run_id"]]
    assert harness.dispatcher.resumes == []
