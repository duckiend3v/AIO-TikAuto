"""JobContext definition provided to every running worker task."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from tikauto.core.workers.models import LogLevel


class JobCancelledError(Exception):
    """Raised when a job is requested to stop at a safety checkpoint."""
    pass


@dataclass
class JobContext:
    """
    Execution context injected into each job adapter.
    Encapsulates credentials, proxy settings, cancellation/pause events,
    and a structured logging & progress callback.
    """
    job_id: str
    owner_user_id: str
    account_id: str | None
    account_uid: str
    account_username: str
    secrets: dict[str, str] = field(default_factory=dict)
    proxy_config: dict[str, Any] | None = None
    config: dict[str, Any] = field(default_factory=dict)
    pause_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    emit_event_fn: Callable[[LogLevel | str, str, str, float | None, dict[str, Any] | None], None] | None = None

    def emit_event(
        self,
        level: LogLevel | str,
        code: str,
        message: str,
        progress: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Log a structured milestone event and optionally update progress (0-100%)."""
        if self.emit_event_fn is not None:
            self.emit_event_fn(level, code, message, progress, metadata)

    def is_cancelled(self) -> bool:
        """Check whether the job has been asked to terminate immediately."""
        return self.cancel_event.is_set()

    def is_paused(self) -> bool:
        """Check whether the job is currently paused."""
        return self.pause_event.is_set()

    def check_point(self) -> None:
        """
        Check for pause or cancellation at a safe execution boundary.
        If paused, this method blocks cleanly until resumed or cancelled.
        If cancelled, raises JobCancelledError to unwind execution.
        """
        if self.cancel_event.is_set():
            raise JobCancelledError("Job was cancelled by user or kill-switch.")

        # If paused, wait until resumed or cancelled
        while self.pause_event.is_set():
            if self.cancel_event.is_set():
                raise JobCancelledError("Job was cancelled while paused.")
            time.sleep(0.2)
