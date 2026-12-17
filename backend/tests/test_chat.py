"""Task chat context, service, streaming model and HTTP contract tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from migration_agent.agent import chat as chat_module
from migration_agent.agent.chat import (
    ChatBusyError,
    ChatService,
    ChatUnavailableError,
)
from migration_agent.agent.chat_context import (
    build_chat_context,
    summarize_events,
)
from migration_agent.agent.model import (
    ModelConfig,
    OpenAICompatibleChatModel,
    StreamChunk,
    TokenUsage,
)
from migration_agent.agent.service import AgentService
from migration_agent.api.app import create_app
from migration_agent.storage import TaskRepository, open_database
from migration_agent.storage.models import Base


class FakeStreamModel:
    def __init__(self, chunks=None, error: Exception | None = None) -> None:
        self.chunks = (
            chunks
            if chunks is not None
            else [
                StreamChunk(text="当前任务处于"),
                StreamChunk(text="草稿状态。"),
                StreamChunk(usage=TokenUsage(3, 4, 7)),
            ]
        )
        self.error = error
        self.calls: list[dict] = []

    def stream_chat(self, messages, *, temperature=0.3, max_tokens=1024):
        self.calls.append(
            {"messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        )
        for chunk in self.chunks:
            if self.error is not None and chunk.text == "boom":
                raise self.error
            yield chunk


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for key in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_MODEL",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_TIMEOUT",
        "DEEPSEEK_MAX_RETRIES",
        "MIGRATION_AGENT_CHAT_MODEL",
        "MIGRATION_AGENT_CHAT_MAX_TOKENS",
        "MIGRATION_AGENT_CHAT_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)
    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'chat.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    task = repository.create_task(
        source_path="/repo/demo",
        acceptance_path="/contracts/test_contract.py",
        workspace_root=str(tmp_path / "tasks"),
        target_project=str(tmp_path / "target"),
        title="Demo Task",
        description="迁移说明",
        budget={"max_model_calls": 12},
        scope_include=["pkg/**"],
        core_files=["pkg/api.py"],
    )
    run = repository.create_run(task.id, workspace_path=str(tmp_path / "tasks" / "repo"))
    repository.append_event(
        task.id,
        "run_start",
        {"reason": "worker started"},
        run_id=run.id,
    )
    try:
        yield {
            "repository": repository,
            "task": task,
            "run": run,
            "database": database,
        }
    finally:
        database.engine.dispose()


def test_chat_context_includes_snapshots_events_guide_and_trimmed_history(env) -> None:
    repo = env["repository"]
    task = repo.get_task(env["task"].id)
    run = repo.get_run(env["run"].id)
    events = repo.list_events(task_id=task.id)
    history = [
        SimpleNamespace(role="user" if i % 2 == 0 else "assistant", content=f"message-{i}")
        for i in range(30)
    ]
    messages = build_chat_context(task, run, events, history, "现在进度如何？")

    assert messages[0]["role"] == "system"
    system = messages[0]["content"]
    assert "Demo Task" in system
    assert "迁移说明" in system
    assert "pkg/api.py" in system
    assert "run_start" in system
    assert "worker started" in system
    assert "任务状态含义" in system
    assert "budget_topup" in system
    assert "原地续跑" in system
    assert "migration_agent_chat" not in system
    # history: last 20 messages kept, oldest dropped, current user always last
    history_messages = messages[1:-1]
    assert len(history_messages) == 20
    assert history_messages[0]["content"] == "message-10"
    assert history_messages[-1]["content"] == "message-29"
    assert messages[-1] == {"role": "user", "content": "现在进度如何？"}

    # character cap trims oldest history first
    huge_history = [
        SimpleNamespace(role="user", content="x" * 20_000),
        SimpleNamespace(role="assistant", content="y" * 10_000),
        SimpleNamespace(role="user", content="z" * 100),
    ]
    trimmed = build_chat_context(task, run, events, huge_history, "当前问题")
    history_after = trimmed[1:-1]
    assert [item["content"][0] for item in history_after] == ["y", "z"]

    summaries = summarize_events(
        [{"type": "t", "payload": {"status": "s" * 300}, "created_at": "now"}]
    )
    assert summaries[0]["summary"] == "s" * 200
    assert "payload" not in summaries[0]


def test_chat_service_streams_and_persists_usage(env) -> None:
    repo = env["repository"]
    repo.upsert_app_settings({"api_key": "sk-test-key", "model": "db-model"})
    model = FakeStreamModel()
    service = ChatService(repo, model_factory=lambda _config: model)

    session = service.begin(env["task"].id, " 现在进度如何？ ")
    events = list(session.iter_events())
    assert [name for name, _ in events] == ["user_message", "delta", "delta", "done"]
    assert events[0][1]["role"] == "user"
    assert events[0][1]["content"] == "现在进度如何？"
    assert events[1][1] == {"text": "当前任务处于"}
    done = events[-1][1]
    assert done["usage"] == {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}
    assert done["message"]["role"] == "assistant"
    assert done["message"]["content"] == "当前任务处于草稿状态。"
    assert done["message"]["metadata"]["usage"]["total_tokens"] == 7
    assert model.calls[0]["temperature"] == 0.3
    assert model.calls[0]["max_tokens"] == 1024
    assert any(message["role"] == "system" for message in model.calls[0]["messages"])

    messages, _ = repo.list_chat_messages(env["task"].id)
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[1].message_metadata["usage"]["total_tokens"] == 7


def test_chat_service_no_usage_returns_null_usage(env) -> None:
    repo = env["repository"]
    repo.upsert_app_settings({"api_key": "sk-test-key"})
    model = FakeStreamModel(chunks=[StreamChunk(text="hi")])
    service = ChatService(repo, model_factory=lambda _config: model)
    events = list(service.begin(env["task"].id, "hello").iter_events())
    assert events[-1][0] == "done"
    assert events[-1][1]["usage"] is None
    assert events[-1][1]["message"]["metadata"] == {"usage": {}}


def test_chat_service_unconfigured_and_busy_do_not_persist(env) -> None:
    repo = env["repository"]
    service = ChatService(repo, model_factory=lambda _config: FakeStreamModel())
    with pytest.raises(ChatUnavailableError):
        service.begin(env["task"].id, "hello")
    assert repo.list_chat_messages(env["task"].id)[0] == []

    repo.upsert_app_settings({"api_key": "sk-test-key"})
    first = service.begin(env["task"].id, "first")
    with pytest.raises(ChatBusyError):
        service.begin(env["task"].id, "second")
    messages, _ = repo.list_chat_messages(env["task"].id)
    assert [message.content for message in messages] == ["first"]
    list(first.iter_events())
    # lock released after completion
    second = service.begin(env["task"].id, "after release")
    assert second is not None


def test_chat_service_model_error_writes_partial_aborted_and_releases_lock(env) -> None:
    repo = env["repository"]
    repo.upsert_app_settings({"api_key": "sk-test-key"})
    model = FakeStreamModel(
        chunks=[StreamChunk(text="partial "), StreamChunk(text="boom")],
        error=RuntimeError("boom"),
    )
    service = ChatService(repo, model_factory=lambda _config: model)
    events = list(service.begin(env["task"].id, "question").iter_events())
    assert [name for name, _ in events] == ["user_message", "delta", "error"]
    assert events[-1][1]["code"] == "chat_error"
    messages, _ = repo.list_chat_messages(env["task"].id)
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[1].content == "partial "
    assert messages[1].message_metadata == {"aborted": True, "error": "chat_error"}

    # lock released after error
    assert service.begin(env["task"].id, "next") is not None


def test_chat_service_client_close_saves_aborted_message(env) -> None:
    repo = env["repository"]
    repo.upsert_app_settings({"api_key": "sk-test-key"})
    model = FakeStreamModel(chunks=[StreamChunk(text="part1"), StreamChunk(text="part2")])
    service = ChatService(repo, model_factory=lambda _config: model)
    generator = service.begin(env["task"].id, "question").iter_events()
    assert next(generator)[0] == "user_message"
    assert next(generator) == ("delta", {"text": "part1"})
    generator.close()
    messages, _ = repo.list_chat_messages(env["task"].id)
    assert messages[-1].role == "assistant"
    assert messages[-1].content == "part1"
    assert messages[-1].message_metadata == {"aborted": True, "error": "client_closed"}
    assert env["task"].id not in chat_module._ACTIVE_TASKS
    assert service.begin(env["task"].id, "again") is not None


def test_message_pagination_and_api_get(env) -> None:
    repo = env["repository"]
    task = env["task"]
    for index in range(65):
        repo.create_chat_message(task.id, role="user", content=f"m{index + 1}")
    page, has_more = repo.list_chat_messages(task.id)
    assert has_more is True
    assert [message.content for message in page] == [f"m{i}" for i in range(16, 66)]

    older, has_more_older = repo.list_chat_messages(task.id, before_id=page[0].id)
    assert has_more_older is False
    assert [message.content for message in older] == [f"m{i}" for i in range(1, 16)]

    service = AgentService(repo)
    client = TestClient(create_app(service=service))
    try:
        response = client.get(f"/tasks/{task.id}/messages")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["has_more"] is True
        assert body["limit"] == 50
        assert len(body["messages"]) == 50
        assert body["messages"][0]["content"] == "m16"
        assert body["messages"][-1]["content"] == "m65"
        assert body["messages"][0]["metadata"] == {}
        first_id = body["messages"][0]["id"]
        second = client.get(
            f"/tasks/{task.id}/messages", params={"before_id": first_id, "limit": 10}
        )
        assert second.status_code == 200
        body2 = second.json()
        assert [m["content"] for m in body2["messages"]] == [f"m{i}" for i in range(6, 16)]
        assert body2["has_more"] is True
        missing = client.get("/tasks/00000000-0000-0000-0000-000000000000/messages")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "task_not_found"
        invalid = client.post(f"/tasks/{task.id}/messages", json={"content": "   "})
        assert invalid.status_code == 422
    finally:
        client.close()


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    import json

    events = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        event = next(line.split(": ", 1)[1] for line in lines if line.startswith("event: "))
        data = json.loads(
            next(line.split(": ", 1)[1] for line in lines if line.startswith("data: "))
        )
        events.append((event, data))
    return events


def test_chat_api_stream_and_unconfigured_and_busy(env) -> None:
    repo = env["repository"]
    task = env["task"]
    service = AgentService(repo)
    model = FakeStreamModel()
    client = TestClient(create_app(service=service, chat_model_factory=lambda _config: model))
    try:
        unavailable = client.post(f"/tasks/{task.id}/messages", json={"content": "hi"})
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["code"] == "chat_unavailable"
        assert repo.list_chat_messages(task.id)[0] == []

        repo.upsert_app_settings({"api_key": "sk-test-key"})
        response = client.post(f"/tasks/{task.id}/messages", json={"content": "hi"})
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["x-accel-buffering"] == "no"
        events = _parse_sse(response.text)
        assert [name for name, _ in events] == ["user_message", "delta", "delta", "done"]
        messages = client.get(f"/tasks/{task.id}/messages").json()["messages"]
        assert [m["role"] for m in messages] == ["user", "assistant"]

        with chat_module._ACTIVE_LOCK:
            chat_module._ACTIVE_TASKS.add(str(task.id))
        try:
            busy = client.post(f"/tasks/{task.id}/messages", json={"content": "second"})
            assert busy.status_code == 409
            assert busy.json()["error"]["code"] == "chat_busy"
        finally:
            with chat_module._ACTIVE_LOCK:
                chat_module._ACTIVE_TASKS.discard(str(task.id))
        messages = client.get(f"/tasks/{task.id}/messages").json()["messages"]
        assert len(messages) == 2
    finally:
        client.close()


def test_stream_chat_falls_back_without_stream_options() -> None:
    calls: list[dict] = []

    class FakeStatusError(Exception):
        status_code = 400

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            if "stream_options" in kwargs:
                raise FakeStatusError("unsupported stream_options")
            return [
                SimpleNamespace(
                    choices=[SimpleNamespace(delta=SimpleNamespace(content="hello"))],
                    usage=None,
                ),
                SimpleNamespace(
                    choices=[],
                    usage=SimpleNamespace(prompt_tokens=2, completion_tokens=3, total_tokens=5),
                ),
            ]

    model = OpenAICompatibleChatModel(
        ModelConfig(api_key="sk-test", base_url="https://api.example.com", model="m")
    )
    model._client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    chunks = list(model.stream_chat([{"role": "user", "content": "hi"}], max_tokens=16))
    assert calls[0]["stream_options"] == {"include_usage": True}
    assert "stream_options" not in calls[1]
    assert calls[0]["stream"] is True
    assert calls[0]["max_tokens"] == 16
    assert chunks[0].text == "hello"
    assert chunks[1].usage == TokenUsage(2, 3, 5)


def test_chat_context_uses_most_recent_events_beyond_1000(env) -> None:
    repo = env["repository"]
    task = env["task"]
    for index in range(1005):
        repo.append_event(task.id, "note", {"message": f"m{index}"})
    recent = repo.list_recent_events(task_id=task.id, limit=30)
    assert len(recent) == 30
    assert recent[0].payload["message"] == "m975"
    assert recent[-1].payload["message"] == "m1004"

    repo.upsert_app_settings({"api_key": "sk-test-key"})
    model = FakeStreamModel()
    service = ChatService(repo, model_factory=lambda _config: model)
    list(service.begin(task.id, "问题").iter_events())
    system = model.calls[0]["messages"][0]["content"]
    assert '"summary": "m1004"' in system
    assert '"summary": "m975"' in system
    assert '"summary": "m974"' not in system


def test_chat_session_release_and_discard_without_iteration_release_lock(env) -> None:
    import gc

    repo = env["repository"]
    task = env["task"]
    repo.upsert_app_settings({"api_key": "sk-test-key"})
    service = ChatService(repo, model_factory=lambda _config: FakeStreamModel())

    session = service.begin(task.id, "first")
    assert str(task.id) in chat_module._ACTIVE_TASKS
    session.release()
    session.release()
    assert str(task.id) not in chat_module._ACTIVE_TASKS

    discarded = service.begin(task.id, "second")
    assert str(task.id) in chat_module._ACTIVE_TASKS
    del discarded
    gc.collect()
    assert str(task.id) not in chat_module._ACTIVE_TASKS

    again = service.begin(task.id, "third")
    assert again is not None
    again.release()


def test_chat_client_timeout_is_capped_by_chat_timeout(env, monkeypatch) -> None:
    repo = env["repository"]
    task = env["task"]
    repo.upsert_app_settings({"api_key": "sk-test-key", "timeout_seconds": 600})
    captured: dict[str, float] = {}

    def factory(config: ModelConfig):
        captured["timeout"] = config.timeout_seconds
        return FakeStreamModel()

    monkeypatch.setenv("MIGRATION_AGENT_CHAT_TIMEOUT", "30")
    service = ChatService(repo, model_factory=factory)
    session = service.begin(task.id, "question")
    assert captured["timeout"] == 30.0
    assert session.timeout_seconds == 30.0
    session.release()

    repo.upsert_app_settings({"timeout_seconds": 10})
    monkeypatch.setenv("MIGRATION_AGENT_CHAT_TIMEOUT", "120")
    session2 = service.begin(task.id, "question")
    assert captured["timeout"] == 10.0
    assert session2.timeout_seconds == 120.0
    session2.release()


def test_stream_chat_closes_underlying_stream() -> None:
    class FakeStream:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self):
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="a"))],
                usage=None,
            )
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="b"))],
                usage=None,
            )

        def close(self) -> None:
            self.closed = True

    streams: list[FakeStream] = []

    class FakeCompletions:
        def create(self, **kwargs):
            stream = FakeStream()
            streams.append(stream)
            return stream

    model = OpenAICompatibleChatModel(
        ModelConfig(api_key="sk-test", base_url="https://api.example.com", model="m")
    )
    model._client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    chunks = list(model.stream_chat([{"role": "user", "content": "hi"}]))
    assert [chunk.text for chunk in chunks] == ["a", "b"]
    assert streams[0].closed is True

    generator = model.stream_chat([{"role": "user", "content": "hi"}])
    assert next(generator).text == "a"
    generator.close()
    assert streams[1].closed is True
