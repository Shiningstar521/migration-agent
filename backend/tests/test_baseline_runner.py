"""Guard experiment errors from being mistaken for migration failures."""

import importlib.util
import json
import os
import sys
from pathlib import Path


def load_runner():
    script = Path(__file__).resolve().parents[1] / "scripts/run_baselines.py"
    spec = importlib.util.spec_from_file_location("baseline_runner", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_contract_configuration_exists_and_runtime_errors_are_classified(tmp_path):
    runner = load_runner()
    contract = tmp_path / "test_behavior.py"
    contract.write_text(
        """def test_behavior():
    assert True
""",
        encoding="utf-8",
    )
    (tmp_path / "pytest.ini").write_text("[pytest]", encoding="utf-8")
    result = runner.run_contract(
        Path(sys.executable), tmp_path, contract, tmp_path, "valid", dict(os.environ)
    )
    assert result["status"] == "passed"
    assert result["tests"] == 1
    (tmp_path / "pytest.ini").unlink()
    result = runner.run_contract(
        Path(sys.executable), tmp_path, contract, tmp_path, "bad_config", dict(os.environ)
    )
    assert result["status"] == "harness_error"
    assert result["returncode"] == 4


def test_missing_environment_lock_still_leaves_an_error_report(tmp_path, monkeypatch, capsys):
    runner = load_runner()
    monkeypatch.setattr(runner, "BACKEND", tmp_path)
    monkeypatch.setattr(runner, "BENCHMARK", tmp_path / "benchmark")
    monkeypatch.setattr(runner.shutil, "which", lambda _: "uv")
    monkeypatch.setattr(sys, "argv", ["run_baselines.py", "--task", "sample"])
    assert runner.main() == 1
    reports = list((tmp_path / "artifacts/baselines").glob("*/report.json"))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    assert report["status"] == "setup_or_execution_error"
    assert "uv.lock" in report["error"]
    assert report["tasks"] == []


def test_import_failure_is_a_collection_error_not_a_failed_business_test(tmp_path):
    runner = load_runner()
    (tmp_path / "pytest.ini").write_text("[pytest]", encoding="utf-8")
    contract = tmp_path / "test_missing.py"
    contract.write_text("import missing_baseline_test_module_12345", encoding="utf-8")
    result = runner.run_contract(
        Path(sys.executable), tmp_path, contract, tmp_path, "collection", dict(os.environ)
    )
    assert result["status"] == "collection_error"
    assert result["tests"] == 0
    assert result["collection_errors"] == 1
