"""Celery tasks that execute queued runs inside a worker process.

A task carries only ``run_id``.  Everything else (source, acceptance, target,
budget, model name) is rebuilt from the database by ``AgentService``.  The
service's CAS claim makes duplicate deliveries no-ops; these wrappers add
logging with ``run_id`` / ``task_id`` and bounded backoff retries for
transient infrastructure failures (database or broker connectivity).  Business
outcomes such as ``preflight_failed`` or ``run_not_claimable`` are returned or
handled by the service and are never retried here.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from celery import Task, shared_task
from kombu.exceptions import OperationalError as KombuOperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from migration_agent.agent.control import DB_RETRYABLE_ERRORS
from migration_agent.worker import runtime
from migration_agent.worker.celery_app import (
    TASK_EXECUTE_RESUME,
    TASK_EXECUTE_START,
    TASK_RECONCILE,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_BACKOFF_MAX_SECONDS = 60
RETRYABLE_ERRORS = (
    *DB_RETRYABLE_ERRORS,
    RedisConnectionError,
    RedisTimeoutError,
)
TRANSIENT_DISPATCH_ERRORS = (
    *RETRYABLE_ERRORS,
    KombuOperationalError,
    ConnectionError,
    TimeoutError,
)

TASK_OPTIONS: dict[str, Any] = {
    "bind": True,
    "autoretry_for": RETRYABLE_ERRORS,
    "retry_backoff": True,
    "retry_backoff_max": RETRY_BACKOFF_MAX_SECONDS,
    "retry_jitter": True,
    "retry_kwargs": {"max_retries": MAX_RETRIES},
    "acks_late": True,
    "reject_on_worker_lost": True,
    "ignore_result": True,
}


def _execute(task: Task, kind: str, run_id: Any) -> dict[str, Any]:
    run_id = str(run_id)
    request_id = getattr(task.request, "id", None)
    retries = getattr(task.request, "retries", 0)
    service = runtime.get_service()
    db_task_id: str | None = None
    try:
        db_task_id = str(service.repository.get_run(run_id).task_id)
    except Exception:
        db_task_id = None
    logger.info(
        "worker task received: kind=%s run_id=%s task_id=%s request_id=%s retries=%s",
        kind,
        run_id,
        db_task_id,
        request_id,
        retries,
    )
    if kind == "start":
        result = service.execute_start(run_id)
    else:
        result = service.execute_resume(run_id)
    if not isinstance(result, dict):
        result = {}
    compact = {
        "run_id": result.get("run_id") or run_id,
        "task_id": result.get("task_id") or db_task_id,
        "thread_id": result.get("thread_id"),
        "status": result.get("status"),
        "claimed": result.get("claimed", True),
        "stop_reason": result.get("stop_reason"),
    }
    logger.info(
        "worker task finished: kind=%s run_id=%s task_id=%s request_id=%s status=%s claimed=%s",
        kind,
        compact["run_id"],
        compact["task_id"],
        request_id,
        compact["status"],
        compact["claimed"],
    )
    return compact


@shared_task(name=TASK_EXECUTE_START, **TASK_OPTIONS)
def execute_start(self: Task, run_id: str) -> dict[str, Any]:
    """Claim and execute a queued run up to confirmation or a terminal state."""

    return _execute(self, "start", run_id)


@shared_task(name=TASK_EXECUTE_RESUME, **TASK_OPTIONS)
def execute_resume(self: Task, run_id: str) -> dict[str, Any]:
    """Claim and resume a queued run in the same graph thread."""

    return _execute(self, "resume", run_id)


def _dispatch_delay(run: Any) -> float:
    """Return the remaining recovery backoff for ``run`` in seconds."""

    not_before = getattr(run, "recovery_not_before", None)
    if not_before is None:
        return 0.0
    if not_before.tzinfo is None:
        not_before = not_before.replace(tzinfo=UTC)
    return max(0.0, (not_before - datetime.now(UTC)).total_seconds())


@shared_task(name=TASK_RECONCILE, **TASK_OPTIONS)
def reconcile_runs(self: Task) -> dict[str, Any]:
    """Interrupt expired leases, requeue recoverable runs and dispatch them."""

    service = runtime.get_service()
    actions = service.recover_interrupted_runs()
    if actions:
        from migration_agent.worker.dispatcher import CeleryDispatcher

        dispatcher = CeleryDispatcher(self.app)
        for item in actions:
            run_id = item.get("run_id")
            action = item.get("action")
            if not run_id or action not in {"start", "resume"}:
                continue
            try:
                # ``requeue_run`` records an exponential backoff deadline; the
                # job must not reach the worker before that deadline.
                delay = _dispatch_delay(service.repository.get_run(run_id))
                enqueue = (
                    dispatcher.enqueue_start if action == "start" else dispatcher.enqueue_resume
                )
                if delay > 0:
                    enqueue(run_id, countdown=delay)
                else:
                    enqueue(run_id)
            except Exception as error:
                transient = isinstance(error, TRANSIENT_DISPATCH_ERRORS)
                if transient:
                    logger.warning(
                        "transient dispatch failure for recovered %s job for run %s: %s: %s",
                        action,
                        run_id,
                        type(error).__name__,
                        error,
                    )
                else:
                    logger.exception(
                        "failed to dispatch recovered %s job for run %s",
                        action,
                        run_id,
                    )
                try:
                    run = service.repository.get_run(run_id)
                    try:
                        service.repository.append_event(
                            run.task_id,
                            "reconcile_dispatch_failed",
                            {
                                "run_id": run_id,
                                "action": action,
                                "transient": transient,
                                "error": type(error).__name__,
                            },
                            run_id=run.id,
                        )
                    except Exception:
                        logger.exception(
                            "failed to record reconcile dispatch failure for run %s",
                            run_id,
                        )
                    if not transient:
                        service.repository.cancel_task(run.task_id)
                except Exception:
                    logger.exception(
                        "failed to compensate requeued run %s after dispatch error",
                        run_id,
                    )
    logger.info(
        "reconcile task finished: actions=%s",
        len(actions),
    )
    return {"actions": actions}
