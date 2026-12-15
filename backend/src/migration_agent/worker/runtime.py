"""Process-local worker runtime: one database engine and service per process.

Worker tasks call :func:`get_service`; the database engine and
``AgentService`` are created once per process and disposed when the Celery
worker shuts down.  The API process never imports this module.

``configure_service_factory`` exists so tests can inject a SQLite-backed
service with a scripted model.  Production code leaves it unset and the
runtime builds ``AgentService(TaskRepository(database.sessions))`` from
``MIGRATION_AGENT_DATABASE_URL``.  The checkpointer DSN is derived from the
same environment variable by ``open_postgres_checkpointer`` when the service
runs a graph.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass

from migration_agent.agent.service import AgentService
from migration_agent.storage import Database, TaskRepository, open_database

_lock = threading.Lock()
_state: _RuntimeState | None = None
_service_factory: Callable[[], AgentService] | None = None


@dataclass
class _RuntimeState:
    pid: int
    database: Database | None
    service: AgentService


def configure_service_factory(factory: Callable[[], AgentService] | None) -> None:
    """Install a test service factory; clears cached state and disposes an owned engine.

    Tests should call this before the first ``get_service()`` in the process.
    """

    global _service_factory, _state
    previous = None
    with _lock:
        previous = _state
        _service_factory = factory
        _state = None
    if previous is not None and previous.database is not None:
        previous.database.engine.dispose()


def get_service() -> AgentService:
    """Return this process's service, creating the engine on first use."""

    global _state
    pid = os.getpid()
    state = _state
    if state is not None and state.pid == pid:
        return state.service
    with _lock:
        state = _state
        if state is not None and state.pid == pid:
            return state.service
        if _service_factory is not None:
            service = _service_factory()
            _state = _RuntimeState(pid=pid, database=None, service=service)
        else:
            database = open_database()
            service = AgentService(TaskRepository(database.sessions))
            _state = _RuntimeState(pid=pid, database=database, service=service)
        return _state.service


def dispose_runtime(*_args, clear_factory: bool = True, **_kwargs) -> None:
    """Release the process-local engine and clear the injected factory.

    ``worker_process_init`` calls :func:`reset_runtime`, which keeps a test or
    fault-injection factory alive across the worker boot; final shutdown calls
    this function with the default so no injected factory leaks to later use.
    """

    global _service_factory, _state
    with _lock:
        state = _state
        _state = None
        if clear_factory:
            _service_factory = None
    if state is not None and state.database is not None:
        state.database.engine.dispose()


def reset_runtime(*_args, **_kwargs) -> None:
    """Drop the cached service without touching a test-owned database."""

    dispose_runtime(clear_factory=False)
