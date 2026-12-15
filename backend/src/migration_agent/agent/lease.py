"""Background lease heartbeat for one claimed worker run."""

from __future__ import annotations

import logging
import threading

from migration_agent.storage import TaskRepository

logger = logging.getLogger(__name__)
STOP_JOIN_TIMEOUT_SECONDS = 1.0


class LeaseHeartbeat:
    """Renew a claimed run's lease periodically while the worker executes it."""

    def __init__(
        self,
        repository: TaskRepository,
        run_id: str,
        worker_id: str,
        *,
        lease_seconds: float,
        interval_seconds: float | None = None,
    ) -> None:
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        interval = interval_seconds if interval_seconds is not None else lease_seconds / 3
        self._repository = repository
        self._run_id = run_id
        self._worker_id = worker_id
        self._lease_seconds = lease_seconds
        self.interval_seconds = max(0.01, float(interval))
        self._stop = threading.Event()
        self._lost = threading.Event()
        self._thread: threading.Thread | None = None
        self.lost_reason: str | None = None
        self.last_error: Exception | None = None

    @property
    def lost(self) -> bool:
        return self._lost.is_set()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run,
            name=f"lease-heartbeat-{self._run_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=STOP_JOIN_TIMEOUT_SECONDS)
            if thread.is_alive():
                logger.warning(
                    "lease heartbeat for run %s did not stop within %.1fs",
                    self._run_id,
                    STOP_JOIN_TIMEOUT_SECONDS,
                )
                return
        self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            try:
                renewed = self._repository.heartbeat(
                    self._run_id,
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                )
            except Exception as error:  # database outage: retry until the lease expires
                self.last_error = error
                logger.warning(
                    "lease heartbeat failed for run %s: %s: %s",
                    self._run_id,
                    type(error).__name__,
                    error,
                )
                continue
            if self._stop.is_set():
                return
            if not renewed:
                self.lost_reason = "lease_lost"
                self._lost.set()
                return
