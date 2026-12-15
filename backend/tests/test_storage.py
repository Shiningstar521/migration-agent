"""Task storage, state transitions and event ordering on a temporary SQLite file."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from migration_agent.storage import (
    ConflictError,
    DatabaseConfigError,
    InvalidTransitionError,
    NotFoundError,
    RunStatus,
    StorageError,
    TaskRepository,
    TaskStatus,
    normalize_database_url,
    open_database,
)
from migration_agent.storage.models import Base, Run


@pytest.fixture()
def repository(tmp_path):
    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'storage.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    try:
        yield TaskRepository(database.sessions)
    finally:
        database.engine.dispose()


def _task(repository: TaskRepository):
    return repository.create_task(
        source_path="/sources/pagination",
        acceptance_path="/acceptance/test_pagination_contract.py",
        workspace_root="/work/agent-tasks",
        source_commit="9c47b84e2af9dcca70c349e7567808d7ea5fc9c6",
        scope_include=["pkg/**"],
        scope_exclude=["pkg/ext/**"],
        core_files=["pkg/api.py"],
        budget={"max_model_calls": 12},
    )


def _queued_run(repository: TaskRepository):
    task = _task(repository)
    run = repository.create_run(
        task.id,
        workspace_path="/work/agent-tasks/task",
        source_commit=task.source_commit,
    )
    return task, run


def _running_run(repository: TaskRepository):
    task, run = _queued_run(repository)
    claimed = repository.claim_run(run.id, worker_id="worker-1", lease_seconds=60)
    assert claimed is not None
    return task, claimed


def _event_types(repository: TaskRepository, **kwargs):
    return [event.type for event in repository.list_events(**kwargs)]


def test_create_task_records_pending_state_and_event(repository):
    task = _task(repository)

    stored = repository.get_task(task.id)
    assert stored.status == TaskStatus.PENDING.value
    assert stored.source_commit == "9c47b84e2af9dcca70c349e7567808d7ea5fc9c6"
    assert stored.scope_include == ["pkg/**"]
    assert stored.scope_exclude == ["pkg/ext/**"]
    assert stored.core_files == ["pkg/api.py"]
    assert stored.budget == {"max_model_calls": 12}

    events = repository.list_events(task_id=task.id)
    assert [event.type for event in events] == ["task_created"]
    assert events[0].payload["source_path"] == "/sources/pagination"
    assert repository.list_runs(task.id) == []


def test_task_persists_run_config(repository):
    run_config = {
        "schema_version": 1,
        "timeout_seconds": 42.0,
        "max_context_files": 3,
        "max_context_bytes": 1_000,
        "model_name": "deepseek-flash",
        "base_url": "https://api.deepseek.com",
    }
    task = repository.create_task(
        source_path="/sources/pagination",
        acceptance_path="/acceptance/test_pagination_contract.py",
        workspace_root="/work/agent-tasks",
        run_config=run_config,
    )

    assert repository.get_task(task.id).run_config == run_config


def test_create_run_persists_start_checkpoint(repository):
    task = _task(repository)
    run = repository.create_run(
        task.id,
        workspace_path="/work/agent-tasks/task",
        start_checkpoint="abc1234",
    )

    assert repository.get_run(run.id).start_checkpoint == "abc1234"


def test_set_run_start_checkpoint_requires_running_worker(repository):
    _task_row, run = _running_run(repository)

    updated = repository.set_run_start_checkpoint(
        run.id,
        checkpoint="abc1234",
        worker_id="worker-1",
    )

    assert updated.start_checkpoint == "abc1234"
    assert repository.get_run(run.id).start_checkpoint == "abc1234"
    assert _event_types(repository, run_id=run.id)[-1] == "start_checkpoint_recorded"

    with pytest.raises(ConflictError):
        repository.set_run_start_checkpoint(
            run.id,
            checkpoint="def5678",
            worker_id="worker-2",
        )


def test_claim_run_sets_worker_lease_and_task_status(repository):
    task, run = _queued_run(repository)

    assert run.status == RunStatus.QUEUED.value
    assert repository.get_task(task.id).status == TaskStatus.QUEUED.value

    claimed = repository.claim_run(run.id, worker_id="worker-1", lease_seconds=60)
    assert claimed is not None
    assert claimed.status == RunStatus.RUNNING.value
    assert claimed.worker_id == "worker-1"
    assert claimed.lease_expires_at is not None
    assert claimed.started_at is not None
    assert repository.get_task(task.id).status == TaskStatus.RUNNING.value
    assert repository.claim_run(run.id, worker_id="worker-2") is None

    assert _event_types(repository, run_id=run.id) == ["run_created", "run_claimed"]


def test_second_active_run_is_rejected_by_repository(repository):
    task, run = _queued_run(repository)

    with pytest.raises(ConflictError) as captured:
        repository.create_run(task.id, workspace_path="/work/agent-tasks/other")

    assert captured.value.code == "active_run_exists"
    assert repository.get_active_run(task.id) is not None
    assert len(repository.list_runs(task.id)) == 1
    assert run.id == repository.get_active_run(task.id).id


def test_database_rejects_two_active_runs_even_without_repository(repository):
    task = _task(repository)
    with repository._sessions.begin() as session:
        session.add(
            Run(
                task_id=task.id,
                attempt=1,
                status=RunStatus.QUEUED.value,
                thread_id="thread-1",
                workspace_path="/work/one",
            )
        )

    with pytest.raises(IntegrityError):
        with repository._sessions.begin() as session:
            session.add(
                Run(
                    task_id=task.id,
                    attempt=2,
                    status=RunStatus.AWAITING_CONFIRMATION.value,
                    thread_id="thread-2",
                    workspace_path="/work/two",
                )
            )

    assert len(repository.list_runs(task.id)) == 1


def test_plan_confirmation_releases_worker_and_requeues(repository):
    task, run = _running_run(repository)
    plan = {
        "summary": "Migrate validators",
        "files": ["pkg/api.py"],
        "steps": ["Replace validator"],
        "validation": "Run the external contract",
        "risks": [],
    }

    awaiting = repository.mark_awaiting_confirmation(run.id, plan=plan)
    assert awaiting.status == RunStatus.AWAITING_CONFIRMATION.value
    assert awaiting.plan == plan
    assert awaiting.worker_id is None
    assert awaiting.lease_expires_at is None
    assert repository.get_task(task.id).status == TaskStatus.AWAITING_CONFIRMATION.value

    queued = repository.record_confirmation(run.id, approved=True)
    assert queued.status == RunStatus.QUEUED.value
    assert queued.confirmation == "approved"
    assert queued.confirmed_at is not None
    assert repository.get_task(task.id).status == TaskStatus.QUEUED.value

    resumed = repository.claim_run(run.id, worker_id="worker-2", lease_seconds=60)
    assert resumed is not None
    assert resumed.worker_id == "worker-2"
    assert _event_types(repository, run_id=run.id) == [
        "run_created",
        "run_claimed",
        "plan_ready",
        "plan_approved",
        "run_claimed",
    ]


def test_set_run_plan_updates_paused_run(repository):
    _task_row, run = _running_run(repository)
    repository.mark_awaiting_confirmation(run.id, plan={"summary": "old"})

    updated = repository.set_run_plan(run.id, plan={"summary": "new"})

    assert updated.plan == {"summary": "new"}
    assert repository.get_run(run.id).plan == {"summary": "new"}
    assert _event_types(repository, run_id=run.id)[-1] == "plan_reconciled"


def test_rejected_plan_cancels_run_and_task(repository):
    task, run = _running_run(repository)
    repository.mark_awaiting_confirmation(run.id, plan={"summary": "x"})

    rejected = repository.record_confirmation(run.id, approved=False)
    assert rejected.status == RunStatus.CANCELLED.value
    assert rejected.confirmation == "rejected"
    assert rejected.stop_reason == "plan_rejected"
    assert rejected.finished_at is not None
    assert repository.get_task(task.id).status == TaskStatus.CANCELLED.value
    assert repository.claim_run(run.id, worker_id="worker-2") is None

    with pytest.raises(InvalidTransitionError):
        repository.record_confirmation(run.id, approved=True)
    assert repository.cancel_task(task.id) is False


def test_finish_run_is_terminal(repository):
    task, run = _running_run(repository)
    usage = {"model_calls": 4, "tool_calls": 7, "total_tokens": 1200}

    finished = repository.finish_run(
        run.id,
        RunStatus.SUCCEEDED,
        stop_reason="validation_passed",
        usage=usage,
        source_unchanged=True,
        result_checkpoint="abc1234",
    )
    assert finished.status == RunStatus.SUCCEEDED.value
    assert finished.usage == usage
    assert finished.source_unchanged is True
    assert finished.result_checkpoint == "abc1234"
    assert finished.worker_id is None
    assert finished.finished_at is not None
    assert repository.get_task(task.id).status == TaskStatus.SUCCEEDED.value

    assert repository.heartbeat(run.id, worker_id="worker-1") is False
    assert repository.claim_run(run.id, worker_id="worker-2") is None
    with pytest.raises(InvalidTransitionError):
        repository.finish_run(run.id, RunStatus.FAILED)
    assert repository.cancel_task(task.id) is False
    assert _event_types(repository, run_id=run.id)[-1] == "run_finished"


def test_invalid_confirmation_does_not_append_events(repository):
    task, run = _queued_run(repository)
    before = _event_types(repository, task_id=task.id)

    with pytest.raises(InvalidTransitionError):
        repository.record_confirmation(run.id, approved=True)

    assert _event_types(repository, task_id=task.id) == before
    assert repository.get_run(run.id).status == RunStatus.QUEUED.value


def test_task_status_conflict_rolls_back_run_transition(repository, monkeypatch):
    task, run = _queued_run(repository)

    def fail(*_args, **_kwargs):
        raise ConflictError("forced task conflict", code="task_status_conflict")

    monkeypatch.setattr(TaskRepository, "_set_task_status", staticmethod(fail))
    with pytest.raises(ConflictError) as captured:
        repository.claim_run(run.id, worker_id="worker-1")

    assert captured.value.code == "task_status_conflict"
    monkeypatch.undo()
    reloaded = repository.get_run(run.id)
    assert reloaded.status == RunStatus.QUEUED.value
    assert reloaded.worker_id is None
    assert "run_claimed" not in _event_types(repository, run_id=run.id)
    assert repository.get_task(task.id).status == TaskStatus.QUEUED.value


def test_expired_lease_interrupts_and_blocks_stale_worker(repository):
    task, run = _running_run(repository)
    later = datetime.now(UTC) + timedelta(seconds=120)

    interrupted = repository.interrupt_expired_leases(now=later)
    assert interrupted == [run.id]

    stored = repository.get_run(run.id)
    assert stored.status == RunStatus.INTERRUPTED.value
    assert stored.worker_id is None
    assert stored.lease_expires_at is None
    assert repository.get_task(task.id).status == TaskStatus.INTERRUPTED.value
    assert repository.heartbeat(run.id, worker_id="worker-1") is False
    with pytest.raises(InvalidTransitionError):
        repository.finish_run(run.id, RunStatus.SUCCEEDED)

    requeued = repository.requeue_run(run.id)
    assert requeued.status == RunStatus.QUEUED.value
    assert repository.get_task(task.id).status == TaskStatus.QUEUED.value
    claimed = repository.claim_run(run.id, worker_id="worker-2", lease_seconds=60)
    assert claimed is not None
    assert claimed.worker_id == "worker-2"
    assert _event_types(repository, run_id=run.id)[-3:] == [
        "lease_expired",
        "run_requeued",
        "run_claimed",
    ]


def test_cancel_running_task_is_idempotent(repository):
    task, run = _running_run(repository)

    assert repository.cancel_task(task.id) is True
    stored = repository.get_run(run.id)
    assert stored.status == RunStatus.CANCELLED.value
    assert stored.finished_at is not None
    assert stored.worker_id is None
    assert repository.get_task(task.id).status == TaskStatus.CANCELLED.value
    assert repository.cancel_task(task.id) is False
    assert repository.heartbeat(run.id, worker_id="worker-1") is False
    with pytest.raises(InvalidTransitionError):
        repository.finish_run(run.id, RunStatus.SUCCEEDED)
    assert _event_types(repository, run_id=run.id)[-2:] == [
        "run_cancelled",
        "task_cancelled",
    ]


def test_cancel_task_rolls_back_when_task_status_changes(repository, monkeypatch):
    task, run = _running_run(repository)
    original = TaskRepository._set_task_status

    def stale_task_status(session, task_id, target, *, expected):
        return original(session, task_id, target, expected={"succeeded"})

    monkeypatch.setattr(
        TaskRepository,
        "_set_task_status",
        staticmethod(stale_task_status),
    )
    try:
        assert repository.cancel_task(task.id) is False
    finally:
        monkeypatch.undo()

    assert repository.get_run(run.id).status == RunStatus.RUNNING.value
    assert repository.get_task(task.id).status == TaskStatus.RUNNING.value
    assert "run_cancelled" not in _event_types(repository, run_id=run.id)


def test_events_resume_after_id_and_respect_limit(repository):
    task, run = _running_run(repository)
    repository.mark_awaiting_confirmation(run.id, plan={"summary": "x"})
    repository.record_confirmation(run.id, approved=True)

    events = repository.list_events(task_id=task.id)
    assert [event.id for event in events] == sorted(event.id for event in events)
    assert [event.type for event in events] == [
        "task_created",
        "run_created",
        "run_claimed",
        "plan_ready",
        "plan_approved",
    ]

    after_first = repository.list_events(task_id=task.id, after_id=events[0].id)
    assert [event.id for event in after_first] == [event.id for event in events[1:]]
    assert len(repository.list_events(task_id=task.id, limit=2)) == 2


def test_artifacts_are_unique_per_run_kind_and_path(repository):
    _task_row, run = _queued_run(repository)
    artifact = repository.record_artifact(
        run.id,
        kind="patch",
        relative_path="artifacts/agent.diff",
        sha256="a" * 64,
        byte_count=123,
    )

    assert artifact.kind == "patch"
    assert len(repository.list_artifacts(run.id)) == 1
    assert _event_types(repository, run_id=run.id)[-1] == "artifact_recorded"

    with pytest.raises(ConflictError) as captured:
        repository.record_artifact(
            run.id,
            kind="patch",
            relative_path="artifacts/agent.diff",
            sha256="b" * 64,
            byte_count=456,
        )
    assert captured.value.code == "artifact_exists"
    assert len(repository.list_artifacts(run.id)) == 1


def test_record_artifact_file_hashes_and_rejects_escape(repository, tmp_path):
    _task_row, run = _queued_run(repository)
    (tmp_path / "artifacts").mkdir()
    path = tmp_path / "artifacts" / "agent.diff"
    path.write_bytes(b"diff\n")

    artifact = repository.record_artifact_file(
        run.id,
        kind="patch",
        path=path,
        root=tmp_path,
    )

    assert artifact.relative_path == "artifacts/agent.diff"
    assert artifact.sha256 == hashlib.sha256(b"diff\n").hexdigest()
    assert artifact.byte_count == 5

    with pytest.raises(StorageError) as captured:
        repository.record_artifact_file(
            run.id,
            kind="patch",
            path=tmp_path.parent / "outside.txt",
            root=tmp_path,
        )
    assert captured.value.code == "artifact_path_escape"


def test_upsert_artifact_file_updates_existing_row(repository, tmp_path):
    _task_row, run = _queued_run(repository)
    path = tmp_path / "agent-trace.json"
    path.write_bytes(b"one")
    first = repository.upsert_artifact_file(
        run.id,
        kind="trace",
        path=path,
        root=tmp_path,
    )
    path.write_bytes(b"two")
    second = repository.upsert_artifact_file(
        run.id,
        kind="trace",
        path=path,
        root=tmp_path,
    )

    assert first.id == second.id
    assert len(repository.list_artifacts(run.id)) == 1
    assert second.sha256 == hashlib.sha256(b"two").hexdigest()
    assert _event_types(repository, run_id=run.id)[-2:] == [
        "artifact_recorded",
        "artifact_updated",
    ]


def test_missing_records_raise_not_found(repository):
    missing = uuid4()
    with pytest.raises(NotFoundError):
        repository.get_task(missing)
    with pytest.raises(NotFoundError):
        repository.get_run(missing)
    with pytest.raises(NotFoundError):
        repository.create_run(missing, workspace_path="/work/missing")
    assert repository.claim_run(missing, worker_id="worker-1") is None


def test_database_url_normalization_rejects_unsupported_sqlite_drivers():
    assert normalize_database_url("sqlite:///tmp.db") == "sqlite:///tmp.db"
    assert normalize_database_url("sqlite+pysqlite:///:memory:") == "sqlite+pysqlite:///:memory:"
    with pytest.raises(DatabaseConfigError):
        normalize_database_url("sqlite+aiosqlite:///tmp.db")
    with pytest.raises(DatabaseConfigError):
        normalize_database_url("sqlitegarbage://tmp.db")


def test_repository_rejects_invalid_worker_and_lease(repository):
    _task_row, run = _queued_run(repository)
    with pytest.raises(StorageError) as captured:
        repository.claim_run(run.id, worker_id=" ")
    assert captured.value.code == "invalid_worker"

    with pytest.raises(StorageError) as captured:
        repository.claim_run(run.id, worker_id="worker-1", lease_seconds=0)
    assert captured.value.code == "invalid_lease"


def test_release_run_requires_matching_worker_and_requeues(repository):
    task, run = _running_run(repository)

    assert repository.release_run(run.id, worker_id="worker-2", stop_reason="transient") is None
    assert repository.get_run(run.id).status == RunStatus.RUNNING.value

    released = repository.release_run(run.id, worker_id="worker-1", stop_reason="transient")
    assert released is not None
    assert released.status == RunStatus.QUEUED.value
    assert released.worker_id is None
    assert released.lease_expires_at is None
    assert repository.get_task(task.id).status == TaskStatus.QUEUED.value
    assert repository.heartbeat(run.id, worker_id="worker-1") is False
    events = repository.list_events(run_id=run.id)
    assert events[-1].type == "run_released"
    assert events[-1].payload["worker_id"] == "worker-1"
    assert events[-1].payload["reason"] == "transient"

    assert repository.claim_run(run.id, worker_id="worker-2", lease_seconds=60) is not None


def test_finish_and_await_reject_stale_worker_and_expired_lease(repository):
    _task, run = _running_run(repository)

    with pytest.raises(ConflictError) as wrong_worker:
        repository.finish_run(run.id, RunStatus.SUCCEEDED, worker_id="worker-2")
    assert wrong_worker.value.code == "run_not_owned"
    with pytest.raises(ConflictError) as wrong_worker:
        repository.mark_awaiting_confirmation(
            run.id,
            plan={"summary": "x"},
            worker_id="worker-2",
        )
    assert wrong_worker.value.code == "run_not_owned"

    with repository._sessions.begin() as session:
        session.execute(
            update(Run)
            .where(Run.id == run.id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )
    with pytest.raises(ConflictError) as stale:
        repository.finish_run(run.id, RunStatus.SUCCEEDED, worker_id="worker-1")
    assert stale.value.code == "lease_expired"
    with pytest.raises(ConflictError) as stale:
        repository.mark_awaiting_confirmation(
            run.id,
            plan={"summary": "x"},
            worker_id="worker-1",
        )
    assert stale.value.code == "lease_expired"

    # Repository-level administrative calls remain compatible when no worker is supplied.
    assert repository.finish_run(run.id, RunStatus.SUCCEEDED).status == RunStatus.SUCCEEDED.value


def test_requeue_tracks_recovery_backoff_attempts(repository):
    _task, run = _running_run(repository)
    repository.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))

    first = repository.requeue_run(run.id, recovery_backoff_seconds=30)
    assert first.recovery_attempts == 1
    assert first.recovery_not_before is not None
    future = first.recovery_not_before
    if future.tzinfo is None:
        future = future.replace(tzinfo=UTC)
    assert future > datetime.now(UTC)

    repository.claim_run(run.id, worker_id="worker-2", lease_seconds=60)
    repository.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))
    second = repository.requeue_run(run.id, recovery_backoff_seconds=30)
    assert second.recovery_attempts == 2


def test_fail_interrupted_run_marks_failed_once(repository):
    task, run = _running_run(repository)
    repository.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))

    failed = repository.fail_interrupted_run(
        run.id,
        stop_reason="recovery_exhausted",
        error_message="retry limit reached",
    )
    assert failed is not None
    assert failed.status == RunStatus.FAILED.value
    assert failed.stop_reason == "recovery_exhausted"
    assert failed.finished_at is not None
    assert repository.get_task(task.id).status == TaskStatus.FAILED.value
    assert _event_types(repository, run_id=run.id)[-1] == "recovery_failed"
    assert repository.fail_interrupted_run(run.id, stop_reason="again") is None


def test_list_runs_by_status_returns_interrupted_runs(repository):
    _task, run = _running_run(repository)
    repository.interrupt_expired_leases(now=datetime.now(UTC) + timedelta(seconds=120))

    interrupted = repository.list_runs_by_status(RunStatus.INTERRUPTED)
    assert [item.id for item in interrupted] == [run.id]
    assert repository.list_runs_by_status(RunStatus.QUEUED) == []


def test_append_trace_event_is_idempotent_by_sequence(repository):
    _task, run = _running_run(repository)
    payload = {"at": "2026-12-15T00:00:00+00:00", "node": "plan"}

    first = repository.append_trace_event(
        run.id,
        trace_seq=1,
        event="model_response",
        payload=payload,
    )
    second = repository.append_trace_event(
        run.id,
        trace_seq=1,
        event="model_response",
        payload=payload,
    )
    third = repository.append_trace_event(
        run.id,
        trace_seq=2,
        event="plan",
        payload={"plan": {"summary": "x"}},
    )

    assert first is not None
    assert second in {None, first}
    assert third is not None and third != first
    projected = [
        event
        for event in repository.list_events(run_id=run.id)
        if event.type in {"model_response", "plan"}
    ]
    assert [event.payload.get("trace_seq") for event in projected] == [1, 2]


def test_append_trace_event_propagates_non_dedup_integrity_errors(repository):
    _task, run = _running_run(repository)

    class FailingBeginSessions:
        def __init__(self, real):
            self.real = real

        def begin(self):
            raise IntegrityError("INSERT INTO events", {}, Exception("foreign key failed"))

        def __call__(self):
            return self.real()

    broken = TaskRepository(FailingBeginSessions(repository._sessions))
    with pytest.raises(IntegrityError):
        broken.append_trace_event(
            run.id,
            trace_seq=1,
            event="model_response",
            payload={"at": "2026-12-15T00:00:00+00:00", "event": "model_response"},
        )
