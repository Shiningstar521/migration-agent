"""Thin boundary between HTTP contracts and the existing service layer.

Only ``AgentService`` and ``TaskRepository`` public methods are called here.
State transitions, preflight checks, confirmations and artifact registration
stay in those existing modules; routes must not duplicate them.

Step 2 splits the request path from execution:

* ``start_task`` persists a queued task/run and dispatches a start job; the
  worker calls ``AgentService.execute_start``.
* ``confirm_run`` records approval and dispatches a resume job; the worker
  calls ``AgentService.execute_resume``.  Rejection still completes inline.
* ``cancel_run`` changes database state; the worker observes cancellation
  cooperatively at node, model-call and tool-call boundaries.

Allowlist re-validation (``validate_allowed_task``) guards the actions that
start or resume execution (``start_task``, ``start_draft``, approving a plan,
``resume_run`` and budget topups).  A budget topup completes allowlist,
preflight and model-configuration checks first, then applies the budget
increment and requeues the paused run in one repository transaction.
Containment actions (pause, cancel, rejecting a plan) and read-only queries
stay available when a persisted task falls outside a tightened allowlist, so
operators can always stop and inspect existing tasks.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.chat import (
    ChatBusyError,
    ChatService,
    ChatUnavailableError,
)
from migration_agent.agent.diff_stats import parse_diff_stats
from migration_agent.agent.dispatcher import JobDispatcher
from migration_agent.agent.model import ModelConfig
from migration_agent.agent.model_settings import (
    ModelSettingsValidationError,
    ModelTestError,
    ResolvedModelConfig,
    resolve_model_config,
    test_model_connection,
    validate_override_fields,
)
from migration_agent.agent.runner import AgentRunConfig, run_config_payload
from migration_agent.agent.service import AgentService, ServiceError
from migration_agent.api.errors import ApiError
from migration_agent.api.schemas import (
    ArtifactListResponse,
    ArtifactModel,
    BudgetTopupRequest,
    CancelResponse,
    ChatMessageListResponse,
    ChatMessageModel,
    ChatMessageRequest,
    ConfirmRequest,
    EventListResponse,
    EventModel,
    ModelSettingsResponse,
    ModelSettingsUpdateRequest,
    ModelTestResponse,
    PauseResponse,
    PreflightResponse,
    QueuedResponse,
    ReviewChangedFile,
    ReviewSummaryResponse,
    RunDetail,
    RunResultResponse,
    StatusResponse,
    TaskCreateRequest,
    TaskDetail,
    TaskDraftCreateRequest,
    TaskDraftUpdateRequest,
    TaskListItem,
    TaskListResponse,
    TaskModel,
    TaskResponse,
    artifact_model,
    event_model,
    iso,
    run_list_item,
    task_model,
)
from migration_agent.api.security import (
    validate_allowed_images,
    validate_allowed_paths,
    validate_allowed_task,
)
from migration_agent.storage import ConflictError, InvalidTransitionError, NotFoundError

logger = logging.getLogger(__name__)


def build_run_config(
    request: TaskCreateRequest, *, require_existing: bool = True
) -> AgentRunConfig:
    validate_allowed_paths(request)
    validate_allowed_images(request)
    source = Path(request.source).expanduser().resolve()
    workspace_root = Path(request.workspace_root).expanduser().resolve()
    if workspace_root == source or workspace_root.is_relative_to(source):
        raise ApiError(
            422,
            "invalid_request",
            "workspace_root must be outside the source repository",
        )
    try:
        budget = AgentBudget(**request.budget.model_dump())
        return AgentRunConfig(
            source=Path(request.source),
            workspace_root=Path(request.workspace_root),
            acceptance=Path(request.acceptance),
            validation_mode=request.validation_mode,
            target_project=(
                Path(request.target_project) if request.target_project is not None else None
            ),
            image=request.image,
            timeout_seconds=request.timeout_seconds,
            budget=budget,
            max_context_files=request.max_context_files,
            max_context_bytes=request.max_context_bytes,
            model_name=request.model_name,
            scope_include=tuple(request.scope_include),
            scope_exclude=tuple(request.scope_exclude),
            core_files=tuple(request.core_files),
            source_commit=request.source_commit,
            require_existing=require_existing,
        )
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from error


def _enqueue_or_cancel(
    service: AgentService,
    task_id: str,
    action: str,
    enqueue: Callable[[], None],
    *,
    on_failure: Callable[[], bool] | None = None,
) -> None:
    try:
        enqueue()
    except Exception as error:
        if on_failure is not None:
            compensated = False
            try:
                compensated = bool(on_failure())
            except Exception:
                logger.exception("failed to compensate task %s after dispatch error", task_id)
        else:
            compensated = False
            try:
                compensated = service.repository.cancel_task(task_id)
            except Exception:
                logger.exception("failed to compensate task %s after dispatch error", task_id)
        logger.exception(
            "failed to dispatch %s job for task %s; compensated=%s",
            action,
            task_id,
            compensated,
        )
        raise ApiError(
            503,
            "dispatch_failed",
            f"could not enqueue {action} job",
        ) from error


def start_task(
    service: AgentService,
    request: TaskCreateRequest,
    dispatcher: JobDispatcher,
) -> QueuedResponse:
    config = build_run_config(request)
    try:
        prepared = service.prepare_start(config)
    except ServiceError as error:
        if error.code == "validation_environment_unavailable":
            raise ApiError(409, error.code, str(error)) from error
        raise
    _enqueue_or_cancel(
        service,
        prepared["task_id"],
        "start",
        lambda: dispatcher.enqueue_start(prepared["run_id"]),
    )
    return QueuedResponse(
        run_id=prepared["run_id"],
        task_id=prepared["task_id"],
        thread_id=prepared["thread_id"],
        status=prepared["status"],
        enqueued="start",
    )


def _get_task_or_404(service: AgentService, task_id: UUID):
    try:
        return service.repository.get_task(task_id)
    except NotFoundError as error:
        raise ApiError(404, "task_not_found", "task not found") from error


def _persisted_task_fields(config: AgentRunConfig) -> dict[str, Any]:
    return {
        "source_path": str(config.source.expanduser().resolve()),
        "source_commit": config.source_commit,
        "acceptance_path": str(config.acceptance.expanduser().resolve()),
        "target_project": (
            str(config.target_project.expanduser().resolve())
            if config.target_project is not None
            else None
        ),
        "validation_mode": config.validation_mode,
        "image": config.image,
        "workspace_root": str(config.workspace_root.expanduser().resolve()),
        "scope_include": list(config.scope_include),
        "scope_exclude": list(config.scope_exclude),
        "core_files": list(config.core_files),
        "budget": dataclasses.asdict(config.budget),
        "run_config": run_config_payload(config),
    }


def _build_draft_config(request: TaskCreateRequest) -> AgentRunConfig:
    try:
        return build_run_config(request, require_existing=False)
    except ApiError:
        raise
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from error


def create_draft(service: AgentService, request: TaskDraftCreateRequest) -> TaskModel:
    config = _build_draft_config(request)
    fields = _persisted_task_fields(config)
    try:
        task = service.repository.create_task(
            **fields,
            title=request.title,
            description=request.description,
        )
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from error
    return task_model(task)


def _existing_task_request_values(task) -> dict[str, Any]:
    run_config = task.run_config or {}
    return {
        "source": task.source_path,
        "acceptance": task.acceptance_path,
        "workspace_root": task.workspace_root,
        "validation_mode": task.validation_mode,
        "target_project": task.target_project,
        "image": task.image or "migration-agent-runner:py312",
        "timeout_seconds": float(run_config.get("timeout_seconds", 300.0)),
        "budget": dict(task.budget or {}),
        "max_context_files": int(run_config.get("max_context_files", 12)),
        "max_context_bytes": int(run_config.get("max_context_bytes", 40_000)),
        "model_name": run_config.get("model_name"),
        "scope_include": list(task.scope_include or []),
        "scope_exclude": list(task.scope_exclude or []),
        "core_files": list(task.core_files or []),
        "source_commit": task.source_commit,
    }


def update_draft(
    service: AgentService,
    task_id: UUID,
    request: TaskDraftUpdateRequest,
) -> TaskModel:
    task = _get_task_or_404(service, task_id)
    if not service.repository.is_editable_draft(task.id):
        raise ApiError(409, "task_not_editable", "task is not an editable draft")

    if "budget" in request.model_fields_set and request.budget is not None:
        budget_fields = set(type(request.budget).model_fields)
        if set(request.budget.model_fields_set) != budget_fields:
            raise ApiError(
                422,
                "invalid_request",
                "budget must include every field when provided",
            )

    submitted = request.model_dump(exclude_unset=True)
    title = submitted.pop("title") if "title" in submitted else task.title
    description = submitted.pop("description") if "description" in submitted else task.description
    clearable = {"target_project", "model_name", "source_commit"}
    for key, value in list(submitted.items()):
        if value is None:
            if key in clearable:
                continue
            raise ApiError(422, "invalid_request", f"{key} must not be null")

    merged = _existing_task_request_values(task)
    merged.update(submitted)
    try:
        validated = TaskCreateRequest.model_validate(merged)
        config = build_run_config(validated, require_existing=False)
    except ApiError:
        raise
    except Exception as error:
        raise ApiError(422, "invalid_request", str(error)) from error
    fields = _persisted_task_fields(config)
    try:
        updated = service.repository.update_draft(
            task.id,
            title=title,
            description=description,
            **fields,
        )
    except NotFoundError as error:
        raise ApiError(404, "task_not_found", "task not found") from error
    except ConflictError as error:
        if error.code == "task_not_editable":
            raise ApiError(409, "task_not_editable", "task is not an editable draft") from error
        raise
    return task_model(updated)


def delete_draft(service: AgentService, task_id: UUID) -> None:
    try:
        service.repository.delete_draft(task_id)
    except NotFoundError as error:
        raise ApiError(404, "task_not_found", "task not found") from error
    except ConflictError as error:
        if error.code == "task_not_deletable":
            raise ApiError(409, "task_not_deletable", "task cannot be deleted") from error
        raise


def start_draft(
    service: AgentService,
    task_id: UUID,
    dispatcher: JobDispatcher,
) -> QueuedResponse:
    try:
        validate_allowed_task(_get_task_or_404(service, task_id))
        prepared = service.start_draft(task_id)
    except NotFoundError as error:
        raise ApiError(404, "task_not_found", "task not found") from error
    except ServiceError as error:
        if error.code == "model_not_configured":
            raise ApiError(409, "model_not_configured", "model is not configured") from error
        if error.code == "task_already_started":
            raise ApiError(409, "task_already_started", "task has already started") from error
        if error.code == "validation_environment_unavailable":
            raise ApiError(409, error.code, str(error)) from error
        raise
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from error
    except (ConflictError, InvalidTransitionError) as error:
        raise ApiError(409, "task_already_started", "task has already started") from error

    try:
        dispatcher.enqueue_start(prepared["run_id"])
    except Exception as error:
        try:
            service.repository.revert_failed_start(task_id, prepared["run_id"])
        except Exception:
            logger.exception("failed to revert draft %s after dispatch error", task_id)
        logger.exception("failed to dispatch start job for draft task %s", task_id)
        raise ApiError(503, "dispatch_failed", "could not enqueue start job") from error
    return QueuedResponse(
        run_id=prepared["run_id"],
        task_id=prepared["task_id"],
        thread_id=prepared["thread_id"],
        status=prepared["status"],
        enqueued="start",
    )


def confirm_run(
    service: AgentService,
    run_id: UUID,
    request: ConfirmRequest,
    dispatcher: JobDispatcher,
) -> QueuedResponse | RunResultResponse:
    if request.approved:
        run = service.repository.get_run(run_id)
        validate_allowed_task(service.repository.get_task(run.task_id))
        prepared = service.request_confirmation(run_id, approved=True)
        _enqueue_or_cancel(
            service,
            prepared["task_id"],
            "resume",
            lambda: dispatcher.enqueue_resume(prepared["run_id"]),
        )
        return QueuedResponse(
            run_id=prepared["run_id"],
            task_id=prepared["task_id"],
            thread_id=prepared["thread_id"],
            status=prepared["status"],
            enqueued="resume",
        )
    result = service.request_confirmation(run_id, approved=False)
    return RunResultResponse(**result)


def topup_budget(
    service: AgentService,
    run_id: UUID,
    request: BudgetTopupRequest,
    dispatcher: JobDispatcher,
) -> QueuedResponse:
    """Raise a budget-paused run's limits and resume it from its checkpoint."""
    run = service.repository.get_run(run_id)
    if run.status != "paused" or not str(run.stop_reason or "").startswith("budget_topup"):
        raise ApiError(409, "run_not_budget_paused", "run is not paused for a budget topup")
    increments = {key: value for key, value in request.model_dump().items() if value > 0}
    if not increments:
        raise ApiError(422, "empty_topup", "at least one budget increment must be positive")
    try:
        return resume_run(service, run_id, dispatcher, budget_increments=increments)
    except ServiceError as error:
        if error.code == "run_not_budget_paused":
            raise ApiError(
                409, "run_not_budget_paused", "run is not paused for a budget topup"
            ) from error
        raise
    except (ConflictError, InvalidTransitionError) as error:
        raise ApiError(
            409, "run_not_budget_paused", "run is not paused for a budget topup"
        ) from error


