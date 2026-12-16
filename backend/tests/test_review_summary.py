"""Review summary endpoint and shared diff-stat fixture tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from migration_agent.agent.diff_stats import parse_diff_stats
from migration_agent.agent.service import AgentService
from migration_agent.api.app import create_app
from migration_agent.storage import TaskRepository, open_database
from migration_agent.storage.models import Base

FIXTURE = Path(__file__).parent / "fixtures" / "diff_stats_cases.json"


def test_diff_stats_matches_shared_fixture() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert len(data["cases"]) == 7
    for case in data["cases"]:
        assert parse_diff_stats(case["diff"]) == case["expected"], case["name"]


def _setup(tmp_path: Path):
    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'review.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    repository = TaskRepository(database.sessions)
    task = repository.create_task(
        source_path="/repo/source",
        acceptance_path="/repo/contract.py",
        workspace_root=str(tmp_path / "tasks"),
        target_project=str(tmp_path / "target"),
    )
    run = repository.create_run(task.id, workspace_path=str(tmp_path / "tasks" / "repo"))
    repository.claim_run(run.id, worker_id="worker", lease_seconds=60.0)
    repository.finish_run(
        run.id,
        "succeeded",
        stop_reason="validation_passed",
        usage={"model_calls": 3, "total_tokens": 120},
        source_unchanged=True,
        worker_id="worker",
    )
    return database, repository, task, run


def test_review_summary_returns_stats_validation_usage_and_artifacts(tmp_path: Path) -> None:
    database, repository, task, run = _setup(tmp_path)
    artifacts_dir = tmp_path / "tasks" / "artifacts"
    artifacts_dir.mkdir(parents=True)
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    diff_text = fixture["cases"][0]["diff"] + fixture["cases"][4]["diff"]
    diff_file = artifacts_dir / "agent.diff"
    diff_file.write_text(diff_text, encoding="utf-8")
    result_file = artifacts_dir / "agent-result.json"
    result_file.write_text(
        json.dumps({"validation": {"passed": True, "return_code": 0}, "status": "success"}),
        encoding="utf-8",
    )
    repository.record_artifact(
        run.id,
        kind="diff",
        relative_path="artifacts/agent.diff",
        sha256=hashlib.sha256(diff_text.encode()).hexdigest(),
        byte_count=diff_file.stat().st_size,
    )
    repository.record_artifact(
        run.id,
        kind="result",
        relative_path="artifacts/agent-result.json",
        sha256=hashlib.sha256(result_file.read_bytes()).hexdigest(),
        byte_count=result_file.stat().st_size,
    )
    service = AgentService(repository)
    client = TestClient(create_app(service=service))
    try:
        response = client.get(f"/runs/{run.id}/review")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["run_id"] == str(run.id)
        assert body["task_id"] == str(task.id)
        assert body["status"] == "succeeded"
        assert body["stop_reason"] == "validation_passed"
        assert body["source_unchanged"] is True
        assert body["changed_files"] == [
            {"path": "sample_app/models.py", "additions": 2, "deletions": 1},
            {"path": "assets/logo.png", "additions": 0, "deletions": 0},
        ]
        assert body["total_additions"] == 2
        assert body["total_deletions"] == 1
        assert body["validation"] == {"passed": True, "return_code": 0}
        assert body["usage"] == {"model_calls": 3, "total_tokens": 120}
        assert {item["kind"] for item in body["artifacts"]} == {"diff", "result"}
        assert "diff" not in body
    finally:
        client.close()
        database.engine.dispose()


def test_review_summary_tolerates_missing_artifacts(tmp_path: Path) -> None:
    database, repository, _task, run = _setup(tmp_path)
    service = AgentService(repository)
    client = TestClient(create_app(service=service))
    try:
        response = client.get(f"/runs/{run.id}/review")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["changed_files"] == []
        assert body["total_additions"] == 0
        assert body["total_deletions"] == 0
        assert body["validation"] is None
        missing = client.get("/runs/00000000-0000-0000-0000-000000000000/review")
        assert missing.status_code == 404
    finally:
        client.close()
        database.engine.dispose()


def test_review_summary_keeps_path_escape_error(tmp_path: Path) -> None:
    database, repository, _task, run = _setup(tmp_path)
    outside = tmp_path / "escape.txt"
    outside.write_text("+bad\n", encoding="utf-8")
    repository.record_artifact(
        run.id,
        kind="diff",
        relative_path="../escape.txt",
        sha256="0" * 64,
        byte_count=1,
    )
    service = AgentService(repository)
    client = TestClient(create_app(service=service))
    try:
        response = client.get(f"/runs/{run.id}/review")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "artifact_path_escape"
    finally:
        client.close()
        database.engine.dispose()
