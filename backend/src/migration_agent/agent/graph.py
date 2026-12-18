"""LangGraph nodes for plan, confirm, execute, verify and finalize."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict

from migration_agent.agent.budget import BudgetTracker
from migration_agent.agent.control import RunStopped
from migration_agent.agent.model import ChatModel, ModelConnectionError, ModelError, ModelReply
from migration_agent.agent.state import AgentState
from migration_agent.agent.toolbox import SUBMIT_PLAN_SCHEMA, Toolbox
from migration_agent.agent.trace import TraceRecorder
from migration_agent.agent.validation import ValidationOutcome, ValidationRunner
from migration_agent.tools import create_checkpoint, generate_diff

OMITTED_TOOL_RESULT = "[earlier tool result omitted to bound context]"
# Read-only tools and acceptance runs are the realistic loop sources; mutating
# tools are left to the tool-failure budget so patch retries still work.
LOOP_TRACKED_TOOLS = frozenset({"read_file", "list_files", "search_text", "run_tests"})


def _tool_reference(call_id: str, refs: dict[str, tuple[str, str]]) -> str:
    """Build a precise, re-readable placeholder for an omitted tool result.

    File content is still on disk in the task repository, so keeping the tool
    name and target path lets the agent re-read exactly what was dropped.
    """
    name, arguments = refs.get(call_id, ("tool", ""))
    detail = ""
    try:
        parsed = json.loads(arguments) if arguments else {}
        if isinstance(parsed, dict):
            target = parsed.get("path") or parsed.get("pattern") or parsed.get("query")
            if target:
                detail = f" ({target})"
    except (ValueError, TypeError):
        pass
    return f"[{name} result omitted; re-read{detail} with the same tool if needed]"


SYSTEM_PROMPT = """You are a careful dependency migration agent working on a disposable task copy.

Your job is to migrate a Python repository from the source dependency/API version to the
target version while preserving its business behavior. The first version targets Pydantic
V1 to V2, but the general rules apply to other dependency upgrades.

Rules:
- Work only inside the task repository. Never modify files outside it.
- First call submit_plan. Do not edit files before the plan is approved.
- The selected source files are already included in the context. Use them first; call
  list_files/read_file/search_text only when the context is insufficient. Do not re-read
  a provided file unless a patch failed or you need lines that were not shown. Never use
  search_text with a single "." as a directory listing.
- Only modify files inside the registered task scope. Out-of-scope patches are rejected.
- Prefer replace_text for small exact edits: copy old exactly from the provided context
  or read_file. Use apply_patch only for multi-hunk changes; it must use --- a/ and +++ b/
  headers, @@ -start,count +start,count @@, and exact context lines.
- Do not modify acceptance tests or unrelated files.
- Use run_tests to check the registered external acceptance command.
- Do not add debug code, print statements, self-checks, or temporary test scaffolding to
  the repository. Remove temporary instrumentation before stopping. The registered
  acceptance contract is the definition of done; do not add extra self-checks or optional
  test clients.
- If a tool returns an error, adapt your approach instead of repeating the same call.
- When you believe the migration is complete, stop calling tools. The system will run
  the independent acceptance command with a fresh copy of the contract.
