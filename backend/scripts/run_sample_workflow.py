"""Run the registered Pydantic sample through the stage-4 tools."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from difflib import unified_diff
from pathlib import Path

from migration_agent.analysis import analyze_directory
from migration_agent.context import select_context
from migration_agent.tools import (
    ToolResult,
    apply_patch,
    capture_snapshot,
    create_checkpoint,
    create_task_workspace,
    generate_diff,
    read_file,
    run_docker_validation,
    run_validation,
    search_text,
)

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK = BACKEND / "benchmarks" / "pydantic-v2"
SOURCE = BENCHMARK / "source"
CONTRACT = BENCHMARK / "acceptance" / "test_sample_contract.py"
TARGET_ENV = BENCHMARK / "environments" / "target"

MIGRATED_MODELS = """from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Customer(BaseModel):
    customer_name: str
    nickname: Optional[str] = None
    tags: list[str] = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def normalize_tag(cls, values):
        normalized = []
        for value in values:
            if not value.strip():
                raise ValueError("empty tag")
            normalized.append(value.strip().lower())
        return normalized

    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=lambda name: "".join(
            word.capitalize() if index else word for index, word in enumerate(name.split("_"))
        ),
    )


class Purchase(BaseModel):
    quantity: int
    unit_price: float

    @field_validator("unit_price")
    @classmethod
    def validate_price(cls, value):
        if value <= 0:
            raise ValueError("price must be positive")
        return value
"""

MIGRATED_SERVICE = """from sample_app.models import Customer, Purchase


def customer_payload(data: dict) -> dict:
    return Customer.model_validate(data).model_dump(by_alias=True)


def purchase_total(data: dict) -> float:
    order = Purchase.model_validate(data)
    return round(order.quantity * order.unit_price, 2)
"""


def _require(result: ToolResult) -> dict:
    if not result.ok or result.data is None:
        raise RuntimeError(result.to_json())
    return result.data


def _hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*.py"))
    }


def _unified_patch(relative: str, original: str, migrated: str) -> str:
    return "".join(
        unified_diff(
            original.splitlines(keepends=True),
            migrated.splitlines(keepends=True),
            fromfile=f"a/{relative}",
            tofile=f"b/{relative}",
        )
    )


def _save_host_validation(task_directory: Path, data: dict) -> Path:
    artifact_dir = task_directory / "artifacts" / "host-validation"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    (artifact_dir / "stdout.log").write_text(data.get("stdout", ""), encoding="utf-8")
    (artifact_dir / "stderr.log").write_text(data.get("stderr", ""), encoding="utf-8")
    record = {key: value for key, value in data.items() if key not in {"stdout", "stderr"}}
    (artifact_dir / "result.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return artifact_dir


def run(mode: str, workspace_root: Path, image: str) -> dict:
    original_hashes = _hashes(SOURCE)
    created = _require(create_task_workspace(SOURCE, workspace_root))
    task_directory = Path(created["task_directory"])
    repository = Path(created["repository"])
    try:
        report = analyze_directory(repository)
        context = select_context(repository, report, max_files=12, max_bytes=40_000)
        if not report.complete or not context.complete:
            raise RuntimeError("Analysis or selected context is incomplete.")
        (task_directory / "artifacts").mkdir(exist_ok=True)
        (task_directory / "artifacts" / "analysis.json").write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (task_directory / "artifacts" / "context.json").write_text(
            json.dumps(context.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        search = _require(search_text(repository, "parse_obj", max_matches=100))
        model_read = _require(read_file(repository, "sample_app/models.py"))
        service_read = _require(read_file(repository, "sample_app/service.py"))
        before = capture_snapshot(repository)
        patch = _unified_patch(
            "sample_app/models.py", model_read["content"], MIGRATED_MODELS
        ) + _unified_patch("sample_app/service.py", service_read["content"], MIGRATED_SERVICE)
        patch_file = task_directory / "artifacts" / "migration.patch"
        patch_file.write_text(patch, encoding="utf-8")
        patch_result = _require(apply_patch(repository, patch))

        contract_in_task = repository / "test_sample_contract.py"
        shutil.copyfile(CONTRACT, contract_in_task)
        test_command = [
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "test_sample_contract.py",
        ]
        if mode == "host":
            uv = shutil.which("uv")
            if uv is None:
                raise RuntimeError("uv must be available to run the locked target environment.")
            validation_command = [
                uv,
                "run",
                "--project",
                str(TARGET_ENV),
                "--locked",
                "--offline",
                "python",
                *test_command,
            ]
            validation_result = _require(
                run_validation(
                    repository,
                    validation_command,
                    timeout_seconds=120,
                    env={
                        "PYTHONPATH": str(repository),
                        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                    },
                )
            )
            validation_artifacts = _save_host_validation(task_directory, validation_result)
        else:
            validation_command = ["python", *test_command]
            validation_result = _require(
                run_docker_validation(
                    repository,
                    validation_command,
                    timeout_seconds=300,
                    image=image,
                    memory="1g",
                    cpus=1,
                    pids_limit=128,
                )
            )
            validation_artifacts = Path(validation_result["artifact_directory"])
        contract_in_task.unlink(missing_ok=True)
        diff = _require(generate_diff(repository, before))
        (task_directory / "artifacts" / "migration.diff").write_text(
            diff["patch"], encoding="utf-8"
        )
        checkpoint = None
        if validation_result.get("passed"):
            checkpoint = _require(
                create_checkpoint(repository, message="Pydantic V2 sample verified")
            )["checkpoint"]
        summary = {
            "schema_version": 1,
            "status": "passed" if validation_result.get("passed") else "validation_failed",
            "mode": mode,
            "source": str(SOURCE),
            "task_directory": str(task_directory),
            "repository": str(repository),
            "initial_checkpoint": created["initial_checkpoint"],
            "verified_checkpoint": checkpoint,
            "analysis_findings": len(report.findings),
            "selected_context_files": context.used_files,
            "search_matches": len(search["matches"]),
            "changed_files": diff["changed_files"],
            "patch_applied": patch_result["changed_files"],
            "validation": {
                "passed": validation_result.get("passed", False),
                "returncode": validation_result.get("returncode"),
                "timed_out": validation_result.get("timed_out", False),
            },
            "validation_artifacts": str(validation_artifacts),
            "source_unchanged": original_hashes == _hashes(SOURCE),
            "finished_at": datetime.now(UTC).isoformat(),
        }
        (task_directory / "artifacts" / "workflow.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return summary
    except Exception as error:
        failure = {
            "schema_version": 1,
            "status": "workflow_error",
            "mode": mode,
            "task_directory": str(task_directory),
            "repository": str(repository),
            "error": f"{type(error).__name__}: {error}",
            "source_unchanged": original_hashes == _hashes(SOURCE),
            "finished_at": datetime.now(UTC).isoformat(),
        }
        artifacts = task_directory / "artifacts"
        artifacts.mkdir(exist_ok=True)
        (artifacts / "workflow.json").write_text(
            json.dumps(failure, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return failure


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["host", "docker"], default="host")
    parser.add_argument("--workspace", type=Path, default=BACKEND / "work" / "tasks")
    parser.add_argument("--image", default="migration-agent-runner:py312")
    args = parser.parse_args(argv)
    result = run(args.mode, args.workspace, args.image)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "passed" and result["source_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
