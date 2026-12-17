"""FastAPI application factory for the migration task service."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from migration_agent.agent.dispatcher import JobDispatcher
from migration_agent.agent.service import AgentService, ServiceError
from migration_agent.api.deps import lifespan
from migration_agent.api.errors import (
    ApiError,
    api_error_handler,
    error_response,
    request_validation_error_handler,
    service_error_handler,
    storage_error_handler,
    unhandled_error_handler,
)
from migration_agent.api.routes import router
from migration_agent.api.security import cors_origins_from_env, require_auth
from migration_agent.storage import StorageError


def create_app(
    *,
    service: AgentService | None = None,
    dispatcher: JobDispatcher | None = None,
    chat_model_factory=None,
) -> FastAPI:
    """Build the app without opening a database connection.

    Tests inject a service backed by temporary SQLite and a recording
    dispatcher.  Production callers leave ``service`` unset; ``deps.get_service``
    creates the engine lazily on the first request.  When ``dispatcher`` is
    unset, ``deps.get_dispatcher`` uses ``CeleryDispatcher`` if
    ``MIGRATION_AGENT_REDIS_URL`` is configured and ``NullDispatcher`` otherwise.
    """

    app = FastAPI(
        title="Migration Agent API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.service = service
    app.state.service_owned = False
    app.state.dispatcher = dispatcher
    app.state.chat_model_factory = chat_model_factory
    app.state.database = None
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_error_handler)
    app.add_exception_handler(ServiceError, service_error_handler)
    app.add_exception_handler(StorageError, storage_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)

    @app.middleware("http")
    async def authentication_middleware(request: Request, call_next):
        try:
            require_auth(request)
        except ApiError as error:
            return error_response(error.status_code, error.code, error.message)
        return await call_next(request)

    origins = cors_origins_from_env()
    if origins:
        # Added after the auth middleware so CORS is outermost and can answer
        # preflight requests and decorate authentication errors.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(origins),
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
        )

    app.include_router(router)
    return app


app = create_app()
