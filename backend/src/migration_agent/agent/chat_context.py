"""Pure context assembly for the task chat assistant."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from migration_agent.agent.chat_guide import PLATFORM_GUIDE
from migration_agent.timeutil import iso_utc

HISTORY_MESSAGE_LIMIT = 20
HISTORY_CHAR_LIMIT = 24_000
EVENT_SUMMARY_LIMIT = 30
EVENT_SUMMARY_FIELDS = ("message", "summary", "reason", "stop_reason", "status", "error")

SYSTEM_RULES = (
    "你是迁移 Agent 平台的任务助手。只依据提供的事实回答，不要编造文件内容、执行结果或平台行为；"
    "不确定时明确说明不确定。使用用户提问的语言，简洁回答；除必要的短代码片段外，"
    "不要输出大段 Markdown。不要声称执行了工具或修改了文件。"
)


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return iso_utc(value)
    if value is None:
        return None
    return str(value)


def _event_record(event: Any) -> tuple[str, Mapping[str, Any], Any]:
    if isinstance(event, Mapping):
        return (
            str(event.get("type", "")),
            event.get("payload") if isinstance(event.get("payload"), Mapping) else {},
            event.get("created_at"),
        )
    payload = getattr(event, "payload", None)
    return (
        str(getattr(event, "type", "")),
        payload if isinstance(payload, Mapping) else {},
        getattr(event, "created_at", None),
    )


def summarize_event(event: Any) -> dict[str, Any]:
    event_type, payload, created_at = _event_record(event)
    summary = ""
    for field in EVENT_SUMMARY_FIELDS:
        value = payload.get(field)
        if value is not None and summary == "":
            summary = str(value)[:200]
    return {
        "type": event_type,
        "created_at": _iso(created_at),
        "summary": summary[:200],
    }


def summarize_events(events: Sequence[Any]) -> list[dict[str, Any]]:
    recent = list(events)[-EVENT_SUMMARY_LIMIT:]
    return [summarize_event(event) for event in recent]


def task_snapshot(task: Any) -> dict[str, Any]:
    return {
        "title": getattr(task, "title", ""),
        "description": getattr(task, "description", None),
        "source_path": getattr(task, "source_path", None),
        "acceptance_path": getattr(task, "acceptance_path", None),
        "validation_mode": getattr(task, "validation_mode", None),
        "scope_include": list(getattr(task, "scope_include", ()) or ()),
        "scope_exclude": list(getattr(task, "scope_exclude", ()) or ()),
        "core_files": list(getattr(task, "core_files", ()) or ()),
        "budget": dict(getattr(task, "budget", {}) or {}),
    }


def run_snapshot(run: Any) -> dict[str, Any] | None:
    if run is None:
        return None
    plan = getattr(run, "plan", None)
    plan_summary = None
    if isinstance(plan, Mapping):
        plan_summary = {
            "summary": plan.get("summary"),
            "files": plan.get("files"),
            "steps": plan.get("steps"),
            "validation": plan.get("validation"),
            "risks": plan.get("risks"),
        }
    return {
        "id": str(getattr(run, "id", "")),
        "status": getattr(run, "status", None),
        "stop_reason": getattr(run, "stop_reason", None),
        "error_code": getattr(run, "error_code", None),
        "error_message": getattr(run, "error_message", None),
        "pause_requested": bool(getattr(run, "pause_requested", False)),
        "plan": plan_summary,
        "usage": getattr(run, "usage", None),
        "source_unchanged": getattr(run, "source_unchanged", None),
        "finished_at": _iso(getattr(run, "finished_at", None)),
        "recovery_attempts": getattr(run, "recovery_attempts", 0),
    }


def _history_messages(history: Sequence[Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for message in list(history)[-HISTORY_MESSAGE_LIMIT:]:
        if isinstance(message, Mapping):
            role = str(message.get("role", ""))
            content = str(message.get("content", ""))
        else:
            role = str(getattr(message, "role", ""))
            content = str(getattr(message, "content", ""))
        if role in {"user", "assistant"}:
            items.append({"role": role, "content": content})
    while items and sum(len(item["content"]) for item in items) > HISTORY_CHAR_LIMIT:
        items.pop(0)
    return items


def build_chat_context(
    task: Any,
    latest_run: Any | None,
    events: Sequence[Any],
    history: Sequence[Any],
    current_user_content: str,
) -> list[dict[str, str]]:
    """Assemble system facts, trimmed history and the current user message."""
    facts = {
        "task": task_snapshot(task),
        "latest_run": run_snapshot(latest_run),
        "recent_events": summarize_events(events),
    }
    system_content = f"{SYSTEM_RULES}\n\n{PLATFORM_GUIDE}\n\n当前任务事实（JSON）：\n" + json.dumps(
        facts, ensure_ascii=False, default=str
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
    messages.extend(_history_messages(history))
    messages.append({"role": "user", "content": current_user_content})
    return messages
