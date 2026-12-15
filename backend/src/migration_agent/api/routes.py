"""HTTP routes for the migration task service.

Routes stay thin: they validate the HTTP shape and delegate to
``service_adapter``.  No state-machine, preflight or artifact logic is
duplicated here.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import FileResponse

from migration_agent.api import service_adapter as adapter
from migration_agent.api.deps import DispatcherDep, ServiceDep
from migration_agent.api.schemas import (
    ArtifactListResponse,
    CancelResponse,
    ConfirmRequest,
    EventListResponse,
    QueuedResponse,
    RunResultResponse,
    StatusResponse,
    TaskCreateRequest,
    TaskResponse,
)
from migration_agent.api.security import require_auth

router = APIRouter(dependencies=[Depends(require_auth)])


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
