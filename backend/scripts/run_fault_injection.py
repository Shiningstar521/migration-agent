"""Run real-process fault-injection experiments for stage 6.5.

Requires the local Redis broker and the PostgreSQL URL in the environment
(launch with ``uv run --locked --env-file .env python scripts/run_fault_injection.py``).
Each mode runs a real Celery solo worker in a child process, kills that process
at a chosen injection point with ``os._exit``, lets the lease expire, then
starts a new worker, triggers ``reconcile_runs`` and verifies recovery.

The model is deterministic (replies stored in the experiment directory) while
Redis, Celery, PostgreSQL, the task workspace and the independent acceptance
contract are real.  Secrets are never written to the result file.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fault_worker import FileScriptedModel

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService
from migration_agent.storage import RunStatus, TaskRepository, open_database
from migration_agent.worker.celery_app import (
    QUEUE_MAINTENANCE,
    QUEUE_RESUME,
    QUEUE_START,
    TASK_EXECUTE_RESUME,
    TASK_EXECUTE_START,
    TASK_RECONCILE,
    create_celery_app,
    redis_url_from_env,
)

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = BACKEND / "benchmarks/pydantic-v2/source"
CONTRACT = BACKEND / "benchmarks/pydantic-v2/acceptance/test_sample_contract.py"
TARGET = BACKEND / "benchmarks/pydantic-v2/environments/target"
PATCH = (BACKEND / "benchmarks/pydantic-v2/fault-injection/migration.patch").read_text(
    encoding="utf-8"
)
WORK = BACKEND / "work/fault-injection"
OUTPUT = BACKEND.parent / "docs/阶段6/故障注入验收结果.json"
EVIDENCE_DIR = BACKEND.parent / "docs/阶段6/故障注入证据"
MODES = ("before_tool", "after_tool", "after_checkpoint")
TERMINAL = {RunStatus.SUCCEEDED.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value}


def _plan_reply() -> dict[str, Any]:
    plan = {
        "summary": "Migrate the sample app to Pydantic v2.",
        "files": ["sample_app/models.py", "sample_app/service.py"],
        "steps": ["Apply the prepared unified diff."],
        "validation": "Run the registered acceptance contract.",
        "risks": [],
    }
    return {
        "content": None,
        "tool_calls": [
            {
                "id": "plan-1",
                "name": "submit_plan",
                "arguments": json.dumps(plan),
            }
        ],
        "usage": [5, 2, 7],
    }


def _patch_reply(call_id: str = "patch-1") -> dict[str, Any]:
    return {
        "content": None,
        "tool_calls": [
            {"id": call_id, "name": "apply_patch", "arguments": json.dumps({"patch": PATCH})}
        ],
        "usage": [5, 2, 7],
    }


_DONE_REPLY = {"content": "Migration complete.", "tool_calls": [], "usage": [3, 1, 4]}
REPLIES = {
    "before_tool": [_plan_reply(), _patch_reply("patch-1"), _patch_reply("patch-2"), _DONE_REPLY],
    "after_tool": [_plan_reply(), _patch_reply("patch-1"), _patch_reply("patch-2"), _DONE_REPLY],
    "after_checkpoint": [_plan_reply(), _patch_reply(), _DONE_REPLY],
}


def _sanitize_text(text: str) -> str:
    replacements = (
        (str(BACKEND), "<backend>"),
        (str(BACKEND.parent), "<project>"),
        (str(BACKEND).replace("\\", "/"), "<backend>"),
        (str(BACKEND.parent).replace("\\", "/"), "<project>"),
        (socket.gethostname(), "<host>"),
    )
    for needle, replacement in replacements:
        if needle:
            text = text.replace(needle, replacement)
    text = re.sub(r"redis://[^\s]+", "redis://<broker>", text)
    text = re.sub(r"[A-Za-z]:\\[^\s\"'<>]+", "<local-path>", text)
    return text


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return _sanitize_text(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _sanitize_value(item) for key, item in value.items()}
    return value


def _write_evidence(
    mode: str, directory: Path, validation: dict[str, Any], evidence_dir: Path
) -> dict[str, str]:
    target = evidence_dir / mode
    path_root = BACKEND.parent if evidence_dir == EVIDENCE_DIR else evidence_dir.parent
    target.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for key, filename in (("crash", "worker-crash.log"), ("recovery", "worker-recovery.log")):
        source = directory / filename
        if source.is_file():
            sanitized = _sanitize_text(source.read_text(encoding="utf-8", errors="replace"))
            destination = target / filename
            destination.write_text(sanitized.rstrip() + "\n", encoding="utf-8")
            paths[key] = destination.relative_to(path_root).as_posix()
    validation_payload = {
        "passed": validation.get("passed"),
        "returncode": validation.get("returncode"),
        "timed_out": validation.get("timed_out"),
        "mode": validation.get("mode"),
        "stdout": _sanitize_text(str(validation.get("stdout", ""))),
        "stderr": _sanitize_text(str(validation.get("stderr", ""))),
        "stripped_infrastructure": _sanitize_value(
            list(validation.get("stripped_infrastructure") or ())
        ),
    }
    validation_path = target / "validation.json"
    validation_path.write_text(
        json.dumps(validation_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    paths["validation"] = validation_path.relative_to(path_root).as_posix()
    return paths


def _wait_for(check: Callable[[], Any], timeout: float, label: str) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value is not None:
            return value
        time.sleep(0.25)
    raise TimeoutError(f"timed out waiting for {label}")


def _start_worker(
    mode: str, replies: Path, state: Path, log: Path, lease: float
) -> subprocess.Popen:
    command = [
        sys.executable,
        str(BACKEND / "scripts/fault_worker.py"),
        "--mode",
        mode,
        "--replies",
        str(replies),
        "--state",
        str(state),
        "--lease",
        str(lease),
        "--heartbeat",
        str(lease / 4),
    ]
    with log.open("ab") as handle:
        return subprocess.Popen(
            command, cwd=BACKEND, env=os.environ.copy(), stdout=handle, stderr=handle
        )


def _git_dirty(workspace: Path) -> bool:
    result = subprocess.run(
        ["git", "-C", str(workspace), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
        text=True,
        check=True,
    )
    return bool(result.stdout.strip())


def _service_state(workspace: Path) -> str:
    text = (workspace / "sample_app/service.py").read_text(encoding="utf-8")
    return "migrated" if "model_validate" in text else "original"


def _event_summary(events: list) -> dict[str, Any]:
    types = [event.type for event in events]
    tool_results = [event.payload.get("ok") for event in events if event.type == "tool_call"]
    return {
        "types": types,
        "lease_expired": types.count("lease_expired"),
        "run_requeued": types.count("run_requeued"),
        "workspace_restored": types.count("workspace_restored"),
        "workspace_checkpoint": types.count("workspace_checkpoint"),
        "tool_results": tool_results,
    }


def run_mode(mode: str, *, lease: float = 6.0, evidence_dir: Path = EVIDENCE_DIR) -> dict[str, Any]:
    WORK.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=f"{mode}-", dir=WORK))
    replies_path = directory / "replies.json"
    state_path = directory / "model-state.json"
    replies_path.write_text(json.dumps(REPLIES[mode]), encoding="utf-8")
    state_path.write_text(json.dumps({"index": 0, "calls": 0}), encoding="utf-8")

    database = open_database()
    repository = TaskRepository(database.sessions)
    service = AgentService(repository, model=FileScriptedModel(replies_path, state_path))
    config = AgentRunConfig(
        source=SOURCE,
        workspace_root=directory / "tasks",
        acceptance=CONTRACT,
        validation_mode="host",
        target_project=TARGET,
        timeout_seconds=60.0,
        budget=AgentBudget(max_model_calls=10, max_tool_calls=10, max_seconds=120),
    )
    prepared = service.prepare_start(config)
    run_id = prepared["run_id"]
    app = create_celery_app()
    app.tasks[TASK_EXECUTE_START].apply_async(
        args=[run_id], task_id=f"start:{run_id}", queue=QUEUE_START
    )

    first_log = directory / "worker-crash.log"
    crashed_worker = _start_worker(mode, replies_path, state_path, first_log, lease)
    try:
        _wait_for(
            lambda: (
                repository.get_run(run_id).status
                if repository.get_run(run_id).status == RunStatus.AWAITING_CONFIRMATION.value
                else None
            ),
            60,
            "awaiting_confirmation",
        )
        service.request_confirmation(run_id, approved=True)
        app.tasks[TASK_EXECUTE_RESUME].apply_async(
            args=[run_id], task_id=f"resume:{run_id}", queue=QUEUE_RESUME
        )
        exit_code = crashed_worker.wait(timeout=90)
        crashed = repository.get_run(run_id)
        workspace = Path(crashed.workspace_path)
        intermediate = {
            "status": crashed.status,
            "worker_id_set": crashed.worker_id is not None,
            "service_state": _service_state(workspace),
            "git_dirty": _git_dirty(workspace),
        }
        lease_wait = max(
            0.5,
            (crashed.lease_expires_at - datetime.now(UTC)).total_seconds() + 0.5
            if crashed.lease_expires_at
            else 0.5,
        )
        time.sleep(min(lease_wait, 30))

        second_log = directory / "worker-recovery.log"
        recovered_worker = _start_worker("none", replies_path, state_path, second_log, lease)
        try:
            app.tasks[TASK_RECONCILE].apply_async(
                task_id=f"reconcile:{run_id}", queue=QUEUE_MAINTENANCE
            )
            final_status = _wait_for(
                lambda: (
                    repository.get_run(run_id).status
                    if repository.get_run(run_id).status in TERMINAL
                    else None
                ),
                120,
                "terminal run status",
            )
            run = repository.get_run(run_id)
            before_calls = json.loads(state_path.read_text(encoding="utf-8"))["calls"]
            duplicate_id = f"resume-dup:{run_id}"
            app.tasks[TASK_EXECUTE_RESUME].apply_async(
                args=[run_id], task_id=duplicate_id, queue=QUEUE_RESUME
            )
            completion = f"Task {TASK_EXECUTE_RESUME}[{duplicate_id}] succeeded"
            _wait_for(
                lambda: (
                    completion in second_log.read_text(encoding="utf-8", errors="replace") or None
                ),
                30,
                "duplicate delivery to complete",
            )
            after_calls = json.loads(state_path.read_text(encoding="utf-8"))["calls"]
            after_run = repository.get_run(run_id)
            result_data = json.loads(
                (workspace.parent / "artifacts/agent-result.json").read_text(encoding="utf-8")
            )
            validation = result_data.get("validation") or {}
            events = _event_summary(repository.list_events(run_id=run_id))
            head = subprocess.check_output(
                ["git", "-C", str(workspace), "rev-parse", "HEAD"], text=True
            ).strip()
            checkpoint_matches = head == run.result_checkpoint == result_data.get(
                "checkpoint"
            ) and not _git_dirty(workspace)
            evidence = _write_evidence(mode, directory, validation, evidence_dir)
            record = {
                "mode": mode,
                "run_id": run_id,
                "task_id": prepared["task_id"],
                "worker_exit_code": exit_code,
                "lease_wait_seconds": round(lease_wait, 2),
                "intermediate": intermediate,
                "final": {
                    "status": final_status,
                    "stop_reason": run.stop_reason,
                    "source_unchanged": run.source_unchanged,
                    "model_calls": before_calls,
                    "service_state": _service_state(workspace),
                    "changed_files": result_data.get("changed_files"),
                    "validation_passed": validation.get("passed"),
                    "validation_returncode": validation.get("returncode"),
                    "checkpoint_matches": checkpoint_matches,
                    "artifacts": sorted(item.kind for item in repository.list_artifacts(run.id)),
                    "events": events,
                },
                "duplicate_delivery": {
                    "status_after": after_run.status,
                    "model_calls_before": before_calls,
                    "model_calls_after": after_calls,
                    "no_op": after_run.status == final_status and after_calls == before_calls,
                },
                "passed": all(
                    (
                        exit_code == 137,
                        intermediate["service_state"]
                        == ("original" if mode == "before_tool" else "migrated"),
                        final_status == RunStatus.SUCCEEDED.value,
                        run.stop_reason == "validation_passed",
                        run.source_unchanged is True,
                        validation.get("passed") is True,
                        validation.get("returncode") == 0,
                        checkpoint_matches,
                        set(result_data.get("changed_files") or ())
                        == {"sample_app/models.py", "sample_app/service.py"},
                        events["types"].count("run_finished") == 1,
                        mode != "after_tool" or events["workspace_restored"] == 1,
                        before_calls == after_calls,
                        after_run.status == final_status,
                        intermediate["worker_id_set"],
                    )
                ),
                "evidence": evidence,
            }
        finally:
            recovered_worker.terminate()
            recovered_worker.wait(timeout=15)
    finally:
        if crashed_worker.poll() is None:
            crashed_worker.kill()
            crashed_worker.wait(timeout=15)
        database.engine.dispose()
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--lease", type=float, default=6.0)
    parser.add_argument("--output-dir", type=Path, help="write fresh evidence outside the archive")
    args = parser.parse_args()
    output = OUTPUT
    evidence_dir = EVIDENCE_DIR
    if args.output_dir is not None:
        output_dir = args.output_dir.resolve()
        output = output_dir / "result.json"
        evidence_dir = output_dir / "evidence"

    redis_url = redis_url_from_env()
    if not redis_url:
        raise SystemExit("MIGRATION_AGENT_REDIS_URL is not set; load backend/.env first")
    import redis

    client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        client.ping()
    finally:
        client.close()

    experiments = [
        run_mode(mode, lease=args.lease, evidence_dir=evidence_dir) for mode in args.modes
    ]
    result = {
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "broker": "local Redis, loopback only (URL not recorded)",
            "database": "PostgreSQL from MIGRATION_AGENT_DATABASE_URL (URL not recorded)",
            "worker": "real Celery 5.7 solo worker processes; first process os._exit(137)",
            "model": "deterministic file-backed replies shared across worker restarts",
            "acceptance": "real target environment pytest contract (test_sample_contract.py)",
            "injection_points": {
                "before_tool": "model reply received, apply_patch raises os._exit before effect",
                "after_tool": "apply_patch changed the workspace, graph checkpoint not written",
                "after_checkpoint": "execute checkpoint written, validation os._exit before running",
            },
        },
        "experiments": experiments,
        "summary": {
            "all_passed": all(item["passed"] for item in experiments),
            "modes": [item["mode"] for item in experiments],
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for item in experiments:
        print(
            f"{item['mode']}: passed={item['passed']} status={item['final']['status']} "
            f"restored={item['final']['events']['workspace_restored']} "
            f"model_calls={item['final']['model_calls']}"
        )
    print(f"result: {output}")
    return 0 if result["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
