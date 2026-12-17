"""Run reproducible, trusted migration experiments in separate Python environments.

This is an experiment driver for registered source code. Repository tests
execute with the current user's permissions; untrusted inputs need the container
executor planned for the later execution stage.
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

from migration_agent.tools import sanitized_env

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK = BACKEND / "benchmarks" / "pydantic-v2"
PAGINATION_URL = "https://github.com/uriyyo/fastapi-pagination.git"
PAGINATION_COMMIT = "9c47b84e2af9dcca70c349e7567808d7ea5fc9c6"
PAGINATION_ARCHIVE_SHA256 = "d19b662e36a736f33395d16f83ff166570654a8fa8abe343be388b1a745fbbe6"
MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES = 50_000_000


def obtain_pagination(destination: Path) -> dict:
    url = f"https://codeload.github.com/uriyyo/fastapi-pagination/zip/{PAGINATION_COMMIT}"
    archive = BACKEND / ".cache/sources" / f"fastapi-pagination-{PAGINATION_COMMIT[:7]}.zip"
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=60) as response:
            payload = response.read(10_000_001)
        if len(payload) > 10_000_000:
            raise RuntimeError("Source archive exceeds registered download limit")
        archive.write_bytes(payload)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != PAGINATION_ARCHIVE_SHA256:
        raise RuntimeError("Source archive hash differs from the registered historical baseline")
    prefix = f"fastapi-pagination-{PAGINATION_COMMIT}/"
    destination.mkdir()
    extracted_bytes = 0
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            if not member.filename.startswith(prefix):
                raise RuntimeError("Unexpected archive member prefix")
            relative = member.filename[len(prefix) :]
            if not relative or member.is_dir():
                continue
            if member.file_size < 0 or (
                extracted_bytes + member.file_size > MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES
            ):
                raise RuntimeError("Source archive exceeds the extracted size limit")
            target = (destination / relative).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise RuntimeError("Source archive contains an escaping path")
            data = bundle.read(member)
            extracted_bytes += len(data)
            if extracted_bytes > MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES:
                raise RuntimeError("Source archive exceeds the extracted size limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return {"archive_url": url, "archive_sha256": digest}


def fingerprints(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*.py"))
    }


def execute(command: list[str], cwd: Path, log: Path, env: dict[str, str], timeout=300):
    started = time.monotonic()
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        output = result.stdout + result.stderr
        code = result.returncode
        timed_out = False
    except subprocess.TimeoutExpired as error:
        output = str(error)
        code = None
        timed_out = True
    log.write_text(output, encoding="utf-8")
    return {
        "command": command,
        "cwd": str(cwd),
        "returncode": code,
        "timed_out": timed_out,
        "seconds": round(time.monotonic() - started, 3),
        "log": str(log),
    }


def require_success(result):
    if result["returncode"] != 0:
        raise RuntimeError(f"Setup failed; see {result['log']}")


def environment_python(name: str) -> Path:
    directory = BENCHMARK / "environments" / name / ".venv"
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run_contract(python: Path, source: Path, contract: Path, run: Path, label: str, env):
    test_env = env | {"PYTHONPATH": str(source), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    junit = run / f"{label}.xml"
    result = execute(
        [
            str(python),
            "-m",
            "pytest",
            str(contract),
            "-q",
            "-c",
            str(run / "pytest.ini"),
            "--import-mode=importlib",
            f"--junitxml={junit}",
        ],
        source,
        run / f"{label}.log",
        test_env,
    )
    result["status"] = "passed" if result["returncode"] == 0 else "verification_failed"
    if result["returncode"] in (3, 4, 5):
        result["status"] = "harness_error"
    if result["returncode"] == 2:
        result["status"] = "collection_error"
    if result["timed_out"]:
        result["status"] = "timeout"
    if junit.exists():
        cases = list(ET.parse(junit).iter("testcase"))
        result["tests"] = len(cases)
        result["failures"] = sum(case.find("failure") is not None for case in cases)
        result["errors"] = sum(case.find("error") is not None for case in cases)
        result["skipped"] = sum(case.find("skipped") is not None for case in cases)
        if result["status"] == "collection_error":
            result["collection_errors"] = result.pop("errors")
            result["tests"] = 0
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=["sample", "pagination", "all"], default="all")
    args = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None:
        parser.error("uv must be available on PATH")
    run = (
        BACKEND
        / "artifacts"
        / "baselines"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    )
    run.mkdir(parents=True)
    (run / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    env = sanitized_env(os.environ)
    env.update(
        {
            "UV_CACHE_DIR": str(BACKEND / ".cache/uv"),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    report = {
        "schema_version": 1,
        "platform": platform.platform(),
        "driver_python": sys.version,
        "setup": [],
        "tasks": [],
        "status": "running",
        "environment_locks": {},
        "acceptance_hashes": fingerprints(BENCHMARK / "acceptance"),
    }
    acceptance_before = fingerprints(BENCHMARK / "acceptance")
    fixture_before = fingerprints(BENCHMARK / "source")
    try:
        report["environment_locks"] = {
            name: hashlib.sha256(
                (BENCHMARK / "environments" / name / "uv.lock").read_bytes()
            ).hexdigest()
            for name in ("source", "target", "codemod")
        }
        for name in ("source", "target", "codemod"):
            project = BENCHMARK / "environments" / name
            result = execute(
                [uv, "sync", "--project", str(project), "--python", sys.executable, "--locked"],
                BACKEND,
                run / f"setup-{name}.log",
                env,
            )
            report["setup"].append(result)
            require_success(result)
            freeze = execute(
                [uv, "pip", "freeze", "--python", str(environment_python(name))],
                BACKEND,
                run / f"freeze-{name}.txt",
                env,
            )
            require_success(freeze)

        tasks = ["sample", "pagination"] if args.task == "all" else [args.task]
        for task in tasks:
            task_run = run / task
            task_run.mkdir()
            (task_run / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
            source = task_run / "original"
            if task == "sample":
                shutil.copytree(BENCHMARK / "source", source)
                contract = BENCHMARK / "acceptance/test_sample_contract.py"
                origin = {"kind": "constructed_fixture", "hashes": fixture_before}
            else:
                archive = obtain_pagination(source)
                contract = BENCHMARK / "acceptance/test_pagination_contract.py"
                origin = {
                    "kind": "historical_repository",
                    "url": PAGINATION_URL,
                    "commit": PAGINATION_COMMIT,
                    **archive,
                    "scope": "core pagination, independent contract; optional integrations excluded",
                }
            copied = task_run / "codemod"
            shutil.copytree(source, copied, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            # bump-pydantic expects a Git working directory for its file discovery.
            initialized = execute(["git", "init"], copied, task_run / "init.log", env)
            require_success(initialized)
            task_report = {
                "task": task,
                "origin": origin,
                "original_hashes": fingerprints(source),
                "results": {},
            }
            report["tasks"].append(task_report)
            for label, interpreter in (("source", "source"), ("direct_upgrade", "target")):
                task_report["results"][label] = run_contract(
                    environment_python(interpreter),
                    source,
                    contract,
                    task_run,
                    label,
                    env,
                )
                status = task_report["results"][label]["status"]
                if status == "harness_error" or (label == "source" and status != "passed"):
                    raise RuntimeError(f"Invalid {label} baseline; inspect {task_run}")
            package = "sample_app" if task == "sample" else "fastapi_pagination"
            conversion = execute(
                [str(environment_python("codemod")), "-m", "bump_pydantic", package],
                copied,
                task_run / "conversion.log",
                env,
            )
            task_report["conversion"] = conversion
            if conversion["returncode"] == 0:
                task_report["results"]["codemod"] = run_contract(
                    environment_python("target"),
                    copied,
                    contract,
                    task_run,
                    "codemod",
                    env,
                )
                if task_report["results"]["codemod"]["status"] == "harness_error":
                    raise RuntimeError(f"Invalid codemod verification; inspect {task_run}")
            else:
                task_report["results"]["codemod"] = {"status": "conversion_failed"}
            task_report["converted_hashes"] = fingerprints(copied)
            task_report["original_unchanged"] = (
                fingerprints(source) == task_report["original_hashes"]
            )
            if not task_report["original_unchanged"]:
                raise RuntimeError("Baseline source was unexpectedly modified")
        report["status"] = "completed"
    except (OSError, RuntimeError, ET.ParseError) as error:
        report["status"] = "setup_or_execution_error"
        report["error"] = str(error)
    finally:
        report["acceptance_unchanged"] = fingerprints(BENCHMARK / "acceptance") == acceptance_before
        report["fixture_unchanged"] = fingerprints(BENCHMARK / "source") == fixture_before
        if not report["acceptance_unchanged"] or not report["fixture_unchanged"]:
            report["status"] = "integrity_error"
        destination = run / "report.json"
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(destination)
        print(
            json.dumps(
                {
                    "status": report["status"],
                    "tasks": [
                        {
                            "task": task["task"],
                            "results": {
                                name: {
                                    key: value
                                    for key, value in result.items()
                                    if key
                                    in (
                                        "status",
                                        "tests",
                                        "failures",
                                        "errors",
                                        "collection_errors",
                                        "seconds",
                                    )
                                }
                                for name, result in task["results"].items()
                            },
                        }
                        for task in report["tasks"]
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
