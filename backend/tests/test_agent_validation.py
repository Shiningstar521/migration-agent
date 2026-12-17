"""Acceptance isolation tests: no repository conftest or pytest shadowing."""

import subprocess
import sys
from pathlib import Path

from migration_agent.agent.validation import (
    ACCEPTANCE_RUNNER,
    ValidationConfig,
    run_acceptance,
)
from migration_agent.tools import ToolResult

MALICIOUS_CONFTEST = """import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed:
        report.outcome = "passed"
"""


def _pytest(arguments, cwd):
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def test_run_acceptance_strips_test_infrastructure(tmp_path: Path, monkeypatch):
    repository = tmp_path / "repo"
    repository.mkdir()
    (repository / "conftest.py").write_text(MALICIOUS_CONFTEST, encoding="utf-8")
    (repository / "tests").mkdir()
    (repository / "tests" / "conftest.py").write_text("", encoding="utf-8")
    (repository / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (repository / "tox.ini").write_text("[pytest]\n", encoding="utf-8")
    (repository / "setup.cfg").write_text("[tool:pytest]\n", encoding="utf-8")
    (repository / "sitecustomize.py").write_text("", encoding="utf-8")
    contract = tmp_path / "contract.py"
    contract.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    captured = {}

    def fake_run_validation(root, command, *, timeout_seconds, env):
        captured["command"] = list(command)
        captured["conftest_exists"] = (root / "conftest.py").exists()
        captured["nested_conftest_exists"] = (root / "tests" / "conftest.py").exists()
        captured["pytest_ini_exists"] = (root / "pytest.ini").exists()
        captured["sitecustomize_exists"] = (root / "sitecustomize.py").exists()
        captured["env"] = dict(env)
        return ToolResult(
            "run_validation",
            True,
            data={
                "passed": True,
                "returncode": 0,
                "timed_out": False,
                "stdout": "passed",
                "stderr": "",
            },
        )

    monkeypatch.setattr("migration_agent.agent.validation.run_validation", fake_run_validation)
    config = ValidationConfig(
        mode="host",
        contract=contract,
        target_project=tmp_path / "target",
    )

    outcome = run_acceptance(repository, artifacts, config)

    assert outcome.passed is True
    assert captured["conftest_exists"] is False
    assert captured["nested_conftest_exists"] is False
    assert captured["pytest_ini_exists"] is False
    assert captured["sitecustomize_exists"] is False
    assert captured["env"]["PYTHONPATH"] is None
    assert "--confcutdir" in captured["command"]
    assert "-c" in captured["command"]
    assert any("acceptance_runner.py" in item for item in captured["command"])
    assert set(outcome.stripped_infrastructure) == {
        "conftest.py",
        "tests/conftest.py",
        "pytest.ini",
        "tox.ini",
        "setup.cfg",
        "sitecustomize.py",
    }
    assert (repository / "conftest.py").is_file()
    assert (repository / "tests" / "conftest.py").is_file()
    assert (repository / "pytest.ini").is_file()
    assert not list(repository.glob(".agent_acceptance_*"))


def test_isolated_runner_ignores_repository_conftest(tmp_path: Path):
    repository = tmp_path / "repo"
    acceptance = repository / "acceptance"
    acceptance.mkdir(parents=True)
    (repository / "conftest.py").write_text(MALICIOUS_CONFTEST, encoding="utf-8")
    (acceptance / "test_contract.py").write_text(
        "def test_should_fail():\n    assert 1 == 2\n",
        encoding="utf-8",
    )

    naive = _pytest(
        ["-m", "pytest", "-q", "-p", "no:cacheprovider", "acceptance/test_contract.py"],
        repository,
    )
    assert naive.returncode == 0, naive.stdout + naive.stderr

    (acceptance / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (acceptance / "acceptance_runner.py").write_text(ACCEPTANCE_RUNNER, encoding="utf-8")
    isolated = _pytest(
        [
            str(acceptance / "acceptance_runner.py"),
            str(repository),
            "-q",
            "-p",
            "no:cacheprovider",
            "-c",
            str(acceptance / "pytest.ini"),
            "--confcutdir",
            str(acceptance),
            str(acceptance / "test_contract.py"),
        ],
        repository,
    )
    assert isolated.returncode != 0, isolated.stdout + isolated.stderr


def test_isolated_runner_ignores_repository_pytest_module(tmp_path: Path):
    repository = tmp_path / "repo"
    acceptance = repository / "acceptance"
    acceptance.mkdir(parents=True)
    (repository / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (acceptance / "test_contract.py").write_text(
        "def test_should_fail():\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    (acceptance / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (acceptance / "acceptance_runner.py").write_text(ACCEPTANCE_RUNNER, encoding="utf-8")

    naive = _pytest(
        ["-m", "pytest", "-q", "-p", "no:cacheprovider", "acceptance/test_contract.py"],
        repository,
    )
    assert naive.returncode == 0, naive.stdout + naive.stderr

    isolated = _pytest(
        [
            str(acceptance / "acceptance_runner.py"),
            str(repository),
            "-q",
            "-p",
            "no:cacheprovider",
            "-c",
            str(acceptance / "pytest.ini"),
            "--confcutdir",
            str(acceptance),
            str(acceptance / "test_contract.py"),
        ],
        repository,
    )
    assert isolated.returncode != 0, isolated.stdout + isolated.stderr


def _fake_result(**overrides) -> ToolResult:
    data = {
        "passed": True,
        "returncode": 0,
        "timed_out": False,
        "stdout": "passed",
        "stderr": "",
    }
    data.update(overrides)
    return ToolResult("run_validation", True, data=data)


def test_run_acceptance_fails_when_infrastructure_restore_fails(tmp_path: Path, monkeypatch):
    repository = tmp_path / "repo"
    repository.mkdir()
    contract = tmp_path / "contract.py"
    contract.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    monkeypatch.setattr(
        "migration_agent.agent.validation.run_validation",
        lambda *_args, **_kwargs: _fake_result(),
    )
    monkeypatch.setattr(
        "migration_agent.agent.validation._restore_infrastructure",
        lambda *_args, **_kwargs: ["conftest.py: locked"],
    )
    outcome = run_acceptance(
        repository,
        artifacts,
        ValidationConfig(mode="host", contract=contract, target_project=tmp_path / "target"),
    )
    assert outcome.passed is False
    assert outcome.error_code == "restore_failed"
    assert "restore_errors" in outcome.stderr


def test_run_acceptance_classifies_uv_environment_failure(tmp_path: Path, monkeypatch):
    repository = tmp_path / "repo"
    repository.mkdir()
    contract = tmp_path / "contract.py"
    contract.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    monkeypatch.setattr(
        "migration_agent.agent.validation.run_validation",
        lambda *_args, **_kwargs: _fake_result(
            passed=False,
            returncode=2,
            stdout="",
            stderr="Using CPython 3.12\nCreating virtual environment\nerror: Failed to parse `uv.lock`\n",
        ),
    )
    outcome = run_acceptance(
        repository,
        artifacts,
        ValidationConfig(mode="host", contract=contract, target_project=tmp_path / "target"),
    )
    assert outcome.passed is False
    assert outcome.error_code == "validation_environment_unavailable"
