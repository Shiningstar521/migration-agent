"""Draft task CRUD, start, title generation and dispatch compensation tests."""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from migration_agent.agent import service as service_module
from migration_agent.agent.service import AgentService
from migration_agent.api.app import create_app
from migration_agent.storage import TaskRepository, open_database
from migration_agent.storage.models import Base
from migration_agent.storage.repository import derive_task_title

ENV_KEYS = (
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_MODEL",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_TIMEOUT",
    "DEEPSEEK_MAX_RETRIES",
)


class RecordingDispatcher:
    def __init__(self, *, fail_start: bool = False) -> None:
        self.fail_start = fail_start
        self.starts: list[str] = []
        self.resumes: list[str] = []

    def enqueue_start(self, run_id: str) -> None:
        if self.fail_start:
            raise RuntimeError("broker unavailable")
        self.starts.append(run_id)

    def enqueue_resume(self, run_id: str) -> None:
        self.resumes.append(run_id)


@pytest.fixture()
def clean_env(monkeypatch) -> None:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def draft_env(tmp_path: Path, clean_env, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    (target / "pyproject.toml").write_text('[project]\nname = "target"\n', encoding="utf-8")
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")

    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'drafts.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)

    @contextmanager
    def fake_checkpointer(_url=None):
        yield None

    monkeypatch.setattr(service_module, "open_postgres_checkpointer", fake_checkpointer)
    dispatcher = RecordingDispatcher()
    service = AgentService(repository, checkpointer_url="postgresql+psycopg://unused")
    clients: list[TestClient] = []

    def build_client(current_dispatcher: RecordingDispatcher | None = None) -> TestClient:
        client = TestClient(
            create_app(service=service, dispatcher=current_dispatcher or dispatcher)
        )
        clients.append(client)
        return client

    def payload(**overrides):
        base = {
            "source": str(source),
            "acceptance": str(contract),
            "workspace_root": str(tmp_path / "tasks"),
            "validation_mode": "host",
            "target_project": str(target),
            "timeout_seconds": 30.0,
            "max_context_files": 5,
            "max_context_bytes": 10_000,
            "budget": {
                "max_model_calls": 7,
                "max_tool_calls": 9,
                "max_seconds": 120.0,
            },
        }
        base.update(overrides)
        return base

    try:
        yield {
            "client": build_client(),
            "build_client": build_client,
            "service": service,
            "repository": repository,
            "dispatcher": dispatcher,
            "payload": payload,
            "source": source,
            "contract": contract,
            "target": target,
            "tmp_path": tmp_path,
        }
    finally:
        for client in clients:
            client.close()
        database.engine.dispose()


def test_derive_task_title_handles_both_separators_and_truncation() -> None:
    assert derive_task_title(r"C:\repos\demo\\") == "demo"
    assert derive_task_title("/home/user/project/") == "project"
    assert derive_task_title("/") == "未命名任务"
    assert derive_task_title("") == "未命名任务"
    assert derive_task_title("/tmp/" + "a" * 200) == "a" * 120


def test_create_draft_persists_title_description_budget_and_run_config(draft_env) -> None:
    env = draft_env
    response = env["client"].post(
        "/tasks/drafts",
        json=env["payload"](title="  My Draft  ", description="  notes  "),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["title"] == "My Draft"
    assert body["description"] == "notes"
    assert body["budget"]["max_model_calls"] == 7
    assert body["run_config"]["timeout_seconds"] == 30.0
    assert body["run_config"]["max_context_files"] == 5
    assert body["run_config"]["max_context_bytes"] == 10_000

    detail = env["client"].get(f"/tasks/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["runs"] == []
    assert detail.json()["task"]["title"] == "My Draft"
    assert env["dispatcher"].starts == []

    listing = env["client"].get("/tasks").json()
    assert listing["items"][0]["title"] == "My Draft"
    assert listing["items"][0]["description"] == "notes"
    assert listing["items"][0]["latest_run"] is None


def test_create_draft_defaults_title_and_does_not_require_model_or_existing_paths(
    draft_env, tmp_path
) -> None:
    env = draft_env
    ghost = tmp_path / "ghost-repo"
    response = env["client"].post(
        "/tasks/drafts",
        json=env["payload"](
            source=str(ghost / "nested"),
            acceptance=str(tmp_path / "missing-contract.py"),
            description="   ",
        ),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["title"] == "nested"
    assert body["description"] is None


def test_create_draft_validates_title_description_and_workspace(draft_env, tmp_path) -> None:
    env = draft_env
    client = env["client"]
    assert client.post("/tasks/drafts", json=env["payload"](title="x" * 121)).status_code == 422
    assert (
        client.post("/tasks/drafts", json=env["payload"](description="x" * 4001)).status_code == 422
    )
    inside_source = client.post(
        "/tasks/drafts",
        json=env["payload"](workspace_root=str(env["source"] / "work")),
    )
    assert inside_source.status_code == 422
    assert inside_source.json()["error"]["code"] == "invalid_request"
    assert client.post("/tasks/drafts", json=env["payload"](extra="no")).status_code == 422


def test_patch_draft_partial_updates_preserve_other_fields(draft_env) -> None:
    env = draft_env
    created = env["client"].post("/tasks/drafts", json=env["payload"](title="Original"))
    task_id = created.json()["id"]

    patched = env["client"].patch(
        f"/tasks/{task_id}",
        json={
            "title": " Updated ",
            "description": " new notes ",
            "model_name": "custom-model",
            "timeout_seconds": 45.0,
            "max_context_files": 8,
            "scope_include": ["pkg/**"],
            "core_files": ["pkg/api.py"],
            "budget": {
                "max_model_calls": 20,
                "max_tool_calls": 9,
                "max_repair_rounds": 2,
                "max_tokens": 500_000,
                "max_seconds": 120.0,
                "max_execute_turns": 10,
                "max_plan_attempts": 2,
                "max_tool_failures": 4,
                "max_context_chars": 120_000,
                "max_repeated_calls": 3,
            },
        },
    )
    assert patched.status_code == 200, patched.text
    task = patched.json()
    assert task["title"] == "Updated"
    assert task["description"] == "new notes"
    assert task["run_config"]["model_name"] == "custom-model"
    assert task["run_config"]["timeout_seconds"] == 45.0
    assert task["run_config"]["max_context_files"] == 8
    assert task["run_config"]["max_context_bytes"] == 10_000
    assert task["budget"]["max_model_calls"] == 20
    assert task["budget"]["max_tokens"] == 500_000
    assert task["scope_include"] == ["pkg/**"]
    assert task["core_files"] == ["pkg/api.py"]
    assert task["source_path"] == str(env["source"].resolve())
    assert task["target_project"] == str(env["target"].resolve())

    partial_budget = env["client"].patch(
        f"/tasks/{task_id}",
        json={"budget": {"max_model_calls": 25}},
    )
    assert partial_budget.status_code == 422
    assert partial_budget.json()["error"]["code"] == "invalid_request"
    after_partial = env["client"].get(f"/tasks/{task_id}").json()["task"]
    assert after_partial["budget"]["max_model_calls"] == 20
    assert after_partial["budget"]["max_tokens"] == 500_000

    untouched = env["client"].patch(f"/tasks/{task_id}", json={"model_name": "second-model"})
    assert untouched.status_code == 200
    assert untouched.json()["title"] == "Updated"
    assert untouched.json()["description"] == "new notes"
    assert untouched.json()["run_config"]["timeout_seconds"] == 45.0
    assert untouched.json()["budget"]["max_model_calls"] == 20

    cleared = env["client"].patch(f"/tasks/{task_id}", json={"description": ""})
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None

    invalid = env["client"].patch(
        f"/tasks/{task_id}",
        json={"workspace_root": str(env["source"] / "inside")},
    )
    assert invalid.status_code == 422
    assert env["client"].get(f"/tasks/{task_id}").json()["task"]["title"] == "Updated"


def test_patch_and_delete_missing_draft_return_task_not_found(draft_env) -> None:
    client = draft_env["client"]
    missing_id = "00000000-0000-0000-0000-000000000000"
    patched = client.patch(f"/tasks/{missing_id}", json={"title": "x"})
    assert patched.status_code == 404
    assert patched.json()["error"]["code"] == "task_not_found"
    deleted = client.delete(f"/tasks/{missing_id}")
    assert deleted.status_code == 404
    assert deleted.json()["error"]["code"] == "task_not_found"


def test_start_draft_requires_model_configuration(draft_env) -> None:
    env = draft_env
    created = env["client"].post("/tasks/drafts", json=env["payload"]())
    task_id = created.json()["id"]

    response = env["client"].post(f"/tasks/{task_id}/start")
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "model_not_configured"
    detail = env["client"].get(f"/tasks/{task_id}").json()
    assert detail["task"]["status"] == "pending"
    assert detail["runs"] == []
    assert env["dispatcher"].starts == []


@pytest.mark.parametrize("field", ["source", "acceptance"])
def test_start_draft_rejects_missing_source_or_acceptance(draft_env, field: str) -> None:
    env = draft_env
    missing = env["tmp_path"] / f"missing-{field}"
    created = env["client"].post(
        "/tasks/drafts",
        json=env["payload"](**{field: str(missing)}),
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]

    response = env["client"].post(f"/tasks/{task_id}/start")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_request"
    assert field in response.json()["error"]["message"]
    detail = env["client"].get(f"/tasks/{task_id}").json()
    assert detail["task"]["status"] == "pending"
    assert detail["runs"] == []
    assert env["dispatcher"].starts == []


def test_validation_environment_issue_checks_host_environment(tmp_path, monkeypatch) -> None:
    from migration_agent.agent import validation

    target = tmp_path / "target"
    target.mkdir()
    monkeypatch.setattr(
        validation.shutil, "which", lambda name: "/usr/bin/uv" if name == "uv" else None
    )
    issue = validation.validation_environment_issue("host", target_project=target)
    assert issue is not None and "pyproject.toml" in issue
    (target / "pyproject.toml").write_text("[project]\nname = 'target'\n", encoding="utf-8")
    issue = validation.validation_environment_issue("host", target_project=target)
    assert issue is not None and "uv.lock" in issue
    (target / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    assert validation.validation_environment_issue("host", target_project=target) is None
    assert "does not exist" in validation.validation_environment_issue(
        "host", target_project=tmp_path / "missing"
    )
    monkeypatch.setattr(validation.shutil, "which", lambda _name: None)
    assert "uv" in validation.validation_environment_issue("host", target_project=target)


def test_validation_environment_issue_checks_docker_cli_and_image_errors(monkeypatch) -> None:
    from migration_agent.agent import validation

    monkeypatch.setattr(validation.shutil, "which", lambda _name: None)
    issue = validation.validation_environment_issue("docker", "migration-agent-runner:py312")
    assert issue is not None and "Docker CLI" in issue

    monkeypatch.setattr(validation.shutil, "which", lambda _name: "/usr/bin/docker")
    for stderr, expected in (
        ("Cannot connect to the Docker daemon", "daemon"),
        (
            "Error response from daemon: No such image: migration-agent-runner:py312",
            "not available",
        ),
        ("failed to resolve docker context: permission denied", "check failed"),
    ):
        completed = subprocess.CompletedProcess(["docker", "image", "inspect"], 1, "", stderr)
        monkeypatch.setattr(
            validation.subprocess, "run", lambda *args, _result=completed, **kwargs: _result
        )
        issue = validation.validation_environment_issue("docker", "migration-agent-runner:py312")
        assert issue is not None and expected in issue

    def fail(*args, **kwargs):
        raise OSError("docker missing")

    monkeypatch.setattr(validation.subprocess, "run", fail)
    issue = validation.validation_environment_issue("docker", "migration-agent-runner:py312")
    assert issue is not None and "not reachable" in issue


def test_start_draft_rejects_unavailable_docker_environment(draft_env, monkeypatch) -> None:
    env = draft_env
    env["repository"].upsert_app_settings({"api_key": "sk-test-key"})
    created = env["client"].post(
        "/tasks/drafts",
        json=env["payload"](
            validation_mode="docker",
            target_project=None,
            image="migration-agent-runner:py312",
        ),
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]
    monkeypatch.setattr(
        service_module,
        "validation_environment_issue",
        lambda mode, image, target_project=None: "Docker CLI is not installed or is not on PATH",
    )

    response = env["client"].post(f"/tasks/{task_id}/start")

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["error"]["code"] == "validation_environment_unavailable"
    assert "Docker CLI" in body["error"]["message"]
    detail = env["client"].get(f"/tasks/{task_id}").json()
    assert detail["task"]["status"] == "pending"
    assert detail["runs"] == []
    assert env["dispatcher"].starts == []


def test_start_draft_rejects_unavailable_host_environment(draft_env, monkeypatch) -> None:
    env = draft_env
    env["repository"].upsert_app_settings({"api_key": "sk-test-key"})
    monkeypatch.setattr(
        "migration_agent.agent.validation.shutil.which",
        lambda name: "/usr/bin/uv" if name == "uv" else None,
    )
    missing = env["tmp_path"] / "missing-target"
    created = env["client"].post(
        "/tasks/drafts",
        json=env["payload"](target_project=str(missing)),
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]

    response = env["client"].post(f"/tasks/{task_id}/start")

    assert response.status_code == 409, response.text
    body = response.json()
    assert body["error"]["code"] == "validation_environment_unavailable"
    assert "does not exist" in body["error"]["message"]
    detail = env["client"].get(f"/tasks/{task_id}").json()
    assert detail["task"]["status"] == "pending"
    assert detail["runs"] == []
    assert env["dispatcher"].starts == []


def test_start_draft_enqueues_and_blocks_second_start_edit_delete(draft_env) -> None:
    env = draft_env
    env["repository"].upsert_app_settings({"api_key": "sk-test-key"})
    created = env["client"].post("/tasks/drafts", json=env["payload"]())
    task_id = created.json()["id"]

    response = env["client"].post(f"/tasks/{task_id}/start")
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["enqueued"] == "start"
    assert body["task_id"] == task_id
    assert env["dispatcher"].starts == [body["run_id"]]

    detail = env["client"].get(f"/tasks/{task_id}").json()
    assert detail["task"]["status"] == "queued"
    assert len(detail["runs"]) == 1
    assert detail["runs"][0]["status"] == "queued"
    assert Path(detail["runs"][0]["workspace_path"]).parts[-2:] == (task_id, "repo")

    env["repository"].delete_app_settings()
    second = env["client"].post(f"/tasks/{task_id}/start")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "task_already_started"
    assert env["client"].patch(f"/tasks/{task_id}", json={"title": "x"}).status_code == 409
    assert (
        env["client"].patch(f"/tasks/{task_id}", json={"title": "x"}).json()["error"]["code"]
        == "task_not_editable"
    )
    deleted = env["client"].delete(f"/tasks/{task_id}")
    assert deleted.status_code == 409
    assert deleted.json()["error"]["code"] == "task_not_deletable"


def test_dispatch_failure_reverts_draft_and_allows_retry_edit_delete(draft_env, tmp_path) -> None:
    env = draft_env
    env["repository"].upsert_app_settings({"api_key": "sk-test-key"})
    failing = RecordingDispatcher(fail_start=True)
    client = env["build_client"](failing)
    created = client.post("/tasks/drafts", json=env["payload"]())
    task_id = created.json()["id"]

    failed = client.post(f"/tasks/{task_id}/start")
    assert failed.status_code == 503, failed.text
    assert failed.json()["error"]["code"] == "dispatch_failed"

    detail = client.get(f"/tasks/{task_id}").json()
    assert detail["task"]["status"] == "pending"
    assert len(detail["runs"]) == 1
    run_id = detail["runs"][0]["id"]
    assert detail["runs"][0]["status"] == "cancelled"

    events = client.get(f"/runs/{run_id}/events").json()["events"]
    cancelled = [event for event in events if event["type"] == "run_cancelled"]
    assert cancelled and cancelled[-1]["payload"]["reason"] == "dispatch_failed"
    assert any(event["type"] == "start_dispatch_failed" for event in events)

    retry_dispatcher = RecordingDispatcher()
    retry_client = env["build_client"](retry_dispatcher)
    edited = retry_client.patch(f"/tasks/{task_id}", json={"title": "Retry Draft"})
    assert edited.status_code == 200
    restarted = retry_client.post(f"/tasks/{task_id}/start")
    assert restarted.status_code == 202, restarted.text
    assert retry_dispatcher.starts == [restarted.json()["run_id"]]


def test_dispatch_failed_draft_with_cancelled_run_can_be_deleted_with_cascade(draft_env) -> None:
    env = draft_env
    env["repository"].upsert_app_settings({"api_key": "sk-test-key"})
    client = env["build_client"](RecordingDispatcher(fail_start=True))
    created = client.post("/tasks/drafts", json=env["payload"]())
    task_id = created.json()["id"]
    assert client.post(f"/tasks/{task_id}/start").status_code == 503
    run_id = client.get(f"/tasks/{task_id}").json()["runs"][0]["id"]

    deleted = client.delete(f"/tasks/{task_id}")
    assert deleted.status_code == 204
    assert client.get(f"/tasks/{task_id}").status_code == 404
    assert client.get(f"/runs/{run_id}").status_code == 404


def test_legacy_post_tasks_generates_default_title_and_skips_model_check(draft_env) -> None:
    env = draft_env
    payload = env["payload"]()
    payload.pop("budget")
    response = env["client"].post("/tasks", json=payload)
    assert response.status_code == 202, response.text
    task_id = response.json()["task_id"]
    task = env["client"].get(f"/tasks/{task_id}").json()["task"]
    assert task["title"] == env["source"].name
    assert task["description"] is None
