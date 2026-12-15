"""Celery application factory for the migration worker.

Importing this module never connects to Redis or PostgreSQL.  The
module-level ``app`` attribute is resolved lazily through ``__getattr__`` so
``celery -A migration_agent.worker.celery_app worker`` works while plain
imports stay side-effect free.

Reliability settings and why they are chosen:

* ``task_acks_late`` + ``task_reject_on_worker_lost``: a message is acked only
  after the task finishes; a lost worker leaves it unacked so Redis redelivers
  it after ``visibility_timeout``.
* ``worker_prefetch_multiplier=1``: a worker does not hoard queued long jobs.
* ``broker_transport_options.visibility_timeout=7200``: only controls redelivery
  of unacked messages.  The service renews its 3600s lease by heartbeat and a
  periodic reconcile/requeue task repairs DB state after worker loss.
* No result backend and ``task_ignore_result``: PostgreSQL is the only source
  of run state.
* Deterministic task ids (``start:<run_id>`` / ``resume:<run_id>``) are set by
  ``CeleryDispatcher`` for tracing and log correlation.  Celery does not
  deduplicate messages by task id without a result backend, so real
  idempotency comes from the database CAS claim in ``AgentService``.
"""

from __future__ import annotations

import os
import threading
from typing import Any

from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown, worker_shutdown

REDIS_URL_ENV = "MIGRATION_AGENT_REDIS_URL"
QUEUE_START = "migration.start"
QUEUE_RESUME = "migration.resume"
QUEUE_MAINTENANCE = "migration.maintenance"
TASK_EXECUTE_START = "migration_agent.worker.tasks.execute_start"
TASK_EXECUTE_RESUME = "migration_agent.worker.tasks.execute_resume"
TASK_RECONCILE = "migration_agent.worker.tasks.reconcile_runs"
RECONCILE_INTERVAL_SECONDS = 60.0
DEFAULT_KEY_PREFIX = "migration_agent:"
VISIBILITY_TIMEOUT_SECONDS = 7200
BROKER_CONNECTION_TIMEOUT_SECONDS = 4
BROKER_SOCKET_TIMEOUT_SECONDS = 10

_lock = threading.Lock()
_apps: dict[tuple[str, str], Celery] = {}


def redis_url_from_env() -> str | None:
    """Return the configured Redis broker URL, or ``None`` when unset."""

    value = os.environ.get(REDIS_URL_ENV, "").strip()
    return value or None


def build_celery_config(
    redis_url: str,
    *,
    key_prefix: str = DEFAULT_KEY_PREFIX,
) -> dict[str, Any]:
    """Build the broker/task configuration shared by worker and dispatcher."""

    return {
        "broker_url": redis_url,
        "broker_connection_retry_on_startup": True,
        "broker_connection_timeout": BROKER_CONNECTION_TIMEOUT_SECONDS,
        "broker_transport_options": {
            "global_keyprefix": key_prefix,
            "visibility_timeout": VISIBILITY_TIMEOUT_SECONDS,
            "socket_connect_timeout": BROKER_CONNECTION_TIMEOUT_SECONDS,
            "socket_timeout": BROKER_SOCKET_TIMEOUT_SECONDS,
        },
        "result_backend": None,
        "task_ignore_result": True,
        "task_serializer": "json",
        "result_serializer": "json",
        "accept_content": ["json"],
        "task_always_eager": False,
        "task_acks_late": True,
        "task_reject_on_worker_lost": True,
        "worker_prefetch_multiplier": 1,
        "task_publish_retry": True,
        "task_publish_retry_policy": {
            "max_retries": 1,
            "interval_start": 0,
            "interval_step": 0.2,
            "interval_max": 0.5,
        },
        "task_default_queue": QUEUE_START,
        "task_routes": {
            TASK_EXECUTE_START: {"queue": QUEUE_START},
            TASK_EXECUTE_RESUME: {"queue": QUEUE_RESUME},
            TASK_RECONCILE: {"queue": QUEUE_MAINTENANCE},
        },
        "beat_schedule": {
            "migration-agent-reconcile": {
                "task": TASK_RECONCILE,
                "schedule": RECONCILE_INTERVAL_SECONDS,
            },
        },
        "enable_utc": True,
        "timezone": "UTC",
    }


def create_celery_app(
    *,
    redis_url: str | None = None,
    key_prefix: str = DEFAULT_KEY_PREFIX,
) -> Celery:
    """Create an isolated Celery app and register the worker tasks on it.

    Constructing the app does not open a broker connection; the connection is
    established when a task is published or when the worker starts.
    """

    resolved = redis_url or redis_url_from_env()
    if not resolved:
        raise RuntimeError(
            f"{REDIS_URL_ENV} is not set; configure the local Redis broker URL first"
        )
    app = Celery("migration_agent")
    app.conf.update(build_celery_config(resolved, key_prefix=key_prefix))

    from migration_agent.worker import runtime
    from migration_agent.worker import tasks as _tasks  # noqa: F401

    app.finalize()
    worker_process_init.connect(
        runtime.reset_runtime,
        weak=False,
        dispatch_uid="migration_agent_runtime_reset",
    )
    worker_shutdown.connect(
        runtime.dispose_runtime,
        weak=False,
        dispatch_uid="migration_agent_runtime_dispose",
    )
    worker_process_shutdown.connect(
        runtime.dispose_runtime,
        weak=False,
        dispatch_uid="migration_agent_runtime_dispose_child",
    )
    return app


def get_celery_app() -> Celery:
    """Return the cached default app for the Redis URL in the environment."""

    redis_url = redis_url_from_env()
    if redis_url is None:
        raise RuntimeError(
            f"{REDIS_URL_ENV} is not set; configure the local Redis broker URL first"
        )
    key = (redis_url, DEFAULT_KEY_PREFIX)
    with _lock:
        app = _apps.get(key)
        if app is None:
            app = create_celery_app(redis_url=redis_url)
            _apps[key] = app
    return app


def reset_celery_apps() -> None:
    """Drop cached default apps (used by tests after changing the environment)."""

    with _lock:
        _apps.clear()


def __getattr__(name: str) -> Any:
    if name in {"app", "celery"}:
        return get_celery_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