def resume_run(
    service: AgentService,
    run_id: UUID,
    dispatcher: JobDispatcher,
    *,
    budget_increments: dict[str, int | float] | None = None,
) -> QueuedResponse:
    run = service.repository.get_run(run_id)
    validate_allowed_task(service.repository.get_task(run.task_id))
    was_paused = run.status == "paused"
    prepared = service.request_resume(run_id, budget_increments=budget_increments)
    action = prepared["enqueued"]
    enqueue_method = dispatcher.enqueue_start if action == "start" else dispatcher.enqueue_resume
    on_failure: Callable[[], bool] | None = None
    if was_paused:

        def on_failure() -> bool:
            return service.repository.revert_paused_resume(run.id)

    _enqueue_or_cancel(
        service,
        prepared["task_id"],
        action,
        lambda: enqueue_method(prepared["run_id"]),
        on_failure=on_failure,
    )
    return QueuedResponse(
        run_id=prepared["run_id"],
        task_id=prepared["task_id"],
        thread_id=prepared["thread_id"],
        status=prepared["status"],
        enqueued=action,
    )


def pause_run(service: AgentService, run_id: UUID) -> tuple[PauseResponse, bool]:
    run = service.repository.get_run(run_id)
    if run.status == "paused" or (run.status == "running" and run.pause_requested):
        return (
            PauseResponse(
                run_id=str(run.id),
                task_id=str(run.task_id),
                status=run.status,
                pause_requested=bool(run.pause_requested or run.status == "paused"),
            ),
            False,
        )
    if run.status != "running":
        raise ApiError(409, "run_not_pausable", "run is not running")
    updated = service.repository.request_pause(run.id)
    if updated is None:
        current = service.repository.get_run(run.id)
        if current.status == "paused" or (current.status == "running" and current.pause_requested):
            return (
                PauseResponse(
                    run_id=str(current.id),
                    task_id=str(current.task_id),
                    status=current.status,
                    pause_requested=True,
                ),
                False,
            )
        raise ApiError(409, "run_not_pausable", "run is not running")
    return (
        PauseResponse(
            run_id=str(updated.id),
            task_id=str(updated.task_id),
            status=updated.status,
            pause_requested=True,
        ),
        True,
    )


