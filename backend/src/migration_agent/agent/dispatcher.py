"""Job dispatch boundary for worker-side execution.

The API layer persists a run and then asks a dispatcher to schedule either a
start or a resume job.  ``NullDispatcher`` is the default logging no-op;
``worker.dispatcher.CeleryDispatcher`` implements the same protocol when
Redis is configured.
"""

from __future__ import annotations

import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class JobDispatcher(Protocol):
    def enqueue_start(self, run_id: str, *, countdown: float | None = None) -> None:
        """Schedule ``AgentService.execute_start`` for a queued run.

        ``countdown`` delays delivery by that many seconds when the backend
        supports delayed jobs; it is used to honour recovery backoff.
        """

    def enqueue_resume(self, run_id: str, *, countdown: float | None = None) -> None:
        """Schedule ``AgentService.execute_resume`` for a queued run."""


class NullDispatcher:
    """Default dispatcher used until a worker backend is configured."""

    def enqueue_start(self, run_id: str, *, countdown: float | None = None) -> None:
        logger.warning(
            "start job queued without a worker dispatcher: run_id=%s countdown=%s",
            run_id,
            countdown,
        )

    def enqueue_resume(self, run_id: str, *, countdown: float | None = None) -> None:
        logger.warning(
            "resume job queued without a worker dispatcher: run_id=%s countdown=%s",
            run_id,
            countdown,
        )
