"""Graph and runner tests using a scripted model and validation runner."""

import json
from pathlib import Path

import httpx
import pytest
from openai import APITimeoutError
from pydantic import ValidationError

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.graph import (
    PLAN_INSTRUCTION,
    SYSTEM_PROMPT,
    ConfirmationDecision,
    _shrink_messages,
)
from migration_agent.agent.model import (
    DeepSeekChatModel,
    ModelConfig,
    ModelConnectionError,
    ModelError,
    ModelReply,
    TokenUsage,
    ToolCall,
)
from migration_agent.agent.runner import (
    AgentRunConfig,
    _source_fingerprint,
    _source_hashes,
    run_agent,
    run_config_payload,
)
from migration_agent.agent.toolbox import Toolbox, _bounded_tool_text
from migration_agent.agent.trace import TraceRecorder
from migration_agent.agent.validation import ValidationConfig, ValidationOutcome
from migration_agent.tools import ToolError, capture_snapshot, load_snapshot

PATCH = """--- a/app.py
+++ b/app.py
@@ -1 +1 @@
-value = 1
+value = 2
"""

REPAIR_PATCH = """--- a/app.py
+++ b/app.py
@@ -1 +1 @@
-value = 2
+value = 3
"""


class ScriptedModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def complete(self, messages, tools=None):
        self.requests.append({"messages": list(messages), "tools": tools})
        if not self.replies:
            raise AssertionError("The scripted model has no reply left.")
        return self.replies.pop(0)


class ScriptedValidation:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, repository, artifacts_dir):
        self.calls += 1
        if not self.outcomes:
            return ValidationOutcome(True, 0, False, "passed", "", mode="host")
        return self.outcomes.pop(0)


def _plan_reply():
    plan = {
        "summary": "Change the value assignment.",
        "files": ["app.py"],
        "steps": ["Replace the value."],
        "validation": "Run the registered acceptance command.",
        "risks": [],
    }
    return ModelReply(
        content=None,
        tool_calls=(ToolCall("plan-1", "submit_plan", json.dumps(plan)),),
        usage=TokenUsage(10, 5, 15),
    )


def _patch_reply(patch, call_id="patch-1"):
    return ModelReply(
        content=None,
        tool_calls=(ToolCall(call_id, "apply_patch", json.dumps({"patch": patch})),),
        usage=TokenUsage(10, 5, 15),
    )


def _read_reply(path: str, call_id: str, max_bytes: int = 200_000):
    return ModelReply(
        content=None,
        tool_calls=(
            ToolCall(
                call_id,
                "read_file",
                json.dumps({"path": path, "max_bytes": max_bytes}),
            ),
        ),
        usage=TokenUsage(10, 5, 15),
    )


def _replace_reply(path: str, old: str, new: str):
    return ModelReply(
        content=None,
        tool_calls=(
            ToolCall(
                "replace-1",
                "replace_text",
                json.dumps({"path": path, "old": old, "new": new}),
            ),
        ),
        usage=TokenUsage(10, 5, 15),
    )


def _done_reply():
    return ModelReply(content="Migration complete.", usage=TokenUsage(5, 1, 6))