def cancel_run(service: AgentService, run_id: UUID) -> CancelResponse:
    run = service.repository.get_run(run_id)
    cancelled = service.repository.cancel_task(run.task_id)
    return CancelResponse(
        run_id=str(run.id),
        task_id=str(run.task_id),
        cancelled=bool(cancelled),
    )


def task_detail(service: AgentService, task_id: UUID) -> TaskResponse:
    task = service.repository.get_task(task_id)
    runs = service.repository.list_runs(task.id)
    return TaskResponse(
        task=task_model(task),
        runs=[run_list_item(run) for run in runs],
    )


def list_tasks(
    service: AgentService,
    *,
    limit: int,
    offset: int,
) -> TaskListResponse:
    tasks = service.repository.list_tasks(limit=limit, offset=offset)
    items: list[TaskListItem] = []
    for task in tasks:
        runs = service.repository.list_runs(task.id)
        items.append(
            TaskListItem(
                id=str(task.id),
                status=task.status,
                title=getattr(task, "title", "") or "",
                description=getattr(task, "description", None),
                source_path=task.source_path,
                acceptance_path=task.acceptance_path,
                validation_mode=task.validation_mode,
                created_at=iso(task.created_at),
                updated_at=iso(task.updated_at),
                latest_run=run_list_item(runs[-1]) if runs else None,
            )
        )
    return TaskListResponse(items=items, limit=limit, offset=offset)