"""


PLAN_INSTRUCTION = """Submit your migration plan now using the submit_plan tool.
Describe the files you will change, the concrete migration steps, the validation command,
and the main risks. The selected files are already in context; inspect only missing files.
Do not edit any file yet.
Write all natural-language fields (summary, steps, validation, risks) in Simplified Chinese
(简体中文). Keep file paths, commands, tool names and code identifiers in their original form."""


class ConfirmationDecision(BaseModel):
    """Strict schema for the human confirmation resume value."""

    model_config = ConfigDict(strict=True, extra="forbid")

    approved: bool


@dataclass
class AgentDependencies:
    model: ChatModel
    toolbox: Toolbox
    validate: ValidationRunner
    budget: BudgetTracker
    trace: TraceRecorder
    artifacts_dir: Path
    stop_check: Callable[[], str | None] | None = None
    allow_model_resume: bool = False


def _check_stop(deps: AgentDependencies) -> None:
    if deps.stop_check is None:
        return
    reason = deps.stop_check()
    if reason is not None:
        deps.trace.record("run_stopped", reason=reason)
        raise RunStopped(reason)


def initial_state(messages: list[dict[str, Any]]) -> AgentState:
    return {
        "messages": messages,
        "plan": None,
        "confirmed": False,
        "repair_round": 0,
        "status": "starting",
        "stop_reason": None,
        "validation": None,
        "diff": None,
        "checkpoint": None,
        "workspace_checkpoint": None,
        "tool_failures": 0,
        "repeated_call_signature": None,
        "repeated_call_count": 0,
        "error": None,
    }


def _assistant_message(reply: ModelReply) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": reply.content or ""}
    if reply.tool_calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in reply.tool_calls
        ]
    return message


def _tool_message(call_id: str, content: str) -> dict[str, Any]:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def _call_signature(name: str, arguments: Any) -> str:
    """Stable signature for detecting an agent stuck repeating the same tool call."""
    try:
        canonical = json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        canonical = str(arguments)
    return f"{name}:{canonical}"


def _tool_error(call_id: str, code: str, message: str) -> dict[str, Any]:
    return _tool_message(
        call_id,
        json.dumps(
            {"ok": False, "error": {"code": code, "message": message}},
            ensure_ascii=False,
        ),
    )


def _parse_plan(raw_arguments: str) -> dict[str, Any]:
    try:
        plan = json.loads(raw_arguments or "{}")
    except json.JSONDecodeError as error:
        raise ValueError(f"plan arguments are not JSON: {error}") from error
    if not isinstance(plan, dict):
        raise ValueError("plan arguments must be a JSON object.")
    required_strings = ("summary", "validation")
    for key in required_strings:
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            raise ValueError(f"plan.{key} must be a non-empty string.")
    for key in ("files", "steps"):
        value = plan.get(key)
        if (
            not isinstance(value, list)
            or not value
            or not all(isinstance(item, str) and item.strip() for item in value)
        ):
            raise ValueError(f"plan.{key} must be a non-empty array of strings.")
    risks = plan.get("risks", [])
    if not isinstance(risks, list) or not all(isinstance(item, str) for item in risks):
        raise ValueError("plan.risks must be an array of strings.")
    return {
        "summary": plan["summary"].strip(),
        "files": [item.strip() for item in plan["files"]],
        "steps": [item.strip() for item in plan["steps"]],
        "validation": plan["validation"].strip(),
        "risks": [item.strip() for item in risks],
    }


def _message_chars(message: Mapping[str, Any]) -> int:
    total = len(str(message.get("content", "")))
    for call in message.get("tool_calls", ()):
        total += len(str(call.get("function", {}).get("arguments", "")))
    return total


def _shrink_messages(
    messages: list[dict[str, Any]],
    limit: int,
) -> tuple[list[dict[str, Any]], int, bool]:
    """Replace old tool results without ever making the context larger.

    The third return value reports whether the messages still exceed the limit.
    Callers must not send an over-limit request.
    """

    total = sum(_message_chars(message) for message in messages)
    if total <= limit:
        return messages, 0, False
    # Map tool-call ids to their name + arguments so an omitted result keeps a
    # precise pointer to what can be re-read from disk.
    refs: dict[str, tuple[str, str]] = {}
    for message in messages:
        for call in message.get("tool_calls", ()):
            fn = call.get("function", {})
            refs[str(call.get("id", ""))] = (
                str(fn.get("name", "tool")),
                str(fn.get("arguments", "")),
            )
    shrunk = [dict(message) for message in messages]
    omitted = 0
    for message in shrunk:
        if total <= limit:
            break
        if message.get("role") != "tool":
            continue
        content = str(message.get("content", ""))
        if content.startswith("[") and "omitted" in content:
            continue
        if len(content) <= len(OMITTED_TOOL_RESULT):
            continue
        placeholder = _tool_reference(str(message.get("tool_call_id", "")), refs)
        if len(placeholder) >= len(content):
            continue
        total -= len(content) - len(placeholder)
        message["content"] = placeholder
        omitted += 1
    return shrunk, omitted, total > limit


def _text(value: str, limit: int = 2_000) -> str:
    if len(value) <= limit:
        return value
    return value[:limit] + "...[truncated]"


def _validation_trace(outcome: ValidationOutcome) -> dict[str, Any]:
    data = outcome.to_dict()
    data["stdout"] = _text(str(data.get("stdout", "")))
    data["stderr"] = _text(str(data.get("stderr", "")))
    return data


def _model_trace(reply: ModelReply) -> dict[str, Any]:
    return {
        "content": _text(reply.content or ""),
        "tool_calls": [
            {
                "id": call.id,
                "name": call.name,
                "arguments": _text(call.arguments, 1_000),
            }
            for call in reply.tool_calls
        ],
        "usage": {
            "prompt_tokens": reply.usage.prompt_tokens,
            "completion_tokens": reply.usage.completion_tokens,
            "total_tokens": reply.usage.total_tokens,
        },
        "finish_reason": reply.finish_reason,
    }


def build_graph(
    deps: AgentDependencies,
    *,
    checkpointer: BaseCheckpointSaver | None = None,
):
    def plan_node(state: AgentState) -> AgentState:
        _check_stop(deps)
        messages = list(state.get("messages", []))
        for attempt in range(1, deps.budget.budget.max_plan_attempts + 1):
            _check_stop(deps)
            stop = deps.budget.check_model_call()
            if stop is not None:
                deps.trace.record("budget_stop", node="plan", reason=stop)
                # Interrupt instead of returning a terminal status: the graph
                # checkpoint then stays resumable for a budget topup.
                raise RunStopped("budget_topup", detail=stop)
            request_messages, omitted, over_limit = _shrink_messages(
                messages + [{"role": "user", "content": PLAN_INSTRUCTION}],
                deps.budget.budget.max_context_chars,
            )
            if omitted:
                deps.trace.record("context_trimmed", node="plan", omitted=omitted)
            if over_limit:
                deps.trace.record(
                    "context_limit",
                    node="plan",
                    limit=deps.budget.budget.max_context_chars,
                )
                return {
                    "messages": messages,
                    "status": "context_limit",
                    "stop_reason": "context_limit",
                }
            try:
                reply = deps.model.complete(request_messages, tools=[SUBMIT_PLAN_SCHEMA])
            except ModelError as error:
                deps.trace.record("model_error", node="plan", message=str(error))
                if deps.allow_model_resume and isinstance(error, ModelConnectionError):
                    _check_stop(deps)
                    raise RunStopped("model_unavailable") from error
                return {
                    "messages": messages,
                    "status": "model_error",
                    "stop_reason": "model_error",
                    "error": str(error),
                }
            deps.budget.record_model_call(reply.usage)
            deps.trace.record(
                "model_response",
                node="plan",
                attempt=attempt,
                **_model_trace(reply),
            )
            _check_stop(deps)
            if reply.finish_reason == "length":
                messages.append(_assistant_message(reply))
                for call in reply.tool_calls:
                    messages.append(
                        _tool_error(
                            call.id,
                            "output_truncated",
                            "Output hit the token limit; submit a smaller plan.",
                        )
                    )
                messages.append(
                    {
                        "role": "user",
                        "content": "Your response was truncated. Submit a smaller plan.",
                    }
                )
                deps.trace.record(
                    "model_truncated",
                    node="plan",
                    attempt=attempt,
                    tool_calls=len(reply.tool_calls),
                )
                continue
            if not reply.tool_calls:
                messages.append(_assistant_message(reply))
                messages.append(
                    {
                        "role": "user",
                        "content": "You must call submit_plan with a complete plan.",
                    }
                )
                continue
            submit_call = next(
                (call for call in reply.tool_calls if call.name == "submit_plan"),
                None,
            )
            messages.append(_assistant_message(reply))
            for call in reply.tool_calls:
                if call is not submit_call:
                    messages.append(
                        _tool_error(
                            call.id,
                            "unexpected_tool",
                            "Only submit_plan is available during planning.",
                        )
                    )
            if submit_call is None:
                messages.append(
                    {
                        "role": "user",
                        "content": "Call submit_plan with the required fields.",
                    }
                )
                continue
            try:
                plan = _parse_plan(submit_call.arguments)
            except ValueError as error:
                messages.append(_tool_error(submit_call.id, "invalid_plan", str(error)))
                messages.append(
                    {
                        "role": "user",
                        "content": f"The plan was invalid: {error}. Call submit_plan again.",
                    }
                )
                continue
            messages.append(
                _tool_message(
                    submit_call.id,
                    json.dumps({"ok": True, "message": "Plan recorded."}),
                )
            )
            deps.trace.record("plan", plan=plan)
            return {"messages": messages, "plan": plan, "status": "planned"}
        return {
            "messages": messages,
            "status": "model_format_error",
            "stop_reason": "plan_format_error",
            "error": "The model did not submit a valid plan.",
        }

    def confirm_node(state: AgentState) -> AgentState:
        _check_stop(deps)
        plan = state.get("plan") or {}
        decision = interrupt(
            {"type": "plan_confirmation", "plan": plan},
            response_schema=ConfirmationDecision,
        )
        if isinstance(decision, ConfirmationDecision):
            approved = decision.approved
        elif isinstance(decision, dict):
            approved = decision.get("approved")
        else:
            approved = None
        if not isinstance(approved, bool):
            deps.trace.record("confirmation", approved=False, error="invalid decision")
            return {
                "confirmed": False,
                "status": "plan_rejected",
                "stop_reason": "confirmation_error",
                "error": "confirmation decision must contain a boolean approved value",
            }
        deps.trace.record("confirmation", approved=approved)
        messages = list(state.get("messages", []))
        if not approved:
            messages.append(
                {
                    "role": "user",
                    "content": "The user rejected the plan. Stop without editing files.",
                }
            )
            return {
                "messages": messages,
                "confirmed": False,
                "status": "plan_rejected",
                "stop_reason": "plan_rejected",
            }
        messages.append(
            {
                "role": "user",
                "content": (
                    "The plan is approved. Implement it now with the available tools. "
                    "Do not edit acceptance tests. The approved plan is:\n"
                    + json.dumps(plan, ensure_ascii=False, indent=2)
                ),
            }
        )
        return {"messages": messages, "confirmed": True, "status": "executing"}

    def _execute_node(state: AgentState) -> AgentState:
        _check_stop(deps)
        messages = list(state.get("messages", []))
        # Consecutive non-probe failures; a successful tool call resets the count.
        tool_failures = int(state.get("tool_failures", 0))
        # Consecutive identical calls; any different call resets the streak.
        repeated_signature = state.get("repeated_call_signature")
        repeated_count = int(state.get("repeated_call_count", 0))
        max_repeated = deps.budget.budget.max_repeated_calls

        def note_repeat(signature: str) -> int:
            """Return the new consecutive-repeat count for a call signature."""
            nonlocal repeated_signature, repeated_count
            if signature == repeated_signature:
                repeated_count += 1
            else:
                repeated_signature = signature
                repeated_count = 1
            return repeated_count

        def reset_repeat() -> None:
            nonlocal repeated_signature, repeated_count
            repeated_signature = None
            repeated_count = 0

        first_turn = state.get("completed_execute_turns", 0) + 1
        for turn in range(first_turn, deps.budget.budget.max_execute_turns + 1):
            _check_stop(deps)
            stop = deps.budget.check_model_call()
            if stop is not None:
                deps.trace.record("budget_stop", node="execute", reason=stop)
                raise RunStopped("budget_topup", detail=stop)
            request_messages, omitted, over_limit = _shrink_messages(
                messages, deps.budget.budget.max_context_chars
            )
            if omitted:
                deps.trace.record("context_trimmed", node="execute", omitted=omitted)
            if over_limit:
                deps.trace.record(
                    "context_limit",
                    node="execute",
                    limit=deps.budget.budget.max_context_chars,
                )
                return {
                    "messages": messages,
                    "status": "context_limit",
                    "stop_reason": "context_limit",
                    "tool_failures": tool_failures,
                    "repeated_call_signature": repeated_signature,
                    "repeated_call_count": repeated_count,
                }
            try:
                reply = deps.model.complete(request_messages, tools=deps.toolbox.schemas())
            except ModelError as error:
                deps.trace.record("model_error", node="execute", message=str(error))
                can_resume = deps.allow_model_resume and isinstance(error, ModelConnectionError)
                if can_resume:
                    _check_stop(deps)
                status = "model_unavailable" if can_resume else "model_error"
                return {
                    "messages": messages,
                    "status": status,
                    "stop_reason": status,
                    "tool_failures": tool_failures,
                    "completed_execute_turns": turn - 1 if can_resume else 0,
                    "repeated_call_signature": repeated_signature,
                    "repeated_call_count": repeated_count,
                    "error": None if can_resume else str(error),
                }
            deps.budget.record_model_call(reply.usage)
            deps.trace.record(
                "model_response",
                node="execute",
                turn=turn,
                **_model_trace(reply),
            )
            _check_stop(deps)
            if reply.finish_reason == "length":
                messages.append(_assistant_message(reply))
                for call in reply.tool_calls:
                    messages.append(
                        _tool_error(
                            call.id,
                            "output_truncated",
                            "Output hit the token limit; split the patch into smaller hunks.",
                        )
                    )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your response was truncated. Split the next edit into smaller "
                            "hunks and use a complete unified diff."
                        ),
                    }
                )
                deps.trace.record(
                    "model_truncated",
                    node="execute",
                    turn=turn,
                    tool_calls=len(reply.tool_calls),
                )
                continue
            messages.append(_assistant_message(reply))
            if not reply.tool_calls:
                return {
                    "messages": messages,
                    "status": "executing",
                    "tool_failures": tool_failures,
                    "repeated_call_signature": repeated_signature,
                    "repeated_call_count": repeated_count,
                }
            for index, call in enumerate(reply.tool_calls):
                # Only the first call of a reply continues a cross-turn streak;
                # additional batched calls never trip the loop guard.
                batched = index > 0
                _check_stop(deps)
                stop = deps.budget.check_tool_call()
                if stop is not None:
                    deps.trace.record("budget_stop", node="execute", reason=stop)
                    for remaining in reply.tool_calls[index:]:
                        messages.append(
                            _tool_error(
                                remaining.id,
                                "budget_exhausted",
                                f"Tool budget stopped the run: {stop}",
                            )
                        )
                    raise RunStopped("budget_topup", detail=stop)
                signature = _call_signature(call.name, call.arguments)
                if call.name not in LOOP_TRACKED_TOOLS or batched:
                    reset_repeat()
                streak = note_repeat(signature)
                if streak >= max_repeated and not batched:
                    deps.trace.record(
                        "tool_loop_detected",
                        node="execute",
                        tool=call.name,
                        repeats=repeated_count,
                    )
                    for remaining in reply.tool_calls[index:]:
                        messages.append(
                            _tool_error(
                                remaining.id,
                                "tool_loop",
                                "Stopped after repeated identical tool calls.",
                            )
                        )
                    return {
                        "messages": messages,
                        "status": "tool_loop",
                        "stop_reason": "tool_loop_limit",
                        "tool_failures": tool_failures,
                        "repeated_call_signature": repeated_signature,
                        "repeated_call_count": repeated_count,
                        "error": (
                            f"Agent repeated the {call.name} tool with identical arguments "
                            f"{repeated_count} times without progress; stopped to avoid "
                            "burning the tool budget. Narrow the file scope or ask the "
                            "Agent to change approach before retrying."
                        ),
                    }
                deps.budget.record_tool_call()
                content = deps.toolbox.execute(call.name, call.arguments)
                messages.append(_tool_message(call.id, content))
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError:
                    parsed = {"ok": False}
                parsed_ok = isinstance(parsed, dict) and bool(parsed.get("ok", False))
                if parsed_ok:
                    tool_failures = 0
                else:
                    # Failing calls are handled by the tool-failure budget; they do
                    # not count as a "read loop" (which needs repeated successes).
                    reset_repeat()
                    error = parsed.get("error") if isinstance(parsed, dict) else None
                    code = error.get("code") if isinstance(error, dict) else None
                    if code != "missing_path":
                        tool_failures += 1
                if tool_failures >= deps.budget.budget.max_tool_failures:
                    for remaining in reply.tool_calls[index + 1 :]:
                        messages.append(
                            _tool_error(
                                remaining.id,
                                "tool_failure_limit",
                                "Stopped after repeated tool failures.",
                            )
                        )
                    deps.trace.record(
                        "tool_failure_limit",
                        node="execute",
                        failures=tool_failures,
                    )
                    return {
                        "messages": messages,
                        "status": "tool_failure",
                        "stop_reason": "tool_failure_limit",
                        "tool_failures": tool_failures,
                        "repeated_call_signature": repeated_signature,
                        "repeated_call_count": repeated_count,
                    }
        deps.trace.record(
            "turn_limit",
            node="execute",
            turns=deps.budget.budget.max_execute_turns,
        )
        return {
            "messages": messages,
            "status": "executing",
            "stop_reason": "turn_limit",
            "tool_failures": tool_failures,
            "repeated_call_signature": repeated_signature,
            "repeated_call_count": repeated_count,
        }

    def execute_node(state: AgentState) -> AgentState:
        result: AgentState = {"completed_execute_turns": 0, **_execute_node(state)}
        checkpoint_result = create_checkpoint(
            deps.toolbox.repository,
            message="Agent execution turn",
        )
        if (
            not checkpoint_result.ok
            or checkpoint_result.data is None
            or not checkpoint_result.data.get("checkpoint")
        ):
            detail = (
                checkpoint_result.error.message
                if checkpoint_result.error is not None
                else "unknown error"
            )
            raise RuntimeError(f"could not checkpoint workspace: {detail}")
        checkpoint = str(checkpoint_result.data["checkpoint"])
        deps.trace.record(
            "workspace_checkpoint",
            checkpoint=checkpoint,
            changed=bool(checkpoint_result.data.get("changed")),
        )
        result["workspace_checkpoint"] = checkpoint
        return result

    def resume_model_node(_state: AgentState) -> AgentState:
        interrupt({"reason": "model_unavailable"})
        return {"status": "executing", "stop_reason": None}

    def verify_node(state: AgentState) -> AgentState:
        _check_stop(deps)
        previous_status = str(state.get("status", ""))
        try:
            outcome = deps.validate(deps.toolbox.repository, deps.artifacts_dir)
        except Exception as error:
            deps.trace.record(
                "validation_error",
                node="verify",
                message=f"{type(error).__name__}: {error}",
            )
            return {
                "status": "validation_error",
                "stop_reason": "validation_error",
                "error": str(error),
            }
        deps.trace.record("validation", node="verify", **_validation_trace(outcome))
        if not outcome.passed and (
            outcome.returncode is None
            or outcome.timed_out
            or outcome.error_code in {"restore_failed", "validation_environment_unavailable"}
        ):
            if outcome.timed_out:
                message = outcome.stderr.strip() or "acceptance command timed out"
                stop_reason = "validation_timeout"
            elif outcome.error_code in {"restore_failed", "validation_environment_unavailable"}:
                message = outcome.stderr.strip() or "acceptance environment is unavailable"
                stop_reason = outcome.error_code
            else:
                message = outcome.stderr or "acceptance did not run"
                stop_reason = "validation_error"
            deps.trace.record("validation_error", node="verify", message=message)
            return {
                "status": "validation_error",
                "stop_reason": stop_reason,
                "error": message,
                "validation": outcome.to_dict(),
            }
        if outcome.passed:
            # A terminal stop from execute must not be upgraded to success by an
            # unrelated passing contract (e.g. no changes were actually applied).
            if previous_status in {
                "budget_exhausted",
                "tool_failure",
                "tool_loop",
                "model_error",
                "context_limit",
            }:
                return {
                    "validation": outcome.to_dict(),
                    "status": previous_status,
                    "stop_reason": str(state.get("stop_reason") or previous_status),
                }
            checkpoint = None
            try:
                checkpoint_result = create_checkpoint(
                    deps.toolbox.repository,
                    message="Agent verification passed",
                )
                if checkpoint_result.ok and checkpoint_result.data is not None:
                    checkpoint = str(checkpoint_result.data.get("checkpoint", "")) or None
                    deps.trace.record("checkpoint", checkpoint=checkpoint)
            except Exception as error:
                deps.trace.record("checkpoint_error", message=str(error))
            diff_result = generate_diff(deps.toolbox.repository, deps.toolbox.snapshot)
            patch = None
            if diff_result.ok and diff_result.data is not None:
                patch = str(diff_result.data.get("patch", ""))
            result = {
                "validation": outcome.to_dict(),
                "status": "success",
                "stop_reason": "validation_passed",
                "diff": patch,
                "checkpoint": checkpoint,
            }
            if checkpoint is not None:
                result["workspace_checkpoint"] = checkpoint
            return result
        repair_round = int(state.get("repair_round", 0))
        can_repair = previous_status not in {
            "budget_exhausted",
            "tool_failure",
            "tool_loop",
            "model_error",
            "context_limit",
        } and (
            deps.budget.budget.max_repair_rounds < 0
            or repair_round < deps.budget.budget.max_repair_rounds
        )
        if can_repair:
            messages = list(state.get("messages", []))
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "The independent acceptance command failed. Fix the code and "
                        "try again. Do not edit acceptance tests.\n"
                        f"returncode={outcome.returncode} timed_out={outcome.timed_out}\n"
                        f"stdout:\n{_text(outcome.stdout, 4_000)}\n"
                        f"stderr:\n{_text(outcome.stderr, 4_000)}"
                    ),
                }
            )
            deps.trace.record(
                "repair",
                round=repair_round + 1,
                returncode=outcome.returncode,
            )
            return {
                "messages": messages,
                "validation": outcome.to_dict(),
                "repair_round": repair_round + 1,
                "status": "repairing",
                "stop_reason": "repairing",
            }
        if previous_status in {
            "budget_exhausted",
            "tool_failure",
            "tool_loop",
            "model_error",
            "context_limit",
        }:
            status = previous_status
            stop_reason = str(state.get("stop_reason") or previous_status)
        else:
            status = "validation_failed"
            stop_reason = "max_repair_rounds"
        return {
            "validation": outcome.to_dict(),
            "status": status,
            "stop_reason": stop_reason,
        }

    def finalize_node(state: AgentState) -> AgentState:
        _check_stop(deps)
        patch = state.get("diff")
        if patch is None:
            diff_result = generate_diff(deps.toolbox.repository, deps.toolbox.snapshot)
            if diff_result.ok and diff_result.data is not None:
                patch = str(diff_result.data.get("patch", ""))
        status = str(state.get("status") or "unknown")
        deps.trace.record(
            "finalize",
            status=status,
            stop_reason=state.get("stop_reason"),
            repair_round=state.get("repair_round", 0),
        )
        return {"diff": patch, "status": status}

    def after_plan(state: AgentState) -> str:
        return "confirm" if state.get("status") == "planned" else "finalize"

    def after_confirm(state: AgentState) -> str:
        return "execute" if state.get("confirmed") else "finalize"

    def after_execute(state: AgentState) -> str:
        return "resume_model" if state.get("status") == "model_unavailable" else "verify"

    def after_verify(state: AgentState) -> str:
        return "execute" if state.get("status") == "repairing" else "finalize"

    builder = StateGraph(AgentState)
    builder.add_node("plan", plan_node)
    builder.add_node("confirm", confirm_node)
    builder.add_node("execute", execute_node)
    builder.add_node("resume_model", resume_model_node)
    builder.add_node("verify", verify_node)
    builder.add_node("finalize", finalize_node)
    builder.add_edge(START, "plan")
    builder.add_conditional_edges(
        "plan",
        after_plan,
        {"confirm": "confirm", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "confirm",
        after_confirm,
        {"execute": "execute", "finalize": "finalize"},
    )
    builder.add_conditional_edges(
        "execute", after_execute, {"resume_model": "resume_model", "verify": "verify"}
    )
    builder.add_edge("resume_model", "execute")
    builder.add_conditional_edges(
        "verify",
        after_verify,
        {"execute": "execute", "finalize": "finalize"},
    )
    builder.add_edge("finalize", END)
    if checkpointer is None:
        checkpointer = InMemorySaver()
    return builder.compile(checkpointer=checkpointer)
