"""Run the external acceptance contract in an isolated pytest process."""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Protocol

from migration_agent.tools import run_docker_validation, run_validation

ROOT_INFRASTRUCTURE_FILES = (
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "sitecustomize.py",
    "usercustomize.py",
)

ACCEPTANCE_RUNNER = '''"""Run the external contract after importing the real pytest.

The task repository is added to sys.path only after pytest and its dependencies
have been imported, so repository modules cannot shadow pytest or pluggy.
"""

import sys

import pytest

if len(sys.argv) < 3:
    raise SystemExit("usage: acceptance_runner.py REPOSITORY [pytest args...]")
sys.path.insert(0, sys.argv[1])
raise SystemExit(pytest.main(sys.argv[2:]))
'''


@dataclass(frozen=True)
class ValidationConfig:
    mode: str = "host"
    contract: Path | None = None
    target_project: Path | None = None
    image: str = "migration-agent-runner:py312"
    timeout_seconds: float = 300.0
    memory: str = "1g"
    cpus: float = 1.0
    pids_limit: int = 128

    def __post_init__(self) -> None:
        if self.mode not in {"host", "docker"}:
            raise ValueError("validation mode must be 'host' or 'docker'.")
        if self.mode == "host" and self.target_project is None:
            raise ValueError("host validation needs target_project.")
        if self.contract is not None and not self.contract.is_file():
            raise ValueError(f"acceptance contract does not exist: {self.contract}")


@dataclass(frozen=True)
class ValidationOutcome:
    passed: bool
    returncode: int | None
    timed_out: bool
    stdout: str
    stderr: str
    artifact_directory: str | None = None
    mode: str = "host"
    stripped_infrastructure: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class ValidationRunner(Protocol):
    def __call__(self, repository: Path, artifacts_dir: Path) -> ValidationOutcome:
        """Run acceptance for the repository and return a bounded outcome."""


def _failure(message: str, mode: str) -> ValidationOutcome:
    return ValidationOutcome(
        passed=False,
        returncode=None,
        timed_out=False,
        stdout="",
        stderr=message,
        mode=mode,
    )


def _iter_infrastructure(repository: Path):
    for path in sorted(repository.rglob("conftest.py")):
        if path.is_file() and not path.is_symlink():
            yield path
    for name in ROOT_INFRASTRUCTURE_FILES:
        path = repository / name
        if path.is_file() and not path.is_symlink():
            yield path


def _strip_infrastructure(
    repository: Path,
    backup_dir: Path,
    stripped: list[str],
) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    for path in _iter_infrastructure(repository):
        relative = path.relative_to(repository)
        destination = backup_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(destination))
        stripped.append(relative.as_posix())


def _restore_infrastructure(
    repository: Path,
    backup_dir: Path,
    stripped: list[str],
) -> list[str]:
    errors: list[str] = []
    for relative in stripped:
        source = backup_dir / relative
        destination = repository / relative
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
        except OSError as error:
            errors.append(f"{relative}: {error}")
    shutil.rmtree(backup_dir, ignore_errors=True)
    return errors