def run_status(
    service: AgentService,
    run_id: UUID,
    *,
    include_preflight: bool,
) -> StatusResponse:
    payload = service.status(run_id, include_preflight=include_preflight)
    preflight = payload.get("preflight")
    return StatusResponse(
        run=RunDetail(**payload["run"]),
        task=TaskDetail(**payload["task"]),
        events=[event_model_from_payload(item) for item in payload.get("events", ())],
        artifacts=[artifact_from_payload(item) for item in payload.get("artifacts", ())],
        preflight=PreflightResponse(**preflight) if preflight else None,
    )


def list_events(
    service: AgentService,
    run_id: UUID,
    *,
    after_id: int,
    limit: int,
) -> EventListResponse:
    service.repository.get_run(run_id)
    events = service.repository.list_events(
        run_id=run_id,
        after_id=after_id,
        limit=limit,
    )
    return EventListResponse(events=[event_model(event) for event in events])


def require_run(service: AgentService, run_id: UUID) -> None:
    service.repository.get_run(run_id)


def event_stream_batch(
    service: AgentService,
    run_id: UUID,
    *,
    after_id: int,
    limit: int = 200,
) -> tuple[list[EventModel], bool]:
    run = service.repository.get_run(run_id)
    events = service.repository.list_events(
        run_id=run.id,
        after_id=after_id,
        limit=limit,
    )
    terminal = run.status in {"succeeded", "failed", "cancelled", "interrupted"}
    return [event_model(event) for event in events], terminal


