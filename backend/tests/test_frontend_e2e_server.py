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