def _save_host_artifacts(artifacts_dir: Path, data: dict[str, object]) -> Path:
    artifact_dir = artifacts_dir / "agent-validation-host"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    stdout = str(data.get("stdout", ""))
    stderr = str(data.get("stderr", ""))
    (artifact_dir / "stdout.log").write_text(stdout, encoding="utf-8")
    (artifact_dir / "stderr.log").write_text(stderr, encoding="utf-8")
    record = {key: value for key, value in data.items() if key not in {"stdout", "stderr"}}
    (artifact_dir / "result.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return artifact_dir


def run_acceptance(
    repository: Path,
    artifacts_dir: Path,
    config: ValidationConfig,
) -> ValidationOutcome:
    """Run the external contract with isolated pytest config and startup.

    The contract and an empty pytest.ini are placed in a random subdirectory.
    Repository conftest/pytest/setup files are moved aside for the run, and the
    acceptance runner imports pytest before putting the repository on sys.path.
    """

    if config.contract is None:
        return _failure("An external acceptance contract is required.", config.mode)
    acceptance_dir = repository / f".agent_acceptance_{uuid.uuid4().hex[:12]}"
    backup_dir = artifacts_dir / f"acceptance-backup-{uuid.uuid4().hex[:12]}"
    stripped: list[str] = []
    restore_errors: list[str] = []
    outcome = _failure("Acceptance did not run.", config.mode)
    try:
        acceptance_dir.mkdir(parents=False, exist_ok=False)
        contract_name = f"test_agent_acceptance_{uuid.uuid4().hex[:8]}.py"
        contract_path = acceptance_dir / contract_name
        shutil.copyfile(config.contract, contract_path)
        (acceptance_dir / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        runner_path = acceptance_dir / "acceptance_runner.py"
        runner_path.write_text(ACCEPTANCE_RUNNER, encoding="utf-8")
        _strip_infrastructure(repository, backup_dir, stripped)
        if config.mode == "host":
            uv = shutil.which("uv")
            if uv is None:
                outcome = _failure("uv is not available for host acceptance.", config.mode)
            else:
                if config.target_project is None:
                    outcome = _failure("host acceptance needs a target project.", config.mode)
                else:
                    command: Sequence[str] = [
                        uv,
                        "run",
                        "--project",
                        str(config.target_project),
                        "--locked",
                        "--offline",
                        "python",
                        str(runner_path.resolve()),
                        str(repository.resolve()),
                        *_acceptance_arguments(acceptance_dir, contract_name),
                    ]
                    result = run_validation(
                        repository,
                        command,
                        timeout_seconds=config.timeout_seconds,
                        env={
                            "PYTHONPATH": None,
                            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                        },
                    )
                    outcome = _outcome_from_result(result, config, artifacts_dir)
        else:
            container_dir = f"/workspace/{acceptance_dir.name}"
            command = [
                "python",
                f"{container_dir}/acceptance_runner.py",
                "/workspace",
                *_acceptance_arguments(container_dir, contract_name),
            ]
            result = run_docker_validation(
                repository,
                command,
                timeout_seconds=config.timeout_seconds,
                image=config.image,
                memory=config.memory,
                cpus=config.cpus,
                pids_limit=config.pids_limit,
            )
            outcome = _outcome_from_result(result, config, artifacts_dir)
    except OSError as error:
        outcome = _failure(f"Acceptance setup failed: {error}", config.mode)
    finally:
        restore_errors = _restore_infrastructure(repository, backup_dir, stripped)
        shutil.rmtree(acceptance_dir, ignore_errors=True)
    if restore_errors:
        outcome = replace(
            outcome,
            stderr=outcome.stderr + "\nrestore_errors: " + "; ".join(restore_errors),
        )
    return replace(outcome, stripped_infrastructure=tuple(stripped))


def _acceptance_arguments(acceptance_dir: Path | str, contract_name: str) -> list[str]:
    root = str(acceptance_dir)
    return [
        "-q",
        "-p",
        "no:cacheprovider",
        "-c",
        f"{root}/pytest.ini",
        "--confcutdir",
        root,
        f"{root}/{contract_name}",
    ]


def _outcome_from_result(
    result,
    config: ValidationConfig,
    artifacts_dir: Path,
) -> ValidationOutcome:
    if not result.ok or result.data is None:
        return _failure(result.to_json(), config.mode)
    data = result.data
    artifact_directory: str | None
    if config.mode == "host":
        artifact_directory = str(_save_host_artifacts(artifacts_dir, data))
    else:
        artifact_directory = str(data.get("artifact_directory") or "") or None
    return ValidationOutcome(
        passed=bool(data.get("passed")),
        returncode=data.get("returncode"),
        timed_out=bool(data.get("timed_out")),
        stdout=str(data.get("stdout", "")),
        stderr=str(data.get("stderr", "")),
        artifact_directory=artifact_directory,
        mode=config.mode,
    )