def list_artifacts(service: AgentService, run_id: UUID) -> ArtifactListResponse:
    run = service.repository.get_run(run_id)
    artifacts = service.repository.list_artifacts(run.id)
    return ArtifactListResponse(artifacts=[artifact_model(item) for item in artifacts])


def artifact_path(service: AgentService, run_id: UUID, kind: str) -> Path:
    run = service.repository.get_run(run_id)
    matches = [item for item in service.repository.list_artifacts(run.id) if item.kind == kind]
    if not matches:
        raise ApiError(404, "not_found", f"artifact not found: {kind}")
    artifact = matches[-1]

    task_directory = Path(run.workspace_path).expanduser().resolve().parent
    candidate = task_directory / artifact.relative_path
    try:
        resolved = candidate.expanduser().resolve()
    except OSError as error:
        raise ApiError(
            400,
            "artifact_path_escape",
            "artifact path cannot be resolved inside the task directory",
        ) from error
    if not resolved.is_relative_to(task_directory):
        raise ApiError(
            400,
            "artifact_path_escape",
            "artifact path is outside the task directory",
        )
    if not resolved.is_file():
        raise ApiError(404, "not_found", f"artifact file not found: {kind}")
    return resolved


def event_model_from_payload(item: Any) -> EventModel:
    """Use the persisted event shape returned by ``AgentService.status``."""

    return EventModel(
        id=item["id"],
        type=item["type"],
        payload=dict(item.get("payload") or {}),
        created_at=item.get("created_at"),
    )


def artifact_from_payload(item: Any) -> ArtifactModel:
    """Use the persisted artifact shape returned by ``AgentService.status``."""

    return ArtifactModel(
        kind=item["kind"],
        relative_path=item["relative_path"],
        sha256=item["sha256"],
        byte_count=item["byte_count"],
    )


# ------------------------------------------------------------ model settings


def _model_settings_response(resolved: ResolvedModelConfig) -> ModelSettingsResponse:
    return ModelSettingsResponse(
        configured=resolved.configured,
        source=resolved.source,
        provider=resolved.provider,
        base_url=resolved.base_url,
        model=resolved.model,
        api_key_hint=resolved.api_key_hint,
        timeout_seconds=resolved.timeout_seconds,
        max_retries=resolved.max_retries,
        updated_at=iso(resolved.updated_at) if isinstance(resolved.updated_at, datetime) else None,
    )


def _submitted_model_overrides(request: ModelSettingsUpdateRequest) -> dict[str, Any]:
    submitted = request.model_dump(exclude_unset=True, exclude_none=True)
    try:
        return validate_override_fields(submitted)
    except ModelSettingsValidationError as error:
        raise ApiError(422, "invalid_request", str(error)) from error


def get_model_settings(service: AgentService) -> ModelSettingsResponse:
    resolved = resolve_model_config(service.repository)
    return _model_settings_response(resolved)


def update_model_settings(
    service: AgentService,
    request: ModelSettingsUpdateRequest,
) -> ModelSettingsResponse:
    overrides = _submitted_model_overrides(request)
    if overrides:
        service.repository.upsert_app_settings(overrides)
    resolved = resolve_model_config(service.repository)
    return _model_settings_response(resolved)


def delete_model_settings(service: AgentService) -> None:
    service.repository.delete_app_settings()


