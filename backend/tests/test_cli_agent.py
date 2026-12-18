"""CLI dispatch tests for the database-backed Agent service."""

from __future__ import annotations

import json
from pathlib import Path

from migration_agent.agent.service import AgentService
from migration_agent.cli import main
from migration_agent.storage import RunStatus, TaskRepository, open_database
from migration_agent.storage.models import Base


def _sqlite_task(tmp_path: Path, monkeypatch):
    url = f"sqlite+pysqlite:///{(tmp_path / 'cli.db').as_posix()}"
    monkeypatch.setenv("MIGRATION_AGENT_DATABASE_URL", url)
    database = open_database(url)
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    task = repository.create_task(
        source_path="/s",
        acceptance_path="/a",
        workspace_root=str(tmp_path / "task"),
    )
    workspace = tmp_path / "task" / "repo"
    workspace.mkdir(parents=True)
    run = repository.create_run(task.id, workspace_path=str(workspace))
    repository.claim_run(run.id, worker_id="cli-test")
    repository.mark_awaiting_confirmation(
        run.id,
        plan={"summary": "cli plan"},
        usage={"model_calls": 1},
    )
    database.engine.dispose()
    return repository, task, run


def test_agent_status_reads_persisted_run(tmp_path: Path, monkeypatch, capsys):
    repository, _task, run = _sqlite_task(tmp_path, monkeypatch)

    code = main(["agent", "status", str(run.id)])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["run"]["status"] == "awaiting_confirmation"
    assert payload["run"]["plan"]["summary"] == "cli plan"
    assert any(event["type"] == "plan_ready" for event in payload["events"])


def test_agent_status_preflight_includes_summary(tmp_path: Path, monkeypatch, capsys):
    _repository, _task, run = _sqlite_task(tmp_path, monkeypatch)

    code = main(["agent", "status", str(run.id), "--preflight"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert "preflight" in payload
    assert payload["preflight"]["required_action"] == "confirm"
    assert payload["preflight"]["resumable"] is False


def test_agent_confirm_reject_does_not_need_model_key(tmp_path: Path, monkeypatch):
    repository, _task, run = _sqlite_task(tmp_path, monkeypatch)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    code = main(["agent", "confirm", str(run.id), "--reject"])

    assert code == 0
    assert repository.get_run(run.id).status == RunStatus.CANCELLED.value


def test_agent_resume_routes_paused_planning_to_start(tmp_path: Path, monkeypatch, capsys):
    _repository, _task, run = _sqlite_task(tmp_path, monkeypatch)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(AgentService, "request_resume", lambda self, run_id: {"enqueued": "start"})
    monkeypatch.setattr(
        AgentService,
        "execute_start",
        lambda self, run_id: {"status": "awaiting_confirmation", "run_id": str(run_id)},
    )

    assert main(["agent", "resume", str(run.id)]) == 3
    assert json.loads(capsys.readouterr().out)["run_id"] == str(run.id)


def test_agent_run_pauses_then_yes_confirms(tmp_path: Path, monkeypatch, capsys):
    url = f"sqlite+pysqlite:///{(tmp_path / 'run.db').as_posix()}"
    monkeypatch.setenv("MIGRATION_AGENT_DATABASE_URL", url)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    database = open_database(url)
    Base.metadata.create_all(database.engine)
    database.engine.dispose()
    source = tmp_path / "source"
    source.mkdir()
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    calls: list[tuple] = []

    def fake_start(self, config, *, model=None, validation_runner=None):
        calls.append(("start", config))
        return {
            "status": "awaiting_confirmation",
            "run_id": "run-1",
            "plan": {"summary": "cli plan"},
        }

    def fake_confirm(self, run_id, *, approved, model=None, validation_runner=None):
        calls.append(("confirm", run_id, approved))
        return {"status": "success", "run_id": run_id}

    monkeypatch.setattr(AgentService, "start", fake_start)
    monkeypatch.setattr(AgentService, "confirm", fake_confirm)

    base_args = [
        "agent",
        "run",
        str(source),
        "--acceptance",
        str(contract),
        "--target-project",
        str(target),
    ]
    assert main(base_args) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "awaiting_confirmation"
    assert main([*base_args, "--yes"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "success"
    assert calls[0][0] == "start"
    assert calls[1][0] == "start"
    assert calls[2] == ("confirm", "run-1", True)


def test_agent_run_accepts_database_model_settings_without_env_key(
    tmp_path: Path, monkeypatch, capsys
):
    url = f"sqlite+pysqlite:///{(tmp_path / 'settings.db').as_posix()}"
    monkeypatch.setenv("MIGRATION_AGENT_DATABASE_URL", url)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    database = open_database(url)
    Base.metadata.create_all(database.engine)
    TaskRepository(database.sessions).upsert_app_settings({"api_key": "sk-db-key"})
    database.engine.dispose()
    source = tmp_path / "source"
    source.mkdir()
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    target = tmp_path / "target"
    target.mkdir()
    monkeypatch.setattr(
        AgentService,
        "start",
        lambda self, config, **kwargs: {"status": "awaiting_confirmation", "run_id": "r1"},
    )

    code = main(
        [
            "agent",
            "run",
            str(source),
            "--acceptance",
            str(contract),
            "--target-project",
            str(target),
        ]
    )

    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "awaiting_confirmation"
