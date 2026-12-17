"""Celery-backed implementation of the job dispatcher protocol."""

from __future__ import annotations

import logging
from uuid import UUID

from celery import Celery

from migration_agent.worker.celery_app import (
    QUEUE_RESUME,
    QUEUE_START,
    TASK_EXECUTE_RESUME,
    TASK_EXECUTE_START,
    get_celery_app,
)

logger = logging.getLogger(__name__)


def start_task_id(run_id: str) -> str:
    return f"start:{run_id}"


def resume_task_id(run_id: str) -> str:
    return f"resume:{run_id}"


class CeleryDispatcher:
    """Publish start/resume jobs to Redis; the message payload is only the run id.

    Deterministic task ids make duplicate enqueues easy to correlate in logs.
    Celery does not deduplicate by task id without a result backend, so real
    idempotency comes from the database CAS claim in ``AgentService``.
    """

    def __init__(self, app: Celery | None = None) -> None:
        self._app = app

    @property
    def app(self) -> Celery:
        return self._app if self._app is not None else get_celery_app()

    def enqueue_start(self, run_id: str | UUID, *, countdown: float | None = None) -> None:
        value = str(run_id)
        self._enqueue(
            TASK_EXECUTE_START,
            QUEUE_START,
            start_task_id(value),
            value,
            countdown=countdown,
        )

    def enqueue_resume(self, run_id: str | UUID, *, countdown: float | None = None) -> None:
        value = str(run_id)
        self._enqueue(
            TASK_EXECUTE_RESUME,
            QUEUE_RESUME,
            resume_task_id(value),
            value,
            countdown=countdown,
        )

    def _enqueue(
        self,
        task_name: str,
        queue: str,
        task_id: str,
        run_id: str,
        *,
        countdown: float | None = None,
    ) -> None:
        logger.info(
            "dispatching worker job: task=%s queue=%s run_id=%s task_id=%s countdown=%s",
            task_name,
            queue,
            run_id,
            task_id,
            countdown,
        )
        try:
            task = self.app.tasks[task_name]
        except KeyError as error:
            raise RuntimeError(f"task {task_name} is not registered on the Celery app") from error
        options: dict[str, object] = {}
        if countdown is not None and countdown > 0:
            options["countdown"] = countdown
        task.apply_async(args=[run_id], task_id=task_id, queue=queue, retry=False, **options)
