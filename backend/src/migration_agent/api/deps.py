"""Lazily created request dependencies.

Every dependency and path operation in this package is a plain ``def``
function.  FastAPI runs ordinary ``def`` handlers in its external threadpool,
so the synchronous SQLAlchemy sessions and ``AgentService`` never block the
event loop.  Do not convert these functions to ``async def`` unless the
blocking database work is explicitly moved to ``run_in_threadpool``.

The database engine is created on first use rather than at import time.  This
keeps ``import migration_agent.api.app`` side-effect free and lets tests inject
a service backed by a temporary SQLite database.
"""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request

from migration_agent.agent.chat import ChatService
from migration_agent.agent.dispatcher import JobDispatcher, NullDispatcher
from migration_agent.agent.service import AgentService
from migration_agent.storage import Database, TaskRepository, open_database

_DATABASE_LOCK = threading.Lock()
_SERVICE_LOCK = threading.Lock()
_DISPATCHER_LOCK = threading.Lock()


def ensure_database(app: FastAPI) -> Database:
    database = getattr(app.state, "database", None)
    if database is not None:
        return database
    with _DATABASE_LOCK:
        database = getattr(app.state, "database", None)
        if database is None:
            database = open_database()
            app.state.database = database
    return database


def get_service(request: Request) -> AgentService:
    service = getattr(request.app.state, "service", None)
    if service is not None:
        return service
    with _SERVICE_LOCK:
        service = getattr(request.app.state, "service", None)
        if service is None:
            database = ensure_database(request.app)
            service = AgentService(TaskRepository(database.sessions))
            request.app.state.service = service
            request.app.state.service_owned = True
    return service


ServiceDep = Annotated[AgentService, Depends(get_service)]


def _build_dispatcher() -> JobDispatcher:
    """Use Celery when a Redis broker is configured, otherwise the no-op recorder.

    Worker modules are imported lazily so importing the API app never pulls in
    Celery or opens a broker connection.
    """

    from migration_agent.worker.celery_app import redis_url_from_env

    if redis_url_from_env() is None:
        return NullDispatcher()
    from migration_agent.worker.dispatcher import CeleryDispatcher

    return CeleryDispatcher()


def get_dispatcher(request: Request) -> JobDispatcher:
    dispatcher = getattr(request.app.state, "dispatcher", None)
    if dispatcher is None:
        with _DISPATCHER_LOCK:
            dispatcher = getattr(request.app.state, "dispatcher", None)
            if dispatcher is None:
                dispatcher = _build_dispatcher()
                request.app.state.dispatcher = dispatcher
    return dispatcher


DispatcherDep = Annotated[JobDispatcher, Depends(get_dispatcher)]


def get_chat_service(request: Request) -> ChatService:
    service = get_service(request)
    factory = getattr(request.app.state, "chat_model_factory", None)
    return ChatService(service.repository, model_factory=factory)


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    database = getattr(app.state, "database", None)
    if database is not None:
        database.engine.dispose()
        app.state.database = None
    if getattr(app.state, "service_owned", False):
        app.state.service = None
        app.state.service_owned = False
