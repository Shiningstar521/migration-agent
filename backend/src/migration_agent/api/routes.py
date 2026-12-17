"""HTTP routes for the migration task service.

Routes stay thin: they validate the HTTP shape and delegate to
``service_adapter``.  No state-machine, preflight or artifact logic is
duplicated here.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from migration_agent.api import fs_browser
from migration_agent.api import service_adapter as adapter
from migration_agent.api.deps import ChatServiceDep, DispatcherDep, ServiceDep
from migration_agent.api.schemas import (
    ArtifactListResponse,
    BudgetTopupRequest,
    CancelResponse,
    ChatMessageListResponse,
    ChatMessageRequest,
    ConfirmRequest,
    DirectoryBrowseResponse,
    EventListResponse,
    EventModel,
    ModelSettingsResponse,
    ModelSettingsUpdateRequest,
    ModelTestResponse,
    NativePickResolveRequest,
    NativePickResolveResponse,
    PauseResponse,
    QueuedResponse,
    ReviewSummaryResponse,
    RunResultResponse,
    StatusResponse,
    TaskCreateRequest,
    TaskDraftCreateRequest,
    TaskDraftUpdateRequest,
    TaskListResponse,
    TaskModel,
    TaskResponse,
)
from migration_agent.api.security import require_auth
from migration_agent.storage.repository import TASK_LIST_DEFAULT_LIMIT, TASK_LIST_MAX_LIMIT

router = APIRouter(dependencies=[Depends(require_auth)])


@router.get("/fs/browse", response_model=DirectoryBrowseResponse)
def browse_directories(path: str | None = Query(default=None)) -> DirectoryBrowseResponse:
    """List child directories within the allowed boundary for the path picker."""
    return DirectoryBrowseResponse(**fs_browser.browse(path))


@router.post("/fs/resolve-native", response_model=NativePickResolveResponse)
def resolve_native_pick(payload: NativePickResolveRequest) -> NativePickResolveResponse:
    """Resolve a native OS picker fingerprint to absolute paths inside the allowed roots."""
    return NativePickResolveResponse(
        **fs_browser.resolve_picked(
            payload.name,
            payload.samples,
            kind=payload.kind,
            file_size=payload.file_size,
        )
    )


@router.post("/tasks", response_model=QueuedResponse, status_code=status.HTTP_202_ACCEPTED)
def create_task(
    request: TaskCreateRequest,
    service: ServiceDep,
    dispatcher: DispatcherDep,
) -> QueuedResponse:
    """Persist a queued task/run and enqueue its start job.

    Execution happens in a worker via ``AgentService.execute_start``; this
    request does not call the model.
    """

    return adapter.start_task(service, request, dispatcher)


@router.post(
    "/tasks/drafts",
    response_model=TaskModel,
    status_code=status.HTTP_201_CREATED,
)
def create_draft_response(
    request: TaskDraftCreateRequest,
    service: ServiceDep,
) -> TaskModel:
    """Persist a pending draft task without creating a run or dispatching."""
    return adapter.create_draft(service, request)


@router.patch("/tasks/{task_id}", response_model=TaskModel)
def update_draft_response(
    task_id: UUID,
    request: TaskDraftUpdateRequest,
    service: ServiceDep,
) -> TaskModel:
    return adapter.update_draft(service, task_id, request)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft_response(task_id: UUID, service: ServiceDep) -> Response:
    adapter.delete_draft(service, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/tasks/{task_id}/start",
    response_model=QueuedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_draft_response(
    task_id: UUID,
    service: ServiceDep,
    dispatcher: DispatcherDep,
) -> QueuedResponse:
    return adapter.start_draft(service, task_id, dispatcher)


@router.get("/tasks", response_model=TaskListResponse)
def list_tasks(
    service: ServiceDep,
    limit: int = Query(
        default=TASK_LIST_DEFAULT_LIMIT,
        ge=1,
        le=TASK_LIST_MAX_LIMIT,
    ),
    offset: int = Query(default=0, ge=0),
) -> TaskListResponse:
    return adapter.list_tasks(service, limit=limit, offset=offset)


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def read_task(task_id: UUID, service: ServiceDep) -> TaskResponse:
    return adapter.task_detail(service, task_id)


@router.get("/runs/{run_id}", response_model=StatusResponse)
def read_run(run_id: UUID, service: ServiceDep) -> StatusResponse:
    return adapter.run_status(service, run_id, include_preflight=False)


@router.get("/runs/{run_id}/status", response_model=StatusResponse)
def read_run_status(
    run_id: UUID,
    service: ServiceDep,
    preflight: bool = Query(
        default=False,
        description=(
            "Diagnostic: compile the graph and inspect resume preconditions. "
            "Opens a checkpointer connection; avoid polling with this flag."
        ),
    ),
) -> StatusResponse:
    return adapter.run_status(service, run_id, include_preflight=preflight)


@router.get("/runs/{run_id}/events", response_model=EventListResponse)
def read_events(
    run_id: UUID,
    service: ServiceDep,
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1_000),
) -> EventListResponse:
    """Read persisted events ordered by ascending id.

    Rows include repository state transitions and projected agent trace
    events (with a ``trace:<seq>`` dedup key).  ``after_id`` is the reconnect
    cursor; this endpoint must not fabricate missing events.
    """

    return adapter.list_events(service, run_id, after_id=after_id, limit=limit)


def _event_cursor(query_after_id: int, header_value: str | None) -> int:
    if header_value is not None:
        text = header_value.strip()
        if text.isdigit():
            return int(text)
    return query_after_id


def _format_sse(event: EventModel) -> str:
    payload = json.dumps(
        event.model_dump(),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"id: {event.id}\nevent: {event.type}\ndata: {payload}\n\n"


@router.get("/runs/{run_id}/events/stream")
async def stream_events(
    run_id: UUID,
    request: Request,
    service: ServiceDep,
    after_id: int = Query(default=0, ge=0),
    poll_interval: float = Query(default=0.5, ge=0.25, le=5.0),
    heartbeat_interval: float = Query(default=15.0, ge=0.1, le=120.0),
) -> StreamingResponse:
    """Stream persisted events as Server-Sent Events.

    Each SSE message id is the ``events.id`` cursor.  ``Last-Event-ID`` takes
    precedence over ``after_id`` for browser reconnect.  The stream closes
    after the run reaches a terminal status or ``interrupted``; an interrupted
    run can be resumed later, so clients should reconnect with the last event
    id after recovery.  Heartbeat comments keep idle connections alive while a
    worker is running.
    """

    await run_in_threadpool(adapter.require_run, service, run_id)
    cursor = _event_cursor(after_id, request.headers.get("last-event-id"))

    async def generate() -> AsyncIterator[str]:
        nonlocal cursor
        last_heartbeat = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            events, terminal = await run_in_threadpool(
                adapter.event_stream_batch,
                service,
                run_id,
                after_id=cursor,
                limit=200,
            )
            if events:
                for event in events:
                    cursor = event.id
                    yield _format_sse(event)
                last_heartbeat = time.monotonic()
                continue
            if terminal:
                break
            now = time.monotonic()
            if now - last_heartbeat >= heartbeat_interval:
                yield ": keep-alive\n\n"
                last_heartbeat = now
            await asyncio.sleep(poll_interval)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/runs/{run_id}/artifacts", response_model=ArtifactListResponse)
def read_artifacts(run_id: UUID, service: ServiceDep) -> ArtifactListResponse:
    return adapter.list_artifacts(service, run_id)


@router.get("/runs/{run_id}/artifacts/{kind}")
def download_artifact(run_id: UUID, kind: str, service: ServiceDep) -> FileResponse:
    path = adapter.artifact_path(service, run_id, kind)
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=path.name,
    )


@router.post(
    "/runs/{run_id}/resume",
    response_model=QueuedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def resume_run(
    run_id: UUID,
    service: ServiceDep,
    dispatcher: DispatcherDep,
) -> QueuedResponse:
    """Requeue a queued or interrupted run and enqueue its next action.

    Queued runs without an approved plan are dispatched as ``start``; approved
    queued runs are preflighted and dispatched as ``resume``.  Interrupted runs
    follow the same recovery decision as the periodic reconciler and requeue
    with no backoff.
    """

    return adapter.resume_run(service, run_id, dispatcher)


@router.post(
    "/runs/{run_id}/confirm",
    response_model=QueuedResponse | RunResultResponse,
)
def confirm_run(
    run_id: UUID,
    request: ConfirmRequest,
    service: ServiceDep,
    dispatcher: DispatcherDep,
    response: Response,
) -> QueuedResponse | RunResultResponse:
    """Approve (queued and enqueued) or reject (completed) the paused plan."""

    result = adapter.confirm_run(service, run_id, request, dispatcher)
    if request.approved:
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post("/runs/{run_id}/budget-topup", response_model=QueuedResponse)
def budget_topup(
    run_id: UUID,
    request: BudgetTopupRequest,
    service: ServiceDep,
    dispatcher: DispatcherDep,
    response: Response,
) -> QueuedResponse:
    """Raise limits on a budget-paused run and resume from its checkpoint."""
    result = adapter.topup_budget(service, run_id, request, dispatcher)
    response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post("/runs/{run_id}/pause", response_model=PauseResponse)
def pause_run(
    run_id: UUID,
    service: ServiceDep,
    response: Response,
) -> PauseResponse:
    """Request a cooperative pause for a running run (idempotent)."""
    result, created = adapter.pause_run(service, run_id)
    response.status_code = status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK
    return result


@router.post("/runs/{run_id}/cancel", response_model=CancelResponse)
def cancel_run(run_id: UUID, service: ServiceDep) -> CancelResponse:
    """Request cancellation of the task that owns this run.

    The path uses the run id, but cancellation is task-level: the owning task
    and its active or interrupted run are cancelled.  Database state changes
    immediately.  A worker executing the graph observes cancellation
    cooperatively at node, model-call and tool-call boundaries; blocking model
    or validation calls finish before the worker stops.
    """

    return adapter.cancel_run(service, run_id)


@router.get("/settings/model", response_model=ModelSettingsResponse)
def read_model_settings(service: ServiceDep) -> ModelSettingsResponse:
    return adapter.get_model_settings(service)


@router.put("/settings/model", response_model=ModelSettingsResponse)
def write_model_settings(
    request: ModelSettingsUpdateRequest,
    service: ServiceDep,
) -> ModelSettingsResponse:
    return adapter.update_model_settings(service, request)


@router.delete("/settings/model", status_code=status.HTTP_204_NO_CONTENT)
def remove_model_settings(service: ServiceDep) -> Response:
    adapter.delete_model_settings(service)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/settings/model/test", response_model=ModelTestResponse)
def test_model_settings_endpoint(
    request: ModelSettingsUpdateRequest,
    service: ServiceDep,
) -> ModelTestResponse:
    return adapter.test_model_settings(service, request)


@router.get("/tasks/{task_id}/messages", response_model=ChatMessageListResponse)
def read_chat_messages(
    task_id: UUID,
    service: ServiceDep,
    before_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
) -> ChatMessageListResponse:
    return adapter.list_chat_messages(service, task_id, before_id=before_id, limit=limit)


@router.post("/tasks/{task_id}/messages")
def post_chat_message(
    task_id: UUID,
    request: ChatMessageRequest,
    chat_service: ChatServiceDep,
):
    session = adapter.prepare_chat_session(chat_service, task_id, request)
    return StreamingResponse(
        adapter.chat_event_stream(session),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
        background=BackgroundTask(session.release),
    )


@router.get("/runs/{run_id}/review", response_model=ReviewSummaryResponse)
def read_run_review(run_id: UUID, service: ServiceDep) -> ReviewSummaryResponse:
    return adapter.review_summary(service, run_id)
