"""Non-destructive PostgreSQL integration tests for storage and concurrency."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import delete, inspect
from sqlalchemy.exc import IntegrityError

from migration_agent.storage import (
    ConflictError,
    InvalidTransitionError,
    RunStatus,
    TaskRepository,
    TaskStatus,
    open_database,
)
from migration_agent.storage.models import Run, Task

POSTGRES_URL = os.environ.get("MIGRATION_AGENT_TEST_DATABASE_URL")


@pytest.fixture()
def service():
    if not POSTGRES_URL:
        pytest.skip("MIGRATION_AGENT_TEST_DATABASE_URL is not set")
    database = open_database(POSTGRES_URL)
    inspector = inspect(database.engine)
    if "tasks" not in inspector.get_table_names():
        pytest.fail("run 'alembic upgrade head' before the PostgreSQL tests")
    repository = TaskRepository(database.sessions)
    created: list = []
    try:
        yield repository, database, created
    finally:
        with database.sessions.begin() as session:
            for task_id in created:
                session.execute(delete(Task).where(Task.id == task_id))
        database.engine.dispose()


def _create_task(repository: TaskRepository, created: list):
    task = repository.create_task(
        source_path=f"/test/source/{uuid4()}",
        acceptance_path="/test/acceptance/test_contract.py",
        workspace_root="/test/work",
        source_commit="0" * 40,
        scope_include=["pkg/**"],
        core_files=["pkg/api.py"],
        budget={"max_model_calls": 4},
    )
    created.append(task.id)
    return task


def test_postgres_full_lifecycle_and_timezone(service):
    repository, _database, created = service
    task = _create_task(repository, created)
    run = repository.create_run(
        task.id,
        workspace_path="/test/work/task",
        source_commit=task.source_commit,
    )
    claimed = repository.claim_run(run.id, worker_id="postgres-worker", lease_seconds=60)

    assert claimed is not None
    assert claimed.lease_expires_at is not None
    assert claimed.lease_expires_at.tzinfo is not None
    assert repository.get_task(task.id).status == TaskStatus.RUNNING.value

    repository.mark_awaiting_confirmation(run.id, plan={"summary": "postgres plan"})
    repository.record_confirmation(run.id, approved=True)
    resumed = repository.claim_run(run.id, worker_id="postgres-worker-2")
    assert resumed is not None

    finished = repository.finish_run(
        run.id,
        RunStatus.SUCCEEDED,
        stop_reason="validation_passed",
        usage={"model_calls": 1},
        source_unchanged=True,
    )
    assert finished.status == RunStatus.SUCCEEDED.value
    assert repository.get_task(task.id).status == TaskStatus.SUCCEEDED.value
    assert [event.type for event in repository.list_events(run_id=run.id)][-1] == ("run_finished")


def test_postgres_rejects_two_active_runs_at_database_level(service):
    repository, database, created = service
    task = _create_task(repository, created)
    with database.sessions.begin() as session:
        session.add(
            Run(
                task_id=task.id,
                attempt=1,
                status=RunStatus.QUEUED.value,
                thread_id=f"thread-{uuid4()}",
                workspace_path="/test/work/one",
            )
        )

    with pytest.raises(IntegrityError):
        with database.sessions.begin() as session:
            session.add(
                Run(
                    task_id=task.id,
                    attempt=2,
                    status=RunStatus.AWAITING_CONFIRMATION.value,
                    thread_id=f"thread-{uuid4()}",
                    workspace_path="/test/work/two",
                )
            )

    assert len(repository.list_runs(task.id)) == 1


def test_postgres_concurrent_create_run_allows_one_winner(service):
    repository, _database, created = service
    task = _create_task(repository, created)
    barrier = Barrier(4)

    def attempt(index: int):
        barrier.wait(timeout=10)
        try:
            run = repository.create_run(
                task.id,
                workspace_path=f"/test/work/{index}",
            )
            return "created", run.id
        except (ConflictError, InvalidTransitionError) as error:
            return "rejected", error.code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    outcomes = [outcome for outcome, _value in results]
    assert outcomes.count("created") == 1
    assert outcomes.count("rejected") == 3
    assert len(repository.list_runs(task.id)) == 1
    assert repository.get_task(task.id).status == TaskStatus.QUEUED.value