def _setup(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_bytes(b"value = 1\n")
    contract = tmp_path / "test_contract.py"
    contract.write_text(
        "def test_value():\n    assert True\n",
        encoding="utf-8",
    )
    return source, contract


def _config(tmp_path: Path, source: Path, contract: Path, **kwargs) -> AgentRunConfig:
    return AgentRunConfig(
        source=source,
        workspace_root=tmp_path / "tasks",
        acceptance=contract,
        validation_mode=kwargs.pop("validation_mode", "host"),
        target_project=kwargs.pop("target_project", tmp_path / "target"),
        budget=kwargs.pop("budget", AgentBudget()),
        auto_confirm=False,
        **kwargs,
    )


def test_system_prompt_forbids_debug_scaffolding():
    assert "Do not add debug code" in SYSTEM_PROMPT
    assert "acceptance contract is the definition of done" in SYSTEM_PROMPT


def test_plan_instruction_requires_simplified_chinese():
    assert "简体中文" in PLAN_INSTRUCTION
    assert "Simplified Chinese" in PLAN_INSTRUCTION


def test_confirmation_decision_is_strict():
    assert ConfirmationDecision(approved=True).approved is True
    for invalid in (
        {"approved": "yes"},
        {},
        {"approved": True, "extra": 1},
    ):
        with pytest.raises(ValidationError):
            ConfirmationDecision.model_validate(invalid)


def test_run_config_payload_excludes_secrets(tmp_path: Path):
    source, contract = _setup(tmp_path)
    config = _config(
        tmp_path,
        source,
        contract,
        model_name="deepseek-flash",
        base_url="https://api.deepseek.com",
        timeout_seconds=42.0,
        max_context_files=3,
        max_context_bytes=1_000,
    )

    payload = run_config_payload(config)

    assert payload == {
        "schema_version": 1,
        "timeout_seconds": 42.0,
        "max_context_files": 3,
        "max_context_bytes": 1_000,
        "model_name": "deepseek-flash",
        "base_url": "https://api.deepseek.com",
    }
    assert "api_key" not in json.dumps(payload).lower()


def test_agent_plans_patches_and_verifies(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation(
        [ValidationOutcome(True, 0, False, "1 passed", "", mode="host")]
    )
    model = ScriptedModel([_plan_reply(), _patch_reply(PATCH), _done_reply()])

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["stop_reason"] == "validation_passed"
    assert result["source_unchanged"] is True
    assert result["changed_files"] == ["app.py"]
    assert result["plan"]["summary"] == "Change the value assignment."
    assert result["acceptance"].startswith("host target")
    assert result["checkpoint"]
    repository = Path(result["repository"])
    assert (repository / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    assert (source / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    assert validation.calls == 1
    assert Path(result["trace"]).is_file()
    assert Path(result["result"]).is_file()
    trace = json.loads(Path(result["trace"]).read_text(encoding="utf-8"))
    events = [event["event"] for event in trace["events"]]
    assert "plan" in events
    assert "confirmation" in events
    assert "validation" in events
    assert "run_end" in events


def test_agent_prompt_records_scope_core_files_and_provided_context(tmp_path: Path):
    source = tmp_path / "source"
    (source / "fastapi_pagination").mkdir(parents=True)
    (source / "fastapi_pagination" / "api.py").write_text("value = 1\n", encoding="utf-8")
    (source / "examples").mkdir()
    (source / "examples" / "demo.py").write_text("value = 9\n", encoding="utf-8")
    contract = tmp_path / "test_contract.py"
    contract.write_text("def test_value():\n    assert True\n", encoding="utf-8")
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    patch = (
        "--- a/fastapi_pagination/api.py\n"
        "+++ b/fastapi_pagination/api.py\n"
        "@@ -1 +1 @@\n"
        "-value = 1\n"
        "+value = 2\n"
    )
    model = ScriptedModel([_plan_reply(), _patch_reply(patch), _done_reply()])

    result = run_agent(
        _config(
            tmp_path,
            source,
            contract,
            scope_include=("fastapi_pagination/**",),
            scope_exclude=("examples/**",),
            core_files=("fastapi_pagination/api.py",),
            source_commit="9c47b84",
        ),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["scope"] == {
        "include": ["fastapi_pagination/**"],
        "exclude": ["examples/**"],
    }
    assert result["core_files"] == ["fastapi_pagination/api.py"]
    assert result["changed_files"] == ["fastapi_pagination/api.py"]
    prompt = model.requests[0]["messages"][1]["content"]
    assert "Files already provided in full: fastapi_pagination/api.py" in prompt
    assert "Registered scope" in prompt
    metadata = json.loads(
        (Path(result["task_directory"]) / "task.json").read_text(encoding="utf-8")
    )
    assert metadata["scope"]["include"] == ["fastapi_pagination/**"]
    assert metadata["core_files"] == ["fastapi_pagination/api.py"]
    assert metadata["source_commit"] == "9c47b84"
    assert metadata["copy_mode"] == "full"


def test_model_config_defaults_to_three_retries(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.delenv("DEEPSEEK_MAX_RETRIES", raising=False)

    config = ModelConfig.from_env()
    model = DeepSeekChatModel(config)

    assert config.max_retries == 3
    assert model.max_retries == 3
    assert model._client.max_retries == 3

    monkeypatch.setenv("DEEPSEEK_MAX_RETRIES", "4")
    assert ModelConfig.from_env().max_retries == 4

    monkeypatch.setenv("DEEPSEEK_MAX_RETRIES", "99")
    with pytest.raises(ModelError):
        ModelConfig.from_env()


def test_model_client_marks_connection_timeout_as_resumable(monkeypatch):
    model = DeepSeekChatModel(ModelConfig(api_key="test-key"))

    def timeout(**_request):
        raise APITimeoutError(request=httpx.Request("POST", "https://example.com"))

    monkeypatch.setattr(model._client.chat.completions, "create", timeout)
    with pytest.raises(ModelConnectionError, match="APITimeoutError"):
        model.complete([])


def test_source_fingerprint_reports_unreadable_files(tmp_path: Path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_bytes(b"value = 1\n")
    (source / "bad.txt").write_bytes(b"bad\n")
    original_read = Path.read_bytes

    def fake_read(path):
        if path.name == "bad.txt":
            raise OSError("denied")
        return original_read(path)

    monkeypatch.setattr(Path, "read_bytes", fake_read)
    hashes, errors = _source_fingerprint(source)

    assert "app.py" in hashes
    assert "bad.txt" in errors


def test_toolbox_run_tests_uses_injected_validation(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_bytes(b"value = 1\n")
    called = []

    def fake_validation(repository, artifacts_dir):
        called.append((repository, artifacts_dir))
        return ValidationOutcome(True, 0, False, "passed", "", mode="host")

    toolbox = Toolbox(
        source,
        ValidationConfig(mode="host", target_project=tmp_path),
        tmp_path / "artifacts",
        capture_snapshot(source),
        TraceRecorder(),
        validate=fake_validation,
    )

    payload = json.loads(toolbox.execute("run_tests", "{}"))

    assert payload["ok"] is True
    assert payload["data"]["passed"] is True
    assert called


def test_toolbox_trace_summarizes_large_arguments(tmp_path: Path):
    source = tmp_path / "repo"
    source.mkdir()
    (source / ".git").mkdir()
    (tmp_path / "task.json").write_text('{"task_id":"test"}', encoding="utf-8")
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    trace = TraceRecorder()
    toolbox = Toolbox(
        source,
        ValidationConfig(mode="host", target_project=tmp_path),
        tmp_path / "artifacts",
        capture_snapshot(source),
        trace,
    )
    old = "value = 1"
    new = "x" * 1000

    payload = json.loads(
        toolbox.execute(
            "replace_text",
            json.dumps({"path": "app.py", "old": old, "new": new}),
        )
    )

    assert payload["ok"] is True
    trace_event = trace.events[-1]
    assert trace_event["event"] == "tool_call"
    arguments = trace_event["arguments"]
    assert arguments["path"] == "app.py"
    assert arguments["old_chars"] == len(old)
    assert arguments["new_chars"] == len(new)
    assert "old" not in arguments and "new" not in arguments
    assert "x" * 100 not in json.dumps(trace_event)

    long_query = "q" * 1_000
    summarized = toolbox._arguments_summary("search_text", {"query": long_query})
    assert summarized == {"query": "<1000 chars>"}


def test_toolbox_large_read_returns_valid_truncated_json(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "big.txt").write_bytes(b"x" * 120_000)
    toolbox = Toolbox(
        source,
        ValidationConfig(mode="host", target_project=tmp_path),
        tmp_path / "artifacts",
        capture_snapshot(source),
        TraceRecorder(),
    )

    text = toolbox.execute("read_file", json.dumps({"path": "big.txt", "max_bytes": 200_000}))

    payload = json.loads(text)
    assert payload["ok"] is True
    assert payload["truncated"] is True
    assert payload["data"]["content_truncated"] is True
    assert payload["data"]["next_offset"] is not None
    assert len(text) <= 20_000


def test_bounded_run_tests_result_is_valid_json():
    payload = {
        "tool": "run_tests",
        "ok": True,
        "data": {
            "passed": False,
            "returncode": 1,
            "timed_out": False,
            "stdout": "x" * 50_000,
            "stderr": "y" * 50_000,
            "artifact_directory": None,
            "mode": "host",
            "stripped_infrastructure": [],
        },
        "error": None,
        "schema_version": 1,
    }

    text, truncated = _bounded_tool_text("run_tests", payload)

    parsed = json.loads(text)
    assert truncated is True
    assert parsed["ok"] is True
    assert parsed["truncated"] is True
    assert parsed["data"]["stdout_truncated"] is True
    assert parsed["data"]["stderr_truncated"] is True
    assert len(text) <= 20_000


def test_agent_does_not_count_truncated_reads_as_failures(tmp_path: Path):
    source, contract = _setup(tmp_path)
    (source / "big.txt").write_bytes(b"x" * 120_000)
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    reads = tuple(
        ToolCall(
            f"read-{index}",
            "read_file",
            json.dumps({"path": "big.txt", "max_bytes": 200_000}),
        )
        for index in range(4)
    )
    model = ScriptedModel(
        [
            _plan_reply(),
            ModelReply(content=None, tool_calls=reads, usage=TokenUsage(10, 5, 15)),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["usage"]["tool_calls"] == 4


def test_agent_uses_replace_text_for_small_edits(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    model = ScriptedModel(
        [
            _plan_reply(),
            _replace_reply("app.py", "value = 1\n", "value = 2\n"),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["changed_files"] == ["app.py"]
    repository = Path(result["repository"])
    assert (repository / "app.py").read_text(encoding="utf-8") == "value = 2\n"
    assert (source / "app.py").read_text(encoding="utf-8") == "value = 1\n"


def test_runner_reports_tool_error_as_workflow_error(tmp_path: Path, monkeypatch):
    source, contract = _setup(tmp_path)

    def boom(*args, **kwargs):
        raise ToolError("file_limit", "too many files")

    monkeypatch.setattr("migration_agent.agent.runner.capture_snapshot", boom)
    result = run_agent(
        _config(tmp_path, source, contract),
        model=ScriptedModel([]),
        confirm=lambda plan: True,
        validation_runner=ScriptedValidation([]),
    )

    assert result["status"] == "workflow_error"
    assert result["error_code"] == "file_limit"
    assert "too many files" in result["error"]


def test_agent_stops_when_plan_is_rejected(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([])
    model = ScriptedModel([_plan_reply()])

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: False,
        validation_runner=validation,
    )

    assert result["status"] == "plan_rejected"
    assert result["confirmed"] is False
    assert validation.calls == 0
    repository = Path(result["repository"])
    assert (repository / "app.py").read_text(encoding="utf-8") == "value = 1\n"


def test_agent_pauses_at_confirmation_interrupt(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([])
    model = ScriptedModel([_plan_reply()])

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        validation_runner=validation,
        stop_at_confirmation=True,
    )

    assert result["status"] == "awaiting_confirmation"
    assert result["stop_reason"] == "awaiting_confirmation"
    assert result["confirmed"] is False
    assert result["plan"] is not None
    assert result["thread_id"]
    assert validation.calls == 0
    assert result["start_checkpoint"]
    repository = Path(result["repository"])
    assert (repository / "app.py").read_text(encoding="utf-8") == "value = 1\n"
    snapshot_path = Path(result["task_directory"]) / "artifacts" / "initial-snapshot.json"
    assert snapshot_path.is_file()
    assert load_snapshot(snapshot_path).contents["app.py"] == b"value = 1\n"


def test_agent_stops_before_model_call_when_budget_is_exhausted(tmp_path: Path):
    source, contract = _setup(tmp_path)
    model = ScriptedModel([])

    result = run_agent(
        _config(
            tmp_path,
            source,
            contract,
            budget=AgentBudget(max_model_calls=0),
        ),
        model=model,
        confirm=lambda plan: True,
        validation_runner=ScriptedValidation([]),
    )

    assert result["status"] == "budget_exhausted"
    assert result["stop_reason"] == "model_call_limit"
    assert model.requests == []


def test_agent_repairs_after_failed_validation(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation(
        [
            ValidationOutcome(False, 1, False, "failed", "assertion", mode="host"),
            ValidationOutcome(True, 0, False, "passed", "", mode="host"),
        ]
    )
    model = ScriptedModel(
        [
            _plan_reply(),
            _patch_reply(PATCH, "patch-1"),
            _done_reply(),
            _patch_reply(REPAIR_PATCH, "patch-2"),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(
            tmp_path,
            source,
            contract,
            budget=AgentBudget(max_repair_rounds=1),
        ),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["repair_round"] == 1
    assert validation.calls == 2
    repository = Path(result["repository"])
    assert (repository / "app.py").read_text(encoding="utf-8") == "value = 3\n"


def test_agent_reports_validation_infrastructure_failure_without_repair(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation(
        [
            ValidationOutcome(
                False,
                None,
                False,
                "",
                "Docker CLI is not installed or is not on PATH",
                mode="docker",
                error_code="docker_unavailable",
            )
        ]
    )
    model = ScriptedModel([_plan_reply(), _patch_reply(PATCH), _done_reply()])

    result = run_agent(
        _config(
            tmp_path,
            source,
            contract,
            validation_mode="docker",
            target_project=None,
        ),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "validation_error"
    assert result["stop_reason"] == "validation_error"
    assert result["error"] == "Docker CLI is not installed or is not on PATH"
    assert validation.calls == 1
    assert result["usage"]["model_calls"] == 3


def test_agent_reports_validation_timeout_without_repair(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation(
        [ValidationOutcome(False, 1, True, "", "acceptance timed out", mode="host")]
    )
    model = ScriptedModel([_plan_reply(), _patch_reply(PATCH), _done_reply()])

    result = run_agent(
        _config(tmp_path, source, contract, budget=AgentBudget(max_repair_rounds=2)),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "validation_error"
    assert result["stop_reason"] == "validation_timeout"
    assert result["validation"]["timed_out"] is True
    assert validation.calls == 1
    assert result["usage"]["model_calls"] == 3


def test_agent_stops_after_repeated_tool_failures(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation(
        [ValidationOutcome(False, 1, False, "failed", "still broken", mode="host")]
    )
    model = ScriptedModel(
        [
            _plan_reply(),
            _patch_reply("not a unified diff", "bad-1"),
            _patch_reply("not a unified diff", "bad-2"),
            _patch_reply("not a unified diff", "bad-3"),
            _patch_reply("not a unified diff", "bad-4"),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract, budget=AgentBudget(max_tool_failures=4)),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "tool_failure"
    assert result["stop_reason"] == "tool_failure_limit"
    assert result["usage"]["model_calls"] == 5
    assert result["usage"]["tool_calls"] == 4
    assert validation.calls == 1


def test_agent_stops_after_repeated_identical_tool_calls(tmp_path: Path):
    """A stuck agent re-reading the same file is stopped before the tool budget burns out."""
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([])
    model = ScriptedModel(
        [
            _plan_reply(),
            _read_reply("app.py", "read-1"),
            _read_reply("app.py", "read-2"),
            _read_reply("app.py", "read-3"),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "tool_loop"
    assert result["stop_reason"] == "tool_loop_limit"
    # 3rd identical read is refused before execution; only the first two run.
    assert result["usage"]["tool_calls"] == 2
    assert result["usage"]["model_calls"] == 4
    assert validation.calls == 1


def test_different_tool_calls_reset_repeat_streak(tmp_path: Path):
    """Alternating tools are not a loop even if each repeats within the window."""
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([])
    model = ScriptedModel(
        [
            _plan_reply(),
            _read_reply("app.py", "r1"),
            _read_reply("README.md", "r2"),
            _read_reply("app.py", "r3"),
            _read_reply("README.md", "r4"),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["stop_reason"] == "validation_passed"
    assert result["usage"]["tool_calls"] == 4


def test_missing_path_probes_do_not_consume_tool_failure_budget(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    missing_reads = [
        ToolCall(
            f"missing-{index}",
            "read_file",
            json.dumps({"path": f"missing-{index}.txt"}),
        )
        for index in range(4)
    ]
    model = ScriptedModel(
        [
            _plan_reply(),
            ModelReply(
                content=None,
                tool_calls=tuple(missing_reads),
                usage=TokenUsage(10, 5, 15),
            ),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["usage"]["tool_calls"] == 4


def test_successful_tool_call_resets_consecutive_failures(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    model = ScriptedModel(
        [
            _plan_reply(),
            _patch_reply("not a unified diff", "bad-1"),
            ModelReply(
                content=None,
                tool_calls=(ToolCall("read-1", "read_file", json.dumps({"path": "app.py"})),),
                usage=TokenUsage(10, 5, 15),
            ),
            _patch_reply("not a unified diff", "bad-2"),
            _patch_reply("not a unified diff", "bad-3"),
            _patch_reply("not a unified diff", "bad-4"),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert result["usage"]["tool_calls"] == 5


def test_truncated_plan_replies_with_tool_error_and_retries(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    truncated = ModelReply(
        content=None,
        tool_calls=(ToolCall("truncated-plan", "submit_plan", "{}"),),
        usage=TokenUsage(10, 5, 15),
        finish_reason="length",
    )
    model = ScriptedModel([truncated, _plan_reply(), _patch_reply(PATCH), _done_reply()])

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert any(
        message.get("role") == "tool" and "output_truncated" in str(message.get("content"))
        for message in model.requests[1]["messages"]
    )
    trace = json.loads(Path(result["trace"]).read_text(encoding="utf-8"))
    assert any(event["event"] == "model_truncated" for event in trace["events"])


def test_truncated_execute_reply_does_not_run_tool_calls(tmp_path: Path):
    source, contract = _setup(tmp_path)
    validation = ScriptedValidation([ValidationOutcome(True, 0, False, "passed", "", mode="host")])
    truncated = ModelReply(
        content=None,
        tool_calls=(ToolCall("truncated-patch", "apply_patch", "{}"),),
        usage=TokenUsage(10, 5, 15),
        finish_reason="length",
    )
    model = ScriptedModel(
        [
            _plan_reply(),
            truncated,
            _patch_reply(PATCH),
            _done_reply(),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=validation,
    )

    assert result["status"] == "success"
    assert any(
        message.get("role") == "tool" and "output_truncated" in str(message.get("content"))
        for message in model.requests[2]["messages"]
    )
    trace = json.loads(Path(result["trace"]).read_text(encoding="utf-8"))
    assert any(event["event"] == "model_truncated" for event in trace["events"])
    assert result["usage"]["tool_calls"] == 1


def test_shrink_messages_never_grows_short_tool_results():
    messages = [
        {"role": "system", "content": "x" * 10},
        {"role": "tool", "tool_call_id": "1", "content": '{"ok": true}'},
    ]

    shrunk, omitted, over_limit = _shrink_messages(messages, 20)

    assert shrunk[1]["content"] == '{"ok": true}'
    assert omitted == 0
    assert over_limit is True


def test_shrink_messages_replaces_long_tool_results():
    messages = [{"role": "tool", "tool_call_id": "1", "content": "x" * 100}]

    shrunk, omitted, over_limit = _shrink_messages(messages, 60)

    assert "omitted" in shrunk[0]["content"]
    assert "re-read" in shrunk[0]["content"]
    assert omitted == 1
    assert over_limit is False


def test_shrink_messages_keeps_precise_reread_reference():
    messages = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": '{"path": "src/app.py"}',
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "file contents " * 20},
    ]

    shrunk, omitted, _ = _shrink_messages(messages, 60)

    assert omitted == 1
    assert "read_file" in shrunk[1]["content"]
    assert "src/app.py" in shrunk[1]["content"]
    assert "re-read" in shrunk[1]["content"]


def test_agent_stops_before_model_when_context_cannot_fit(tmp_path: Path):
    source, contract = _setup(tmp_path)
    model = ScriptedModel([])

    result = run_agent(
        _config(
            tmp_path,
            source,
            contract,
            budget=AgentBudget(max_context_chars=1_000),
        ),
        model=model,
        confirm=lambda plan: True,
        validation_runner=ScriptedValidation([]),
    )

    assert result["status"] == "context_limit"
    assert result["stop_reason"] == "context_limit"
    assert model.requests == []


def test_agent_reports_internal_errors_separately(tmp_path: Path, monkeypatch):
    source, contract = _setup(tmp_path)

    def boom(*args, **kwargs):
        raise KeyError("boom")

    monkeypatch.setattr("migration_agent.agent.runner.select_context", boom)

    result = run_agent(
        _config(tmp_path, source, contract),
        model=ScriptedModel([]),
        confirm=lambda plan: True,
        validation_runner=ScriptedValidation([]),
    )

    assert result["status"] == "internal_error"
    assert result["stop_reason"] == "internal_error"
    trace = json.loads(Path(result["trace"]).read_text(encoding="utf-8"))
    internal = [event for event in trace["events"] if event["event"] == "internal_error"]
    assert internal
    assert "KeyError" in internal[0]["message"]
    assert "traceback" in internal[0]


def test_source_hashes_cover_non_python_files(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    (source / "notes.txt").write_text("notes\n", encoding="utf-8")
    (source / ".venv").mkdir()
    (source / ".venv" / "ignored.txt").write_text("ignored\n", encoding="utf-8")

    hashes = _source_hashes(source)

    assert "app.py" in hashes
    assert "notes.txt" in hashes
    assert ".venv/ignored.txt" not in hashes


def test_agent_reports_model_format_error(tmp_path: Path):
    source, contract = _setup(tmp_path)
    model = ScriptedModel(
        [
            ModelReply(content="I will not use a tool.", usage=TokenUsage(3, 1, 4)),
            ModelReply(content="Still not using a tool.", usage=TokenUsage(3, 1, 4)),
        ]
    )

    result = run_agent(
        _config(tmp_path, source, contract),
        model=model,
        confirm=lambda plan: True,
        validation_runner=ScriptedValidation([]),
    )

    assert result["status"] == "model_format_error"
    assert result["stop_reason"] == "plan_format_error"
