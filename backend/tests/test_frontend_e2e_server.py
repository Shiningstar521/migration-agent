import importlib.util
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient


def load_script():
    script = Path(__file__).resolve().parents[1] / "scripts/frontend_e2e_server.py"
    spec = importlib.util.spec_from_file_location("frontend_e2e_server", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_e2e_dispatcher_moves_start_to_awaiting_confirmation(tmp_path: Path) -> None:
    script = load_script()
    context = script.build_e2e_context(tmp_path / "e2e")
    client = TestClient(context.app)
    try:
        payload = script.task_payload(context.work_dir)
        response = client.post("/tasks", json=payload)
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if context.repository.get_run(run_id).status == "awaiting_confirmation":
                break
            time.sleep(0.05)
        assert context.repository.get_run(run_id).status == "awaiting_confirmation"
        assert context.repository.get_run(run_id).plan["summary"]
    finally:
        client.close()
        context.close()


def test_create_run_state_builds_queued_and_interrupted_runs(tmp_path: Path) -> None:
    script = load_script()
    work_dir = tmp_path / "state"
    queued = script.create_run_state(work_dir, "queued")
    interrupted = script.create_run_state(work_dir, "interrupted")
    assert queued["task_id"] != interrupted["task_id"]
    database = script.open_state_database(work_dir)
    try:
        repository = script.task_repository(database)
        assert repository.get_run(queued["run_id"]).status == "queued"
        assert repository.get_run(interrupted["run_id"]).status == "interrupted"
    finally:
        database.engine.dispose()


def test_e2e_server_model_settings_chat_and_extra_states(tmp_path: Path) -> None:
    script = load_script()
    context = script.build_e2e_context(tmp_path / "e2e-more")
    client = TestClient(context.app)
    try:
        settings = client.get("/settings/model")
        assert settings.status_code == 200
        assert settings.json()["configured"] is False
        assert settings.json()["source"] == "none"

        bad = client.post("/settings/model/test", json={"api_key": "sk-bad"})
        assert bad.status_code == 400
        assert bad.json()["error"]["detail"] == {"reason": "invalid_key"}

        saved = client.put(
            "/settings/model",
            json={"api_key": "sk-test-key", "model": "scripted-chat"},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["source"] == "settings"
        tested = client.post("/settings/model/test", json={})
        assert tested.status_code == 200, tested.text
        assert tested.json()["ok"] is True

        payload = script.task_payload(context.work_dir)
        created = client.post("/tasks/drafts", json=payload)
        assert created.status_code == 201, created.text
        task_id = created.json()["id"]
        chat = client.post(f"/tasks/{task_id}/messages", json={"content": "怎么用？"})
        assert chat.status_code == 200, chat.text
        assert "event: user_message" in chat.text
        assert "event: delta" in chat.text
        assert "event: done" in chat.text
        messages = client.get(f"/tasks/{task_id}/messages").json()["messages"]
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert "使用流程" in messages[1]["content"]

        cleared = client.delete("/settings/model")
        assert cleared.status_code == 204
        assert client.get("/settings/model").json()["configured"] is False
    finally:
        client.close()
        context.close()

    work_dir = tmp_path / "states"
    paused = script.create_run_state(work_dir, "paused")
    budget = script.create_run_state(work_dir, "budget_exhausted")
    database = script.open_state_database(work_dir)
    try:
        repository = script.task_repository(database)
        paused_run = repository.get_run(paused["run_id"])
        assert paused_run.status == "paused"
        assert paused_run.stop_reason == "paused"
        assert repository.get_task(paused["task_id"]).status == "paused"
        budget_run = repository.get_run(budget["run_id"])
        assert budget_run.status == "failed"
        assert budget_run.error_code == "budget_exhausted"
        assert budget_run.stop_reason == "model_call_limit"
    finally:
        database.engine.dispose()
