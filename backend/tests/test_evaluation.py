"""Tests for the Stage 8 evaluation driver's parsing and reporting helpers."""

import importlib.util
import json
import os
import sys
from dataclasses import replace
from pathlib import Path


def load_evaluator():
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_evaluation.py"
    spec = importlib.util.spec_from_file_location("evaluation_driver", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_task_registry_has_contracts_for_every_task():
    evaluator = load_evaluator()
    assert set(evaluator.TASKS) == {"sample", "ledger", "catalog", "pagination", "fastapi_utils"}
    for name, task in evaluator.TASKS.items():
        contract = evaluator.BENCHMARK / "acceptance" / task.contract_name
        assert contract.is_file(), name
        if task.source is not None:
            assert task.source.is_dir(), name
        if task.reference_patch is not None:
            assert task.reference_patch.is_file(), name


def test_agent_no_repair_changes_only_the_post_acceptance_repair_limit(tmp_path, monkeypatch):
    evaluator = load_evaluator()
    task = evaluator.TASKS["sample"]
    configs = []

    def capture_run(config):
        configs.append(config)
        return {
            "status": "validation_failed",
            "stop_reason": "max_repair_rounds",
            "source_unchanged": True,
            "validation": {"passed": False, "returncode": 1},
        }

    monkeypatch.setattr(evaluator, "run_agent_flow", capture_run)
    contract = evaluator.BENCHMARK / "acceptance" / task.contract_name
    for method in ("agent", "agent_no_repair"):
        result = evaluator.run_agent(
            task, task.source, contract, tmp_path, 60.0, "deepseek-flash", method=method
        )
        assert result["method"] == method
        assert result["contract"]["returncode"] == 1
        assert result["passed"] is False

    full, no_repair = configs
    assert full.budget.max_repair_rounds > 0
    assert no_repair == replace(full, budget=replace(full.budget, max_repair_rounds=0))


def test_one_shot_output_parser_accepts_fenced_json_and_direct_mapping():
    evaluator = load_evaluator()
    fenced = '```json\n{"files": {"a.py": "x = 1\\n"}, "summary": "ok"}\n```'
    files, error = evaluator._extract_one_shot_files(fenced)
    assert error is None
    assert files == {"a.py": "x = 1\n"}
    direct = json.dumps({"a.py": "x = 2\n"})
    files, error = evaluator._extract_one_shot_files(direct)
    assert error is None
    assert files == {"a.py": "x = 2\n"}


def test_one_shot_output_parser_reports_invalid_outputs():
    evaluator = load_evaluator()
    assert evaluator._extract_one_shot_files(None)[1] == "empty_response"
    assert evaluator._extract_one_shot_files("not json")[1] == "invalid_json"
    assert evaluator._extract_one_shot_files("[]")[1] == "json_root_not_object"
    files, error = evaluator._extract_one_shot_files('{"files": {"a.py": 1}}')
    assert files is None
    assert error == "invalid_file_mapping"


def test_one_shot_apply_rejects_escape_unknown_and_out_of_scope(tmp_path):
    evaluator = load_evaluator()
    package = tmp_path / "sample_app"
    package.mkdir()
    target = package / "models.py"
    target.write_text("old\n", encoding="utf-8")
    task = evaluator.TASKS["sample"]
    changed, error = evaluator._apply_one_shot_files(
        tmp_path, task, {"sample_app/models.py": "new\n"}
    )
    assert error is None
    assert changed == ["sample_app/models.py"]
    assert target.read_text(encoding="utf-8") == "new\n"
    (tmp_path / "other.py").write_text("root\n", encoding="utf-8")
    for bad_path in ("../escape.py", "missing.py", "other.py"):
        _, error = evaluator._apply_one_shot_files(tmp_path, task, {bad_path: "x"})
        assert error is not None
    _, error = evaluator._apply_one_shot_files(tmp_path, task, {"other.py": "x"})
    assert error == "out_of_scope_path:other.py"


def test_failure_classification_and_aggregation():
    evaluator = load_evaluator()
    assert evaluator.contract_failure_category("collection_error") == "syntax_or_import_error"
    assert evaluator.contract_failure_category("verification_failed") == "behavior_failure"
    assert (
        evaluator.classify_agent_result("budget_exhausted", "token_limit", False)
        == "budget_exhausted:token_limit"
    )
    assert evaluator.classify_agent_result("success", "validation_passed", True) == "pass"
    cost = evaluator.cost_estimate(1_000_000, 500_000)
    assert cost == {"off_peak_cny": 3.0, "peak_cny": 6.0}
    base = {
        "task": "sample",
        "method": "agent",
        "elapsed_seconds": 2.0,
        "passed": True,
        "failure_category": "pass",
        "model_calls": 3,
        "tool_calls": 1,
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
        "estimated_cost_cny": evaluator.cost_estimate(100, 50),
    }
    summary = evaluator.summarize_runs([base])
    group = summary["by_task_method"]["sample"]["agent"]
    assert group["runs"] == 1
    assert group["pass_rate"] == 1.0
    assert group["manual_takeover_rate"] == 0.0
    assert summary["overall_by_method"]["agent"]["passed"] == 1


def test_run_contract_isolates_candidate_infrastructure_and_env(tmp_path: Path):
    evaluator = load_evaluator()
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    marker = tmp_path / "sitecustomize-ran.txt"
    (candidate / "sitecustomize.py").write_text(
        f"open({str(marker)!r}, 'w', encoding='utf-8').write('ran')\n", encoding="utf-8"
    )
    (candidate / "conftest.py").write_text(
        "raise RuntimeError('conftest loaded')\n", encoding="utf-8"
    )
    (candidate / "pytest.py").write_text(
        "raise RuntimeError('pytest shadowed')\n", encoding="utf-8"
    )
    contract = tmp_path / "test_contract.py"
    contract.write_text(
        "import os\n"
        "def test_environment_and_imports():\n"
        "    assert 'DEEPSEEK_API_KEY' not in os.environ\n"
        "    assert 'MIGRATION_AGENT_DATABASE_URL' not in os.environ\n"
        "    assert 'CUSTOM_TOKEN' not in os.environ\n"
        "    assert os.environ.get('SAFE_FLAG') == '1'\n",
        encoding="utf-8",
    )
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    env = dict(os.environ)
    env.update(
        {
            "DEEPSEEK_API_KEY": "secret",
            "MIGRATION_AGENT_DATABASE_URL": "postgresql://secret",
            "CUSTOM_TOKEN": "secret",
            "SAFE_FLAG": "1",
        }
    )

    result = evaluator.run_contract(Path(sys.executable), candidate, contract, attempt, 60.0, env)

    assert result["status"] == "passed", result
    assert result["tests"] == 1
    assert result["failures"] == 0
    assert not marker.exists()
    assert (candidate / "sitecustomize.py").is_file()
    assert (candidate / "conftest.py").is_file()
    assert set(result["stripped_infrastructure"]) == {"conftest.py", "sitecustomize.py"}


def test_run_contract_marks_missing_interpreter_as_harness_error(tmp_path: Path):
    evaluator = load_evaluator()
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    attempt = tmp_path / "attempt"
    attempt.mkdir()

    result = evaluator.run_contract(
        tmp_path / "missing-python", candidate, contract, attempt, 10.0, dict(os.environ)
    )

    assert result["status"] == "harness_error"
    assert result["returncode"] is None


def test_run_contract_marks_corrupt_junit_as_harness_error(tmp_path: Path, monkeypatch):
    evaluator = load_evaluator()
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    attempt = tmp_path / "attempt"
    attempt.mkdir()

    def fake_execute(command, cwd, log, env, timeout=300.0):
        junit_arg = next(item for item in command if item.startswith("--junitxml="))
        Path(junit_arg.split("=", 1)[1]).write_text("<corrupt", encoding="utf-8")
        return {
            "command": command,
            "returncode": 0,
            "timed_out": False,
            "seconds": 0.1,
            "log": log.name,
        }

    monkeypatch.setattr(evaluator, "execute", fake_execute)

    result = evaluator.run_contract(Path(sys.executable), candidate, contract, attempt, 10.0, {})

    assert result["status"] == "harness_error"
    assert "junit_error" in result
