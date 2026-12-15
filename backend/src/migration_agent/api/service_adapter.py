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
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

from migration_agent.agent.budget import AgentBudget
from migration_agent.agent.dispatcher import JobDispatcher
from migration_agent.agent.runner import AgentRunConfig
from migration_agent.agent.service import AgentService
from migration_agent.api.errors import ApiError
from migration_agent.api.schemas import (
    ArtifactListResponse,
    ArtifactModel,
    CancelResponse,
    ConfirmRequest,
    EventListResponse,
    EventModel,
    PreflightResponse,
    QueuedResponse,
    RunDetail,
    RunResultResponse,
    StatusResponse,
    TaskCreateRequest,
    TaskDetail,
    TaskListItem,
    TaskListResponse,
    TaskResponse,
    artifact_model,
    event_model,
    iso,
    run_list_item,
    task_model,
)
from migration_agent.api.security import validate_allowed_images, validate_allowed_paths

logger = logging.getLogger(__name__)


def build_run_config(request: TaskCreateRequest) -> AgentRunConfig:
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
        )
    except ValueError as error:
        raise ApiError(422, "invalid_request", str(error)) from error


def _enqueue_or_cancel(
    service: AgentService,
    task_id: str,
    action: str,
    enqueue: Callable[[], None],
) -> None:
    try:
        enqueue()
    except Exception as error:
        cancelled = False
        try:
            cancelled = service.repository.cancel_task(task_id)
        except Exception:
            logger.exception("failed to compensate task %s after dispatch error", task_id)
        logger.exception(
            "failed to dispatch %s job for task %s; compensated=%s",
            action,
            task_id,
            cancelled,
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
    prepared = service.prepare_start(config)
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


def confirm_run(
    service: AgentService,
    run_id: UUID,
    request: ConfirmRequest,
    dispatcher: JobDispatcher,
) -> QueuedResponse | RunResultResponse:
    if request.approved:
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


def resume_run(
    service: AgentService,
    run_id: UUID,
    dispatcher: JobDispatcher,
) -> QueuedResponse:
    prepared = service.request_resume(run_id)
    action = prepared["enqueued"]
    enqueue_method = dispatcher.enqueue_start if action == "start" else dispatcher.enqueue_resume
    _enqueue_or_cancel(
        service,
        prepared["task_id"],
        action,
        lambda: enqueue_method(prepared["run_id"]),
    )
    return QueuedResponse(
        run_id=prepared["run_id"],
        task_id=prepared["task_id"],
        thread_id=prepared["thread_id"],
        status=prepared["status"],
        enqueued=action,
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
