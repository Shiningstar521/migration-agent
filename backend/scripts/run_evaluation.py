"""Run repeatable Stage 8 migration experiments across fixed tasks and methods.

Methods:
- source_baseline: source code and Pydantic V1 environment.
- direct_upgrade: source code unchanged, verified against the Pydantic V2 target env.
- codemod: bump-pydantic conversion, then the same independent contract.
- one_shot: one DeepSeek call returns full-file replacements; no tools or feedback.
- agent: the full LangGraph agent with tools, plan/approval and acceptance repair.
- agent_no_repair: the same agent with the post-acceptance repair loop disabled.
- reference_patch: replay a registered, reviewed patch and run the target contract.

All methods use the same fixed source snapshot, independent acceptance contract and
target environment. Raw artifacts stay in backend/artifacts/evaluation/<run>.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.model import DeepSeekChatModel, ModelConfig, ModelError
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.runner import run_agent as run_agent_flow
from migration_agent.agent.validation import (
    ACCEPTANCE_RUNNER,
    restore_test_infrastructure,
    strip_test_infrastructure,
)
from migration_agent.scope import TaskScope
from migration_agent.tools import apply_patch, create_task_workspace, sanitized_env

BACKEND = Path(__file__).resolve().parents[1]
BENCHMARK = BACKEND / "benchmarks" / "pydantic-v2"
DEFAULT_OUTPUT = BACKEND / "artifacts" / "evaluation"
AGENT_METHODS = ("agent", "agent_no_repair")
DETERMINISTIC_METHODS = {"source_baseline", "direct_upgrade", "codemod", "reference_patch"}
PAGINATION_COMMIT = "9c47b84e2af9dcca70c349e7567808d7ea5fc9c6"
PAGINATION_ARCHIVE_SHA256 = "d19b662e36a736f33395d16f83ff166570654a8fa8abe343be388b1a745fbbe6"
FASTAPI_UTILS_COMMIT = "af95ff4a8195caaa9edaa3dbd5b6eeb09691d9c7"
FASTAPI_UTILS_ARCHIVE_SHA256 = "221feaf137720441a391a979f02b1c025b6e5e05ceaa9eea4f9eab48c70f99fb"
MAX_SOURCE_ARCHIVE_DOWNLOAD_BYTES = 10_000_000
MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES = 50_000_000
PRICING = {
    "model": "deepseek-flash",
    "currency": "CNY",
    "source": "https://api-docs.deepseek.com/quick_start/pricing/",
    "checked_on": "2026-12-16",
    "basis": (
        "cache-miss input token rate; actual invoices may be lower when prompt cache hits. "
        "Peak hours: 01:00-04:00 and 06:00-10:00 UTC Mon-Fri; other times are off-peak."
    ),
    "off_peak_per_million": {"input": 1.0, "output": 4.0},
    "peak_per_million": {"input": 2.0, "output": 8.0},
}
FAILURE_TAXONOMY = {
    "pass": "独立验收契约通过且固定源输入保持不变",
    "no_change": "候选方案没有修改任何文件",
    "syntax_or_import_error": "目标环境中导入或收集失败（含已移除 API、语法错误）",
    "behavior_failure": "代码可导入运行，但独立行为契约断言失败",
    "conversion_failed": "转换工具退出码非 0",
    "output_invalid": "一次性模型输出不是合法 JSON 或包含非法路径/类型",
    "output_truncated": "一次性模型输出因长度限制被截断",
    "model_error": "模型 API 请求失败",
    "budget_exhausted": "Agent 预算耗尽（保留 stop_reason，如 token_limit/model_call_limit）",
    "tool_failure_limit": "Agent 连续工具失败达到上限",
    "validation_failed": "Agent 修复轮次用尽后独立验收仍失败",
    "workflow_error": "Agent 工作流/输入环境错误",
    "internal_error": "未预期内部错误",
    "source_modified": "运行修改了固定源目录（完整性失败）",
    "harness_error": "评测驱动或 pytest 配置错误",
    "timeout": "验收或方法执行超时",
}


@dataclass(frozen=True)
class TaskSpec:
    name: str
    source: Path | None
    contract_name: str
    package: str
    scope_include: tuple[str, ...]
    scope_exclude: tuple[str, ...]
    core_files: tuple[str, ...]
    budget_profile: str
    origin: dict[str, Any]
    source_commit: str | None = None
    reference_patch: Path | None = None


def repository_origin(slug: str, commit: str, archive_sha256: str, scope: str) -> dict[str, str]:
    return {
        "kind": "historical_repository",
        "url": f"https://github.com/{slug}.git",
        "commit": commit,
        "archive_url": f"https://codeload.github.com/{slug}/zip/{commit}",
        "archive_sha256": archive_sha256,
        "scope": scope,
    }


def _task_specs() -> dict[str, TaskSpec]:
    return {
        "sample": TaskSpec(
            name="sample",
            source=BENCHMARK / "source",
            contract_name="test_sample_contract.py",
            package="sample_app",
            scope_include=("sample_app/**",),
            scope_exclude=(),
            core_files=("sample_app/models.py", "sample_app/service.py"),
            budget_profile="small",
            origin={
                "kind": "constructed_fixture",
                "difficulty": "easy",
                "description": "aliases, optional defaults, each_item validation, mutable defaults",
            },
        ),
        "ledger": TaskSpec(
            name="ledger",
            source=BENCHMARK / "sources" / "ledger",
            contract_name="test_ledger_contract.py",
            package="ledger_app",
            scope_include=("ledger_app/**",),
            scope_exclude=(),
            core_files=(
                "ledger_app/currency.py",
                "ledger_app/models.py",
                "ledger_app/service.py",
            ),
            budget_profile="medium",
            origin={
                "kind": "constructed_fixture",
                "difficulty": "medium",
                "description": (
                    "custom __get_validators__ type, Field constraints, pre validator, "
                    "root_validator, Config string/assignment options"
                ),
            },
        ),
        "catalog": TaskSpec(
            name="catalog",
            source=BENCHMARK / "sources" / "catalog",
            contract_name="test_catalog_contract.py",
            package="catalog_app",
            scope_include=("catalog_app/**",),
            scope_exclude=(),
            core_files=("catalog_app/models.py", "catalog_app/service.py"),
            budget_profile="medium",
            origin={
                "kind": "constructed_fixture",
                "difficulty": "medium-hard",
                "description": (
                    "GenericModel envelope, recursive forward refs, each_item validators, "
                    "ORM loading, __fields__ introspection"
                ),
            },
        ),
        "pagination": TaskSpec(
            name="pagination",
            source=None,
            contract_name="test_pagination_contract.py",
            package="fastapi_pagination",
            scope_include=("fastapi_pagination/**",),
            scope_exclude=("fastapi_pagination/ext/**",),
            core_files=(
                "fastapi_pagination/__init__.py",
                "fastapi_pagination/api.py",
                "fastapi_pagination/bases.py",
                "fastapi_pagination/default.py",
            ),
            budget_profile="large",
            origin=repository_origin(
                "uriyyo/fastapi-pagination",
                PAGINATION_COMMIT,
                PAGINATION_ARCHIVE_SHA256,
                "core pagination package only; optional integrations excluded",
            ),
            source_commit=PAGINATION_COMMIT,
        ),
        "fastapi_utils": TaskSpec(
            name="fastapi_utils",
            source=None,
            contract_name="test_fastapi_utils_contract.py",
            package="fastapi_utils",
            scope_include=("fastapi_utils/api_model.py", "fastapi_utils/api_settings.py"),
            scope_exclude=(),
            core_files=("fastapi_utils/api_model.py", "fastapi_utils/api_settings.py"),
            budget_profile="small",
            origin=repository_origin(
                "fastapiutils/fastapi-utils",
                FASTAPI_UTILS_COMMIT,
                FASTAPI_UTILS_ARCHIVE_SHA256,
                "APIModel and APISettings; SQLAlchemy and other integrations excluded",
            ),
            source_commit=FASTAPI_UTILS_COMMIT,
            reference_patch=BENCHMARK / "patches/fastapi-utils.patch",
        ),
    }


TASKS = _task_specs()
BUDGETS = {
    "small": AgentBudget(
        max_model_calls=16,
        max_tool_calls=40,
        max_repair_rounds=2,
        max_tokens=300_000,
        max_seconds=600.0,
        max_execute_turns=14,
        max_plan_attempts=2,
        max_tool_failures=6,
        max_context_chars=120_000,
    ),
    "medium": AgentBudget(
        max_model_calls=30,
        max_tool_calls=70,
        max_repair_rounds=2,
        max_tokens=600_000,
        max_seconds=600.0,
        max_execute_turns=20,
        max_plan_attempts=2,
        max_tool_failures=8,
        max_context_chars=120_000,
    ),
    "large": AgentBudget(
        max_model_calls=40,
        max_tool_calls=80,
        max_repair_rounds=2,
        max_tokens=1_200_000,
        max_seconds=600.0,
        max_execute_turns=25,
        max_plan_attempts=2,
        max_tool_failures=8,
        max_context_chars=120_000,
    ),
}
CONTEXT_LIMITS = {
    "small": (12, 40_000),
    "medium": (12, 40_000),
    "large": (20, 80_000),
}
SENSITIVE_EXCLUDES = shutil.ignore_patterns(
    ".git", "__pycache__", "*.pyc", ".pytest_cache", ".mypy_cache", ".ruff_cache"
)


def environment_python(name: str) -> Path:
    directory = BENCHMARK / "environments" / name / ".venv"
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def with_base_env(env: dict[str, str]) -> dict[str, str]:
    result = sanitized_env(env)
    result.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "UV_CACHE_DIR": str(BACKEND / ".cache/uv"),
        }
    )
    return result


def execute(
    command: list[str],
    cwd: Path,
    log: Path,
    env: dict[str, str],
    timeout: float = 300.0,
) -> dict[str, Any]:
    started = time.monotonic()
    process_env = sanitized_env(env)
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=process_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        output = result.stdout + result.stderr
        code: int | None = result.returncode
        timed_out = False
    except subprocess.TimeoutExpired as error:
        output = str(error)
        code = None
        timed_out = True
    except OSError as error:
        output = f"{type(error).__name__}: {error}"
        code = None
        timed_out = False
    log.write_text(output, encoding="utf-8")
    return {
        "command": command,
        "returncode": code,
        "timed_out": timed_out,
        "seconds": round(time.monotonic() - started, 3),
        "log": log.name,
    }


def _require_success(result: dict[str, Any], message: str) -> None:
    if result["returncode"] != 0:
        raise RuntimeError(f"{message}; see {result['log']}")


def obtain_repository(origin: dict[str, Any], destination: Path) -> dict[str, str]:
    url = origin["archive_url"]
    repo = origin["url"].removesuffix(".git").rsplit("/", 1)[1]
    commit = origin["commit"]
    archive = BACKEND / ".cache/sources" / f"{repo}-{commit[:7]}.zip"
    cached = archive.is_file()
    if cached:
        payload = archive.read_bytes()
    else:
        with urlopen(url, timeout=60) as response:
            payload = response.read(MAX_SOURCE_ARCHIVE_DOWNLOAD_BYTES + 1)
    if len(payload) > MAX_SOURCE_ARCHIVE_DOWNLOAD_BYTES:
        raise RuntimeError("Source archive exceeds registered download limit")
    digest = hashlib.sha256(payload).hexdigest()
    if digest != origin["archive_sha256"]:
        raise RuntimeError("Source archive hash differs from the registered baseline")
    if not cached:
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(payload)
    prefix = f"{repo}-{commit}/"
    destination.mkdir()
    extracted_bytes = 0
    with zipfile.ZipFile(BytesIO(payload)) as bundle:
        for member in bundle.infolist():
            if not member.filename.startswith(prefix):
                raise RuntimeError("Unexpected archive member prefix")
            relative = member.filename[len(prefix) :]
            if not relative or member.is_dir():
                continue
            target = (destination / relative).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise RuntimeError("Source archive contains an escaping path")
            if (
                member.file_size > MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES
                or extracted_bytes + member.file_size > MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES
            ):
                raise RuntimeError("Source archive extraction exceeds size limit")
            payload = bundle.read(member)
            extracted_bytes += len(payload)
            if extracted_bytes > MAX_SOURCE_ARCHIVE_EXTRACTED_BYTES:
                raise RuntimeError("Source archive extraction exceeds size limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
    return {"archive_url": url, "archive_sha256": digest}


def source_fingerprint(root: Path) -> dict[str, Any]:
    tree = hashlib.sha256()
    files = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(part in {".git", "__pycache__", ".pytest_cache"} for part in relative.parts):
            continue
        files += 1
        tree.update(relative.as_posix().encode("utf-8"))
        tree.update(b"\0")
        tree.update(hashlib.sha256(path.read_bytes()).digest())
    return {"tree_sha256": tree.hexdigest(), "files": files}


def file_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*.py"))
    }


def materialize_task(task: TaskSpec, destination: Path) -> dict[str, Any]:
    if task.source is not None:
        shutil.copytree(task.source, destination, ignore=SENSITIVE_EXCLUDES)
        return {}
    return obtain_repository(task.origin, destination)


def run_contract(
    python: Path,
    candidate: Path,
    contract: Path,
    attempt: Path,
    timeout: float,
    env: dict[str, str],
) -> dict[str, Any]:
    started = time.monotonic()
    acceptance_dir = attempt / "acceptance"
    backup_dir = attempt / "acceptance-backup"
    junit = attempt / "junit.xml"
    stripped: list[str] = []
    result: dict[str, Any] = {
        "command": [],
        "returncode": None,
        "timed_out": False,
        "seconds": 0.0,
        "log": "contract.log",
    }
    try:
        acceptance_dir.mkdir(parents=True, exist_ok=False)
        contract_path = acceptance_dir / contract.name
        shutil.copyfile(contract, contract_path)
        pytest_ini = acceptance_dir / "pytest.ini"
        pytest_ini.write_text("[pytest]\n", encoding="utf-8")
        runner_path = acceptance_dir / "acceptance_runner.py"
        runner_path.write_text(ACCEPTANCE_RUNNER, encoding="utf-8")
        stripped = strip_test_infrastructure(candidate, backup_dir)
        test_env = sanitized_env(env)
        test_env.pop("PYTHONPATH", None)
        test_env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        result = execute(
            [
                str(python),
                str(runner_path.resolve()),
                str(candidate.resolve()),
                "-q",
                "-p",
                "no:cacheprovider",
                "-c",
                str(pytest_ini.resolve()),
                "--confcutdir",
                str(acceptance_dir.resolve()),
                f"--junitxml={junit.resolve()}",
                str(contract_path.resolve()),
            ],
            candidate,
            attempt / "contract.log",
            test_env,
            timeout=timeout,
        )
    except OSError as error:
        message = f"{type(error).__name__}: {error}"
        (attempt / "contract.log").write_text(message, encoding="utf-8")
        result.update({"seconds": round(time.monotonic() - started, 3), "setup_error": message})
    finally:
        restore_errors = restore_test_infrastructure(candidate, backup_dir, stripped)
    result["stripped_infrastructure"] = stripped
    if restore_errors:
        result["restore_errors"] = restore_errors
    returncode = result.get("returncode")
    if returncode == 0:
        result["status"] = "passed"
    elif returncode == 2:
        result["status"] = "collection_error"
    elif returncode in (3, 4, 5) or returncode is None:
        result["status"] = "harness_error"
    else:
        result["status"] = "verification_failed"
    if result.get("timed_out"):
        result["status"] = "timeout"
    if junit.exists():
        try:
            cases = list(ET.parse(junit).iter("testcase"))
        except (ET.ParseError, OSError) as error:
            result["status"] = "harness_error"
            result["junit_error"] = f"{type(error).__name__}: {error}"
        else:
            result["tests"] = len(cases)
            result["failures"] = sum(case.find("failure") is not None for case in cases)
            result["errors"] = sum(case.find("error") is not None for case in cases)
            result["skipped"] = sum(case.find("skipped") is not None for case in cases)
            if result["status"] == "collection_error":
                result["collection_errors"] = result.pop("errors")
                result["tests"] = 0
    if restore_errors:
        result["status"] = "harness_error"
    return result


def contract_failure_category(status: str) -> str:
    return {
        "passed": "pass",
        "collection_error": "syntax_or_import_error",
        "verification_failed": "behavior_failure",
        "harness_error": "harness_error",
        "timeout": "timeout",
    }.get(status, status)


def cost_estimate(prompt_tokens: int, completion_tokens: int) -> dict[str, float]:
    million = 1_000_000
    return {
        "off_peak_cny": round(
            prompt_tokens / million * PRICING["off_peak_per_million"]["input"]
            + completion_tokens / million * PRICING["off_peak_per_million"]["output"],
            6,
        ),
        "peak_cny": round(
            prompt_tokens / million * PRICING["peak_per_million"]["input"]
            + completion_tokens / million * PRICING["peak_per_million"]["output"],
            6,
        ),
    }


def _usage_fields(usage: dict[str, Any] | None) -> dict[str, Any]:
    usage = usage or {}
    prompt = int(usage.get("prompt_tokens", 0) or 0)
    completion = int(usage.get("completion_tokens", 0) or 0)
    total = int(usage.get("total_tokens", 0) or 0)
    return {
        "model_calls": int(usage.get("model_calls", 0) or 0),
        "tool_calls": int(usage.get("tool_calls", 0) or 0),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total or prompt + completion,
        "estimated_cost_cny": cost_estimate(prompt, completion),
    }


def _base_record(task: TaskSpec, method: str, repetition: int | None) -> dict[str, Any]:
    return {
        "task": task.name,
        "method": method,
        "repetition": repetition,
        "status": "running",
        "passed": False,
        "failure_category": None,
        "elapsed_seconds": None,
        "contract": None,
        "changed_files": [],
        "source_unchanged": True,
        "errors": [],
        "logs": {},
        "artifacts": {},
        **_usage_fields(None),
    }


def _scoped_python_files(candidate: Path, task: TaskSpec) -> list[tuple[str, str]]:
    scope = TaskScope(task.scope_include, task.scope_exclude)
    files: list[tuple[str, str]] = []
    for path in sorted(candidate.rglob("*.py")):
        relative = path.relative_to(candidate).as_posix()
        if scope.allows(relative):
            files.append((relative, path.read_text(encoding="utf-8")))
    return files


ONE_SHOT_SYSTEM = """You are migrating a Python project from Pydantic 1.10.21 to Pydantic 2.10.6.
Preserve all observable behavior and public functions while updating removed or changed APIs.
You have exactly one response and cannot run tools, tests, or see test results.
Return ONLY a JSON object with this shape:
{"files": {"relative/path.py": "complete new file content"}, "summary": "brief notes"}
Include only existing in-scope Python files you changed, with their complete new content.
Do not include files you did not change. Do not add tests, debug code, or extra dependencies.
Do not use markdown fences."""


def _one_shot_prompt(task: TaskSpec, files: list[tuple[str, str]]) -> str:
    parts = [
        "Migrate the files below to Pydantic 2.10.6 while preserving behavior.",
        f"Package: {task.package}. Return JSON only.",
        "",
    ]
    for relative, content in files:
        parts.append(f"--- {relative} ---")
        parts.append(content)
        if not content.endswith("\n"):
            parts.append("")
    parts.append("Return the complete JSON object now.")
    return "\n".join(parts)


def _extract_one_shot_files(content: str | None) -> tuple[dict[str, str] | None, str | None]:
    if not content or not content.strip():
        return None, "empty_response"
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:] if lines else [])
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3].rstrip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            return None, "invalid_json"
        try:
            payload = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None, "invalid_json"
    if not isinstance(payload, dict):
        return None, "json_root_not_object"
    files = payload.get("files")
    if (
        files is None
        and payload
        and all(
            isinstance(key, str) and (key.endswith(".py") or "/" in key) and isinstance(value, str)
            for key, value in payload.items()
        )
    ):
        files = payload
    if not isinstance(files, dict):
        return None, "missing_files_mapping"
    if not all(isinstance(path, str) and isinstance(body, str) for path, body in files.items()):
        return None, "invalid_file_mapping"
    return files, None


def _apply_one_shot_files(
    candidate: Path,
    task: TaskSpec,
    files: dict[str, str],
) -> tuple[list[str], str | None]:
    scope = TaskScope(task.scope_include, task.scope_exclude)
    existing = {path.relative_to(candidate).as_posix() for path in candidate.rglob("*.py")}
    normalized: dict[str, str] = {}
    for raw_path, body in files.items():
        path = raw_path.replace("\\", "/").strip()
        while path.startswith("./"):
            path = path[2:]
        if not path or path.startswith("/") or ".." in path.split("/"):
            return [], f"invalid_output_path:{raw_path}"
        if path not in existing:
            return [], f"unknown_output_path:{raw_path}"
        if not scope.allows(path):
            return [], f"out_of_scope_path:{raw_path}"
        normalized[path] = body
    changed: list[str] = []
    for path, body in normalized.items():
        target = candidate / path
        if target.read_text(encoding="utf-8") != body:
            target.write_text(body, encoding="utf-8")
            changed.append(path)
    return sorted(changed), None


def _record_diff(candidate: Path, attempt: Path, original: Path, changed: list[str]) -> None:
    import difflib

    chunks: list[str] = []
    for relative in changed:
        before = (original / relative).read_text(encoding="utf-8")
        after = (candidate / relative).read_text(encoding="utf-8")
        chunks.extend(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
            )
        )
    if chunks:
        (attempt / "candidate.diff").write_text("".join(chunks), encoding="utf-8")


def run_deterministic(
    task: TaskSpec,
    method: str,
    candidate: Path,
    contract: Path,
    attempt: Path,
    timeout: float,
    env: dict[str, str],
) -> dict[str, Any]:
    started = time.monotonic()
    record = _base_record(task, method, None)
    scope = TaskScope(task.scope_include, task.scope_exclude)
    if method == "codemod":
        init = execute(["git", "init"], candidate, attempt / "git-init.log", env, timeout=60)
        _require_success(init, "git init failed")
        command = [str(environment_python("codemod")), "-m", "bump_pydantic"]
        for path in sorted((candidate / task.package).rglob("*.py")):
            relative = path.relative_to(candidate).as_posix()
            if not scope.allows(relative):
                command.extend(("--ignore", relative))
        conversion = execute(
            [*command, task.package],
            candidate,
            attempt / "conversion.log",
            env,
            timeout=timeout,
        )
        record["logs"]["conversion"] = conversion["log"]
        record["extra"] = {"conversion_returncode": conversion["returncode"]}
        if conversion["returncode"] != 0:
            record.update(
                {
                    "status": "conversion_failed",
                    "failure_category": "conversion_failed",
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "errors": ["conversion process returned non-zero"],
                }
            )
            return record
    elif method == "reference_patch":
        if task.reference_patch is None:
            raise ValueError(f"Task {task.name} has no reference patch")
        patch = task.reference_patch.read_text(encoding="utf-8")
        workspace = create_task_workspace(
            candidate, attempt, scope=scope, source_commit=task.source_commit
        )
        if not workspace.ok or workspace.data is None:
            message = workspace.error.message if workspace.error else "No task workspace"
            raise RuntimeError(f"Could not create reference workspace: {message}")
        candidate = Path(workspace.data["repository"])
        applied = apply_patch(candidate, patch)
        if not applied.ok or applied.data is None:
            message = applied.error.message if applied.error else "No patch result"
            raise RuntimeError(f"Could not apply reference patch: {message}")
        record["changed_files"] = applied.data["changed_files"]
        (attempt / "candidate.diff").write_text(patch, encoding="utf-8")
        record["artifacts"]["diff"] = "candidate.diff"
    environment = "source" if method == "source_baseline" else "target"
    result = run_contract(
        environment_python(environment), candidate, contract, attempt, timeout, env
    )
    record["contract"] = {
        key: result.get(key)
        for key in (
            "status",
            "returncode",
            "timed_out",
            "seconds",
            "tests",
            "failures",
            "errors",
            "collection_errors",
        )
        if key in result
    }
    record["logs"]["contract"] = result["log"]
    record["status"] = result["status"]
    record["passed"] = result["status"] == "passed"
    record["failure_category"] = contract_failure_category(result["status"])
    record["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return record


def run_one_shot(
    task: TaskSpec,
    candidate: Path,
    contract: Path,
    attempt: Path,
    timeout: float,
    env: dict[str, str],
    model_config: ModelConfig,
) -> dict[str, Any]:
    started = time.monotonic()
    record = _base_record(task, "one_shot", None)
    files = _scoped_python_files(candidate, task)
    record["extra"] = {"input_files": len(files)}
    messages = [
        {"role": "system", "content": ONE_SHOT_SYSTEM},
        {"role": "user", "content": _one_shot_prompt(task, files)},
    ]
    try:
        reply = DeepSeekChatModel(model_config, temperature=0.0).complete(messages)
    except ModelError as error:
        record.update(
            {
                "status": "model_error",
                "failure_category": "model_error",
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "errors": [str(error)],
            }
        )
        return record
    usage = _usage_fields(
        {
            "model_calls": 1,
            "prompt_tokens": reply.usage.prompt_tokens,
            "completion_tokens": reply.usage.completion_tokens,
            "total_tokens": reply.usage.total_tokens,
        }
    )
    record.update(usage)
    record["extra"]["finish_reason"] = reply.finish_reason
    response_text = reply.content or ""
    (attempt / "one-shot-response.txt").write_text(response_text, encoding="utf-8")
    record["logs"]["response"] = "one-shot-response.txt"
    files_map, parse_error = _extract_one_shot_files(reply.content)
    if parse_error is not None:
        record.update(
            {
                "status": "output_truncated"
                if reply.finish_reason == "length"
                else "output_invalid",
                "failure_category": "output_truncated"
                if reply.finish_reason == "length"
                else "output_invalid",
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "errors": [parse_error],
            }
        )
        return record
    changed, apply_error = _apply_one_shot_files(candidate, task, files_map or {})
    if apply_error is not None:
        record.update(
            {
                "status": "output_invalid",
                "failure_category": "output_invalid",
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "errors": [apply_error],
            }
        )
        return record
    record["changed_files"] = changed
    if not changed:
        record["extra"]["no_change"] = True
    _record_diff(candidate, attempt, attempt / "original", changed)
    if (attempt / "candidate.diff").exists():
        record["artifacts"]["diff"] = "candidate.diff"
    result = run_contract(environment_python("target"), candidate, contract, attempt, timeout, env)
    record["contract"] = {
        key: result.get(key)
        for key in (
            "status",
            "returncode",
            "timed_out",
            "seconds",
            "tests",
            "failures",
            "errors",
            "collection_errors",
        )
        if key in result
    }
    record["logs"]["contract"] = result["log"]
    record["status"] = result["status"]
    record["failure_category"] = (
        "no_change"
        if not changed and result["status"] != "passed"
        else contract_failure_category(result["status"])
    )
    record["passed"] = result["status"] == "passed"
    record["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return record


def classify_agent_result(status: str, stop_reason: str | None, passed: bool) -> str:
    if passed:
        return "pass"
    if status == "budget_exhausted":
        return f"budget_exhausted:{stop_reason or 'unknown'}"
    if status == "success":
        return "validation_failed"
    if status == "validation_error":
        return "timeout" if stop_reason == "validation_timeout" else "workflow_error"
    return {
        "validation_failed": "validation_failed",
        "tool_failure": "tool_failure_limit",
        "model_error": "model_error",
        "context_limit": "budget_exhausted:context_limit",
        "plan_format_error": "workflow_error",
        "plan_rejected": "workflow_error",
        "workflow_error": "workflow_error",
        "internal_error": "internal_error",
    }.get(status, f"unknown:{status}")


def _redacted_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if not parsed.scheme or not parsed.netloc:
        return "[configured]"
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def run_agent(
    task: TaskSpec,
    candidate: Path,
    contract: Path,
    attempt: Path,
    timeout: float,
    model_name: str | None,
    *,
    method: str = "agent",
) -> dict[str, Any]:
    started = time.monotonic()
    record = _base_record(task, method, None)
    budget = BUDGETS[task.budget_profile]
    if method == "agent_no_repair":
        budget = replace(budget, max_repair_rounds=0)
    max_files, max_bytes = CONTEXT_LIMITS[task.budget_profile]
    config = AgentRunConfig(
        source=candidate,
        workspace_root=attempt / "workspace",
        acceptance=contract,
        validation_mode="host",
        target_project=BENCHMARK / "environments" / "target",
        timeout_seconds=timeout,
        budget=budget,
        max_context_files=max_files,
        max_context_bytes=max_bytes,
        auto_confirm=True,
        model_name=model_name,
        scope_include=task.scope_include,
        scope_exclude=task.scope_exclude,
        core_files=task.core_files,
        source_commit=task.source_commit,
    )
    try:
        result = run_agent_flow(config)
    except Exception as error:  # pragma: no cover - runner normally catches failures
        record.update(
            {
                "status": "internal_error",
                "failure_category": "internal_error",
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "errors": [f"{type(error).__name__}: {error}"],
            }
        )
        return record
    elapsed = round(time.monotonic() - started, 3)
    validation = result.get("validation") or {}
    source_unchanged = bool(result.get("source_unchanged", False))
    passed = (
        result.get("status") == "success" and bool(validation.get("passed")) and source_unchanged
    )
    record.update(
        {
            "status": result.get("status", "unknown"),
            "passed": passed,
            "elapsed_seconds": elapsed,
            "changed_files": result.get("changed_files", []),
            "source_unchanged": source_unchanged,
            "contract": {
                "status": (
                    "passed"
                    if validation.get("passed")
                    else "timeout"
                    if validation.get("timed_out")
                    else "verification_failed"
                ),
                "returncode": validation.get("returncode"),
                "timed_out": validation.get("timed_out"),
                "mode": validation.get("mode"),
            }
            if validation
            else None,
            "extra": {
                "stop_reason": result.get("stop_reason"),
                "repair_round": result.get("repair_round"),
                "confirmed": result.get("confirmed"),
                "confirmation_mode": "auto_approved",
                "model": model_name or ModelConfig.from_env(require_key=False).model,
                "budget_profile": task.budget_profile,
                "budget": asdict(budget),
                "max_context_files": max_files,
                "max_context_bytes": max_bytes,
                "task_directory": str(
                    Path(result["task_directory"]).relative_to(attempt).as_posix()
                    if result.get("task_directory")
                    else ""
                ),
            },
        }
    )
    record.update(_usage_fields(result.get("usage")))
    if result.get("error"):
        record["errors"].append(str(result["error"]))
    if not source_unchanged:
        record["failure_category"] = "source_modified"
    else:
        record["failure_category"] = classify_agent_result(
            str(result.get("status")), result.get("stop_reason"), passed
        )
    return record


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 3) if values else None


def summarize_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for run in runs:
        groups.setdefault(run["task"], {}).setdefault(run["method"], []).append(run)
    by_task_method: dict[str, Any] = {}
    by_method: dict[str, list[dict[str, Any]]] = {}
    for task, methods in groups.items():
        by_task_method[task] = {}
        for method, items in methods.items():
            by_method.setdefault(method, []).extend(items)
            by_task_method[task][method] = _aggregate(items)
    return {
        "by_task_method": by_task_method,
        "overall_by_method": {method: _aggregate(items) for method, items in by_method.items()},
    }


def _aggregate(items: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(items)
    passed = sum(1 for item in items if item.get("passed"))
    elapsed = [
        float(item["elapsed_seconds"]) for item in items if item.get("elapsed_seconds") is not None
    ]
    model_calls = [item.get("model_calls", 0) for item in items]
    tool_calls = [item.get("tool_calls", 0) for item in items]
    prompt_tokens = [item.get("prompt_tokens", 0) for item in items]
    completion_tokens = [item.get("completion_tokens", 0) for item in items]
    total_tokens = [item.get("total_tokens", 0) for item in items]
    off_peak = [item["estimated_cost_cny"]["off_peak_cny"] for item in items]
    peak = [item["estimated_cost_cny"]["peak_cny"] for item in items]
    failures: dict[str, int] = {}
    for item in items:
        category = item.get("failure_category") or "unknown"
        failures[category] = failures.get(category, 0) + 1
    return {
        "runs": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "manual_takeover_rate": round((total - passed) / total, 4) if total else 0.0,
        "mean_elapsed_seconds": _mean(elapsed),
        "median_elapsed_seconds": _median(elapsed),
        "mean_model_calls": _mean([float(value) for value in model_calls]),
        "mean_tool_calls": _mean([float(value) for value in tool_calls]),
        "mean_prompt_tokens": _mean([float(value) for value in prompt_tokens]),
        "mean_completion_tokens": _mean([float(value) for value in completion_tokens]),
        "mean_total_tokens": _mean([float(value) for value in total_tokens]),
        "total_tokens": sum(total_tokens),
        "estimated_cost_cny": {
            "off_peak_total": round(sum(off_peak), 5),
            "peak_total": round(sum(peak), 5),
            "off_peak_mean": round(sum(off_peak) / total, 5) if total else 0.0,
            "peak_mean": round(sum(peak) / total, 5) if total else 0.0,
        },
        "failure_categories": failures,
        "human_confirmation_per_run_production": 1,
        "human_confirmation_per_run_benchmark": 0,
    }


def _ensure_environments(run_dir: Path, env: dict[str, str]) -> dict[str, str]:
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv must be available on PATH")
    locks = {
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
            run_dir / f"setup-{name}.log",
            env,
        )
        _require_success(result, f"setup failed for {name}")
        freeze = execute(
            [uv, "pip", "freeze", "--python", str(environment_python(name))],
            BACKEND,
            run_dir / f"freeze-{name}.txt",
            env,
        )
        _require_success(freeze, f"freeze failed for {name}")
    return locks


def run_experiment(args: argparse.Namespace) -> dict[str, Any]:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    output_dir = args.output_dir.expanduser().resolve()
    run_dir = output_dir / run_id
    run_dir.mkdir(parents=True)
    task_names = list(args.tasks)
    methods = list(args.methods)
    env = with_base_env(dict(os.environ))
    acceptance_before = file_hashes(BENCHMARK / "acceptance")
    fixture_hashes = {
        name: file_hashes(task.source) for name, task in TASKS.items() if task.source is not None
    }
    report: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "methodology": {
            "task_sources": "constructed fixtures and pinned historical repositories",
            "acceptance": "external pytest contract in fixed source or target env",
            "model": args.model or os.environ.get("DEEPSEEK_MODEL") or "deepseek-flash",
            "temperature": 0.0,
            "repeats_model_methods": args.repeats,
            "repeats_deterministic_methods": 1,
            "confirmation": (
                "agent runs set auto_confirm=True for repeatability; production UI requires "
                "one human plan confirmation per task. manual_takeover_rate = failed runs / total."
            ),
            "one_shot": (
                "single response with all in-scope Python files; returns full modified files; "
                "no tools, acceptance feedback or repair"
            ),
            "agent_no_repair": (
                "same agent, tools, context, budgets and final acceptance; "
                "only max_repair_rounds is set to zero"
            ),
            "cost_basis": PRICING,
            "failure_taxonomy": FAILURE_TAXONOMY,
        },
        "platform": platform.platform(),
        "driver_python": sys.version,
        "environment_locks": {},
        "acceptance_hashes": acceptance_before,
        "fixture_hashes": fixture_hashes,
        "tasks": [],
        "runs": [],
        "status": "running",
    }
    try:
        report["environment_locks"] = _ensure_environments(run_dir, env)
        model_config = ModelConfig.from_env(require_key=False)
        if args.model:
            model_config = replace(model_config, model=args.model)
        report["methodology"]["model"] = model_config.model
        report["methodology"]["base_url"] = _redacted_base_url(model_config.base_url)
        materialized: dict[str, Path] = {}
        for name in task_names:
            task = TASKS[name]
            task_dir = run_dir / "tasks" / name
            source_dir = task_dir / "source"
            task_dir.mkdir(parents=True)
            archive_info = materialize_task(task, source_dir)
            fingerprint = source_fingerprint(source_dir)
            materialized[name] = source_dir
            report["tasks"].append(
                {
                    "name": name,
                    "origin": task.origin,
                    "contract": f"benchmarks/pydantic-v2/acceptance/{task.contract_name}",
                    "package": task.package,
                    "scope_include": list(task.scope_include),
                    "scope_exclude": list(task.scope_exclude),
                    "core_files": list(task.core_files),
                    "budget_profile": task.budget_profile,
                    "budget": asdict(BUDGETS[task.budget_profile]),
                    "context_limits": {
                        "max_files": CONTEXT_LIMITS[task.budget_profile][0],
                        "max_bytes": CONTEXT_LIMITS[task.budget_profile][1],
                    },
                    "archive": archive_info,
                    "source_fingerprint": fingerprint,
                }
            )
        for name in task_names:
            task = TASKS[name]
            source_dir = materialized[name]
            contract = BENCHMARK / "acceptance" / task.contract_name
            for method in methods:
                deterministic = method in DETERMINISTIC_METHODS
                repeats = 1 if deterministic else args.repeats
                for index in range(1, repeats + 1):
                    attempt = run_dir / "runs" / name / method / f"run-{index:02d}"
                    attempt.mkdir(parents=True)
                    record = _base_record(task, method, None)
                    started = time.monotonic()
                    try:
                        candidate = source_dir
                        if method != "reference_patch":
                            candidate = attempt / "candidate"
                            shutil.copytree(source_dir, candidate, ignore=SENSITIVE_EXCLUDES)
                        if method == "one_shot":
                            shutil.copytree(source_dir, attempt / "original")
                        if deterministic:
                            record = run_deterministic(
                                task,
                                method,
                                candidate,
                                contract,
                                attempt,
                                args.timeout,
                                env,
                            )
                        elif method == "one_shot":
                            record = run_one_shot(
                                task,
                                candidate,
                                contract,
                                attempt,
                                args.timeout,
                                env,
                                model_config,
                            )
                        elif method in AGENT_METHODS:
                            record = run_agent(
                                task,
                                candidate,
                                contract,
                                attempt,
                                args.timeout,
                                args.model or None,
                                method=method,
                            )
                        else:
                            raise RuntimeError(f"unknown method: {method}")
                    except Exception as error:
                        record.update(
                            {
                                "status": "harness_error",
                                "failure_category": "harness_error",
                                "elapsed_seconds": round(time.monotonic() - started, 3),
                                "errors": [f"{type(error).__name__}: {error}"],
                            }
                        )
                    record["repetition"] = None if deterministic else index
                    record["attempt_dir"] = attempt.relative_to(run_dir).as_posix()
                    report["runs"].append(record)
                    print(
                        json.dumps(
                            {
                                "task": name,
                                "method": method,
                                "repetition": record["repetition"],
                                "status": record["status"],
                                "passed": record["passed"],
                                "failure_category": record["failure_category"],
                                "seconds": record["elapsed_seconds"],
                                "tokens": record["total_tokens"],
                            },
                            ensure_ascii=False,
                        ),
                        flush=True,
                    )
        report["summary"] = summarize_runs(report["runs"])
        report["status"] = "completed"
    except Exception as error:
        report["status"] = "setup_or_execution_error"
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        acceptance_after = file_hashes(BENCHMARK / "acceptance")
        fixture_after = {
            name: file_hashes(task.source)
            for name, task in TASKS.items()
            if task.source is not None
        }
        report["acceptance_unchanged"] = acceptance_after == acceptance_before
        report["fixture_unchanged"] = fixture_after == fixture_hashes
        source_integrity = {}
        for name in task_names:
            source_dir = run_dir / "tasks" / name / "source"
            if source_dir.exists():
                current = source_fingerprint(source_dir)
                recorded = next(
                    (
                        item["source_fingerprint"]
                        for item in report["tasks"]
                        if item["name"] == name
                    ),
                    None,
                )
                if recorded is not None:
                    source_integrity[name] = current == recorded
        report["source_integrity"] = source_integrity
        if (
            not report["acceptance_unchanged"]
            or not report["fixture_unchanged"]
            or not all(source_integrity.values())
        ):
            report["status"] = "integrity_error"
        report_path = run_dir / "report.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tasks",
        default="sample,ledger,catalog,pagination",
        help="comma-separated task names",
    )
    parser.add_argument(
        "--methods",
        default="direct_upgrade,codemod,one_shot,agent",
        help="comma-separated methods",
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--model", default=None)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    args.tasks = [item.strip() for item in args.tasks.split(",") if item.strip()]
    args.methods = [item.strip() for item in args.methods.split(",") if item.strip()]
    unknown_tasks = set(args.tasks) - set(TASKS)
    if unknown_tasks:
        parser.error(f"unknown tasks: {sorted(unknown_tasks)}")
    model_methods = {"one_shot", *AGENT_METHODS}
    allowed_methods = DETERMINISTIC_METHODS | model_methods
    unknown_methods = set(args.methods) - allowed_methods
    if unknown_methods:
        parser.error(f"unknown methods: {sorted(unknown_methods)}")
    if "reference_patch" in args.methods:
        missing_references = [name for name in args.tasks if TASKS[name].reference_patch is None]
        if missing_references:
            parser.error(f"no reference patch registered for: {', '.join(missing_references)}")
    if args.repeats < 1:
        parser.error("--repeats must be >= 1")
    if (
        model_methods.intersection(args.methods)
        and not os.environ.get("DEEPSEEK_API_KEY", "").strip()
    ):
        parser.error("DEEPSEEK_API_KEY is required for model-based methods")
    report = run_experiment(args)
    verified = report["status"] == "completed" and all(
        run["passed"]
        for run in report["runs"]
        if run["method"] in {"source_baseline", "reference_patch"}
    )
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