def test_model_settings(
    service: AgentService,
    request: ModelSettingsUpdateRequest,
) -> ModelTestResponse:
    overrides = _submitted_model_overrides(request)
    resolved = resolve_model_config(service.repository)
    config = ModelConfig(
        api_key=overrides.get("api_key", resolved.api_key),
        model=overrides.get("model", resolved.model),
        base_url=overrides.get("base_url", resolved.base_url),
        timeout_seconds=overrides.get("timeout_seconds", resolved.timeout_seconds),
        max_retries=overrides.get("max_retries", resolved.max_retries),
    )
    try:
        latency_ms = test_model_connection(config)
    except ModelTestError as error:
        raise ApiError(
            400,
            "model_test_failed",
            f"model connection test failed: {error.reason}",
            detail={"reason": error.reason},
        ) from error
    return ModelTestResponse(ok=True, model=config.model, latency_ms=latency_ms)


# ------------------------------------------------------------------- chat


def _chat_message_model(message: Any) -> ChatMessageModel:
    return ChatMessageModel(
        id=message.id,
        task_id=str(message.task_id),
        role=message.role,
        content=message.content,
        metadata=dict(getattr(message, "message_metadata", None) or {}),
        created_at=iso(getattr(message, "created_at", None)),
    )


def list_chat_messages(
    service: AgentService,
    task_id: UUID,
    *,
    before_id: int | None,
    limit: int,
) -> ChatMessageListResponse:
    try:
        task = service.repository.get_task(task_id)
    except NotFoundError as error:
        raise ApiError(404, "task_not_found", "task not found") from error
    messages, has_more = service.repository.list_chat_messages(
        task.id,
        before_id=before_id,
        limit=limit,
    )
    return ChatMessageListResponse(
        messages=[_chat_message_model(message) for message in messages],
        limit=limit,
        before_id=before_id,
        has_more=has_more,
    )


def prepare_chat_session(
    chat_service: ChatService,
    task_id: UUID,
    request: ChatMessageRequest,
):
    try:
        return chat_service.begin(task_id, request.content)
    except NotFoundError as error:
        raise ApiError(404, "task_not_found", "task not found") from error
    except ChatUnavailableError as error:
        raise ApiError(503, "chat_unavailable", "model settings are not configured") from error
    except ChatBusyError as error:
        raise ApiError(409, "chat_busy", "another chat stream is active for this task") from error
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from error


def format_chat_sse(event: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {data}\n\n"


def chat_event_stream(session):
    for event, payload in session.iter_events():
        yield format_chat_sse(event, payload)


# ----------------------------------------------------------------- review


def optional_artifact_path(
    service: AgentService,
    run_id: UUID,
    kind: str,
) -> Path | None:
    """Resolve an artifact path, treating missing artifacts as absent.

    Path-escape and other client errors from ``artifact_path`` still raise.
    """
    try:
        return artifact_path(service, run_id, kind)
    except ApiError as error:
        if error.status_code == 404 and error.code == "not_found":
            return None
        raise


def review_summary(service: AgentService, run_id: UUID) -> ReviewSummaryResponse:
    run = service.repository.get_run(run_id)
    artifacts = service.repository.list_artifacts(run.id)
    changed_files: list[ReviewChangedFile] = []
    diff_path = optional_artifact_path(service, run_id, "diff")
    if diff_path is not None:
        try:
            diff_text = diff_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            diff_text = ""
        changed_files = [
            ReviewChangedFile(
                path=str(item["path"]),
                additions=int(item["additions"]),
                deletions=int(item["deletions"]),
            )
            for item in parse_diff_stats(diff_text)
        ]

    validation: dict[str, Any] | None = None
    result_path = optional_artifact_path(service, run_id, "result")
    if result_path is not None:
        try:
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("validation"), dict):
            validation = payload["validation"]

    return ReviewSummaryResponse(
        run_id=str(run.id),
        task_id=str(run.task_id),
        status=run.status,
        stop_reason=run.stop_reason,
        error_code=run.error_code,
        error_message=run.error_message,
        source_unchanged=run.source_unchanged,
        finished_at=iso(run.finished_at),
        changed_files=changed_files,
        total_additions=sum(item.additions for item in changed_files),
        total_deletions=sum(item.deletions for item in changed_files),
        validation=validation,
        usage=dict(run.usage) if isinstance(run.usage, dict) else None,
        artifacts=[artifact_model(item) for item in artifacts],
    )
