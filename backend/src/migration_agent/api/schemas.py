"""Explicit Pydantic request and response models for the HTTP contract."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from migration_agent.context import MAX_BYTES_LIMIT, MAX_FILES_LIMIT
from migration_agent.timeutil import iso_utc


def _check_context_budget_consistency(max_context_bytes: int, max_context_chars: int) -> None:
    if max_context_bytes > max_context_chars:
        raise ValueError("max_context_bytes must not be greater than budget.max_context_chars")


class BudgetRequest(BaseModel):
    """Per-task budget overrides accepted by ``POST /tasks``."""

    model_config = ConfigDict(extra="forbid")

    max_model_calls: int = Field(default=40, ge=-1, le=1_000)
    max_tool_calls: int = Field(default=80, ge=-1, le=5_000)
    max_repair_rounds: int = Field(default=25, ge=-1, le=50)
    max_tokens: int = Field(
        default=1_300_000,
        ge=-1,
        le=20_000_000,
        description="Checked before each model call. A completed call can exceed the threshold.",
    )
    max_seconds: float = Field(default=900.0, gt=0, le=7_200)
    max_execute_turns: int = Field(default=25, ge=1, le=1_000)
    max_plan_attempts: int = Field(default=2, ge=1, le=100)
    max_tool_failures: int = Field(default=8, ge=1, le=100)
    max_context_chars: int = Field(default=120_000, ge=1_000, le=5_000_000)
    max_repeated_calls: int = Field(default=3, ge=2, le=50)


class TaskCreateRequest(BaseModel):
    """Create one migration task.

    Secret fields are deliberately absent and rejected by ``extra="forbid"``;
    the model API key is read from the worker environment instead.
    """

    model_config = ConfigDict(extra="forbid")

    source: str
    acceptance: str
    workspace_root: str = "work/agent-tasks"
    validation_mode: Literal["host", "docker"] = "host"
    target_project: str | None = None
    image: str = Field(
        default="migration-agent-runner:py312",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$",
    )
    timeout_seconds: float = Field(default=300.0, gt=0, le=7_200)
    budget: BudgetRequest = Field(default_factory=BudgetRequest)
    max_context_files: int = Field(default=12, ge=1, le=MAX_FILES_LIMIT)
    max_context_bytes: int = Field(default=40_000, ge=1, le=MAX_BYTES_LIMIT)
    model_name: str | None = None
    scope_include: list[str] = Field(default_factory=list)
    scope_exclude: list[str] = Field(default_factory=list)
    core_files: list[str] = Field(default_factory=list)
    source_commit: str | None = None

    @field_validator("source", "acceptance", "workspace_root")
    @classmethod
    def _non_blank_path(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("path must not be empty")
        return stripped

    @field_validator("target_project")
    @classmethod
    def _blank_target_project(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _context_limits_consistent(self) -> TaskCreateRequest:
        _check_context_budget_consistency(
            self.max_context_bytes,
            self.budget.max_context_chars,
        )
        return self


class TaskDraftCreateRequest(TaskCreateRequest):
    """Create a pending draft task without creating a run."""

    title: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)


class TaskDraftUpdateRequest(BaseModel):
    """Partial draft update; omitted fields keep their stored values."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    source: str | None = None
    acceptance: str | None = None
    workspace_root: str | None = None
    validation_mode: Literal["host", "docker"] | None = None
    target_project: str | None = None
    image: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$",
    )
    timeout_seconds: float | None = Field(default=None, gt=0, le=7_200)
    budget: BudgetRequest | None = None
    max_context_files: int | None = Field(default=None, ge=1, le=MAX_FILES_LIMIT)
    max_context_bytes: int | None = Field(default=None, ge=1, le=MAX_BYTES_LIMIT)
    model_name: str | None = None
    scope_include: list[str] | None = None
    scope_exclude: list[str] | None = None
    core_files: list[str] | None = None
    source_commit: str | None = None

    @field_validator("source", "acceptance", "workspace_root")
    @classmethod
    def _non_blank_optional_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("path must not be empty")
        return stripped

    @field_validator("target_project")
    @classmethod
    def _blank_optional_target_project(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _context_limits_consistent(self) -> TaskDraftUpdateRequest:
        if self.max_context_bytes is not None and self.budget is not None:
            _check_context_budget_consistency(
                self.max_context_bytes,
                self.budget.max_context_chars,
            )
        return self


class ConfirmRequest(BaseModel):
    """Approve or reject the paused plan."""

    model_config = ConfigDict(strict=True, extra="forbid")

    approved: bool


class RunResultResponse(BaseModel):
    """Summary returned by task start and plan confirmation."""

    schema_version: int = 1
    run_id: str
    task_id: str
    thread_id: str
    status: str
    stop_reason: str | None = None
    task_directory: str
    repository: str
    source: str
    validation_mode: str
    acceptance: str
    plan: dict[str, Any] | None = None
    confirmed: bool = False
    repair_round: int = 0
    validation: dict[str, Any] | None = None
    start_checkpoint: str | None = None
    checkpoint: str | None = None
    changed_files: list[str] = Field(default_factory=list)
    diff: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    source_unchanged: bool | None = None
    error: str | None = None
    finished_at: str | None = None
    trace: str | None = None
    result: str | None = None


class BudgetTopupRequest(BaseModel):
    """Additions to a paused run's budget before resuming from its checkpoint."""

    model_config = ConfigDict(extra="forbid")

    max_model_calls: int = Field(default=0, ge=0, le=1_000)
    max_tool_calls: int = Field(default=0, ge=0, le=5_000)
    max_repair_rounds: int = Field(default=0, ge=0, le=50)
    max_tokens: int = Field(default=0, ge=0, le=20_000_000)
    max_execute_turns: int = Field(default=0, ge=0, le=1_000)
    max_seconds: float = Field(default=0, ge=0, le=7_200)


class QueuedResponse(BaseModel):
    """A run was persisted as queued and a start/resume job was dispatched."""

    run_id: str
    task_id: str
    thread_id: str
    status: str
    enqueued: Literal["start", "resume"]


class RunDetail(BaseModel):
    """Persisted run fields exposed by the status views."""

    id: str
    task_id: str
    attempt: int = 1
    status: str
    stop_reason: str | None = None
    thread_id: str
    workspace_path: str
    start_checkpoint: str | None = None
    result_checkpoint: str | None = None
    plan: dict[str, Any] | None = None
    confirmation: str | None = None
    confirmed_at: str | None = None
    usage: dict[str, Any] | None = None
    recovery_attempts: int = 0
    recovery_not_before: str | None = None
    pause_requested: bool = False
    source_unchanged: bool | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class TaskDetail(BaseModel):
    """Task fields embedded in a run status response."""

    id: str
    status: str
    source_path: str
    acceptance_path: str


class EventModel(BaseModel):
    """One persisted repository event."""

    id: int
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class ArtifactModel(BaseModel):
    """One registered artifact index entry."""

    kind: str
    relative_path: str
    sha256: str
    byte_count: int


class PreflightResponse(BaseModel):
    """Read-only resume reconciliation summary."""

    schema_version: int
    run_id: str
    task_id: str
    status: str
    resumable: bool
    required_action: str
    checks: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    repair_actions: list[str] = Field(default_factory=list)
    graph: dict[str, Any] | None = None


class StatusResponse(BaseModel):
    """Run, task, events, artifacts and optional preflight in one view."""

    run: RunDetail
    task: TaskDetail
    events: list[EventModel] = Field(default_factory=list)
    artifacts: list[ArtifactModel] = Field(default_factory=list)
    preflight: PreflightResponse | None = None


class TaskModel(BaseModel):
    """Persisted task fields, including the configuration needed for a rerun."""

    id: str
    status: str
    title: str = ""
    description: str | None = None
    source_path: str
    source_commit: str | None = None
    acceptance_path: str
    target_project: str | None = None
    validation_mode: str
    image: str | None = None
    workspace_root: str
    scope_include: list[str] = Field(default_factory=list)
    scope_exclude: list[str] = Field(default_factory=list)
    core_files: list[str] = Field(default_factory=list)
    budget: dict[str, Any] = Field(default_factory=dict)
    run_config: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None


class RunListItem(BaseModel):
    """Run summary embedded in a task detail response."""

    id: str
    task_id: str
    attempt: int
    status: str
    thread_id: str
    workspace_path: str
    start_checkpoint: str | None = None
    result_checkpoint: str | None = None
    stop_reason: str | None = None
    confirmation: str | None = None
    confirmed_at: str | None = None
    plan: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    recovery_attempts: int = 0
    recovery_not_before: str | None = None
    pause_requested: bool = False
    source_unchanged: bool | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class TaskListItem(BaseModel):
    """One task summary for the task list endpoint."""

    id: str
    status: str
    title: str = ""
    description: str | None = None
    source_path: str
    acceptance_path: str
    validation_mode: str
    created_at: str | None = None
    updated_at: str | None = None
    latest_run: RunListItem | None = None


class TaskListResponse(BaseModel):
    """Paginated task list ordered newest first."""

    items: list[TaskListItem] = Field(default_factory=list)
    limit: int
    offset: int


class TaskResponse(BaseModel):
    """Task and all of its runs."""

    task: TaskModel
    runs: list[RunListItem] = Field(default_factory=list)


class EventListResponse(BaseModel):
    """Events ordered by ascending id; ``after_id`` is the reconnect cursor."""

    events: list[EventModel] = Field(default_factory=list)


class ArtifactListResponse(BaseModel):
    """Artifact index for one run."""

    artifacts: list[ArtifactModel] = Field(default_factory=list)


class CancelResponse(BaseModel):
    """Result of a cancellation request."""

    run_id: str
    task_id: str
    cancelled: bool


class PauseResponse(BaseModel):
    """Result of a pause request."""

    run_id: str
    task_id: str
    status: str
    pause_requested: bool


class ModelSettingsResponse(BaseModel):
    """Effective model settings; the API key is only ever returned masked."""

    configured: bool
    source: Literal["settings", "env", "none"]
    provider: str
    base_url: str
    model: str
    api_key_hint: str
    timeout_seconds: float
    max_retries: int
    updated_at: str | None = None


class ModelSettingsUpdateRequest(BaseModel):
    """Partial model override update; omitted or null fields stay unchanged."""

    model_config = ConfigDict(extra="forbid")

    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout_seconds: float | None = None
    max_retries: int | None = None


class ModelTestResponse(BaseModel):
    """Result of a minimal model connection test."""

    ok: bool = True
    model: str
    latency_ms: int


def iso(value: datetime | None) -> str | None:
    return iso_utc(value)


def task_model(task: Any) -> TaskModel:
    return TaskModel(
        id=str(task.id),
        status=task.status,
        title=getattr(task, "title", "") or "",
        description=getattr(task, "description", None),
        source_path=task.source_path,
        source_commit=task.source_commit,
        acceptance_path=task.acceptance_path,
        target_project=task.target_project,
        validation_mode=task.validation_mode,
        image=task.image,
        workspace_root=task.workspace_root,
        scope_include=list(task.scope_include or []),
        scope_exclude=list(task.scope_exclude or []),
        core_files=list(task.core_files or []),
        budget=dict(task.budget or {}),
        run_config=dict(task.run_config or {}),
        created_at=iso(task.created_at),
        updated_at=iso(task.updated_at),
    )


def run_list_item(run: Any) -> RunListItem:
    return RunListItem(
        id=str(run.id),
        task_id=str(run.task_id),
        attempt=run.attempt,
        status=run.status,
        thread_id=run.thread_id,
        workspace_path=run.workspace_path,
        start_checkpoint=run.start_checkpoint,
        result_checkpoint=run.result_checkpoint,
        stop_reason=run.stop_reason,
        confirmation=run.confirmation,
        confirmed_at=iso(run.confirmed_at),
        plan=run.plan,
        usage=run.usage,
        recovery_attempts=run.recovery_attempts,
        recovery_not_before=iso(run.recovery_not_before),
        pause_requested=bool(getattr(run, "pause_requested", False)),
        source_unchanged=run.source_unchanged,
        error_code=run.error_code,
        error_message=run.error_message,
        created_at=iso(run.created_at),
        started_at=iso(run.started_at),
        finished_at=iso(run.finished_at),
    )


def event_model(event: Any) -> EventModel:
    return EventModel(
        id=event.id,
        type=event.type,
        payload=dict(event.payload or {}),
        created_at=iso(event.created_at),
    )


def artifact_model(artifact: Any) -> ArtifactModel:
    return ArtifactModel(
        kind=artifact.kind,
        relative_path=artifact.relative_path,
        sha256=artifact.sha256,
        byte_count=artifact.byte_count,
    )


class ChatMessageRequest(BaseModel):
    """One user chat message; whitespace is stripped before validation."""

    model_config = ConfigDict(extra="forbid")

    content: str

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not 1 <= len(cleaned) <= 4000:
            raise ValueError("content must be between 1 and 4000 characters")
        return cleaned


class ChatMessageModel(BaseModel):
    """One persisted chat message."""

    id: int
    task_id: str
    role: Literal["user", "assistant"]
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class ChatMessageListResponse(BaseModel):
    """Ascending page of chat messages."""

    messages: list[ChatMessageModel] = Field(default_factory=list)
    limit: int
    before_id: int | None = None
    has_more: bool = False


class ReviewChangedFile(BaseModel):
    """Per-file diff statistics in a review summary."""

    path: str
    additions: int
    deletions: int


class DirectoryBrowseResponse(BaseModel):
    """Safe directory listing for the task-creation path picker."""

    path: str
    roots: list[str] = Field(default_factory=list)
    directories: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)


class NativePickResolveRequest(BaseModel):
    """Fingerprint of a native picker selection, resolved to an allowed-root path."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=512)
    kind: Literal["dir", "file"] = "dir"
    samples: list[str] = Field(default_factory=list, max_length=64)
    file_size: int | None = Field(default=None, ge=0)


class NativePickResolveResponse(BaseModel):
    """Absolute candidate paths inside the allowed roots matching the fingerprint."""

    path: str = ""
    roots: list[str] = Field(default_factory=list)
    candidates: list[str] = Field(default_factory=list)


class ReviewSummaryResponse(BaseModel):
    """Summary used by the completion card and review overlay."""

    run_id: str
    task_id: str
    status: str
    stop_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    source_unchanged: bool | None = None
    finished_at: str | None = None
    changed_files: list[ReviewChangedFile] = Field(default_factory=list)
    total_additions: int = 0
    total_deletions: int = 0
    validation: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    artifacts: list[ArtifactModel] = Field(default_factory=list)
