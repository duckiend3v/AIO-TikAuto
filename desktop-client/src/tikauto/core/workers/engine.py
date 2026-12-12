"""Thread-safe core task dispatcher and worker engine."""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from tikauto.core.workers.context import JobCancelledError, JobContext
from tikauto.core.workers.dummy_adapter import run_dummy_task
from tikauto.core.workers.models import Job, JobEvent, JobStatus, LogLevel
from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.infrastructure.secret_store import get_secret
from tikauto.integrations.registry import get_adapter

logger = logging.getLogger(__name__)


class _RunningJob:
    __slots__ = ("job_id", "context", "thread", "status")

    def __init__(self, job_id: str, context: JobContext, thread: threading.Thread) -> None:
        self.job_id = job_id
        self.context = context
        self.thread = thread
        self.status = JobStatus.RUNNING


class WorkerEngine:
    """
    Core thread pool dispatcher and job supervisor.
    Strictly isolated from UI frameworks (PyQt6).
    Enforces maximum concurrent workers, crash recovery, pause/resume,
    cancellation, and persistent logging to SQLite.
    """

    def __init__(
        self,
        owner_user_id: str,
        max_workers: int = 1,
        db: LocalDatabase | None = None,
    ) -> None:
        self.owner_user_id = str(owner_user_id).strip()
        if not self.owner_user_id:
            raise ValueError("owner_user_id cannot be empty")
        self._max_workers = max(1, int(max_workers))
        self._db = db or get_database()

        self._lock = threading.RLock()
        self._active_jobs: dict[str, _RunningJob] = {}
        self._event_listeners: list[Callable[[JobEvent], None]] = []
        self._status_listeners: list[Callable[[str, JobStatus, float], None]] = []
        self._queue_listeners: list[Callable[[], None]] = []

        # Run crash recovery on engine startup
        self.recover_interrupted_jobs()

    @property
    def max_workers(self) -> int:
        with self._lock:
            return self._max_workers

    @property
    def active_worker_count(self) -> int:
        """Count of jobs currently occupying execution slots (running + paused)."""
        with self._lock:
            return len(self._active_jobs)

    def update_max_workers(self, new_max: int) -> None:
        """Dynamically update maximum concurrent workers (e.g. from plan changes)."""
        with self._lock:
            self._max_workers = max(1, int(new_max))
        self._notify_queue_changed()
        self._dispatch_next()

    # -----------------------------------------------------------------------
    # Listener Registration
    # -----------------------------------------------------------------------

    def add_event_listener(self, listener: Callable[[JobEvent], None]) -> None:
        with self._lock:
            if listener not in self._event_listeners:
                self._event_listeners.append(listener)

    def remove_event_listener(self, listener: Callable[[JobEvent], None]) -> None:
        with self._lock:
            if listener in self._event_listeners:
                self._event_listeners.remove(listener)

    def add_status_listener(self, listener: Callable[[str, JobStatus, float], None]) -> None:
        with self._lock:
            if listener not in self._status_listeners:
                self._status_listeners.append(listener)

    def remove_status_listener(self, listener: Callable[[str, JobStatus, float], None]) -> None:
        with self._lock:
            if listener in self._status_listeners:
                self._status_listeners.remove(listener)

    def add_queue_listener(self, listener: Callable[[], None]) -> None:
        with self._lock:
            if listener not in self._queue_listeners:
                self._queue_listeners.append(listener)

    def remove_queue_listener(self, listener: Callable[[], None]) -> None:
        with self._lock:
            if listener in self._queue_listeners:
                self._queue_listeners.remove(listener)

    def _notify_event(self, event: JobEvent) -> None:
        with self._lock:
            listeners = list(self._event_listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                logger.exception("Error in event listener")

    def _notify_status(self, job_id: str, status: JobStatus, progress: float) -> None:
        with self._lock:
            listeners = list(self._status_listeners)
        for listener in listeners:
            try:
                listener(job_id, status, progress)
            except Exception:
                logger.exception("Error in status listener")

    def _notify_queue_changed(self) -> None:
        with self._lock:
            listeners = list(self._queue_listeners)
        for listener in listeners:
            try:
                listener()
            except Exception:
                logger.exception("Error in queue listener")

    # -----------------------------------------------------------------------
    # Crash Recovery
    # -----------------------------------------------------------------------

    def recover_interrupted_jobs(self) -> int:
        """Mark uncompleted jobs from previous app sessions as interrupted."""
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
        with self._db.transaction(self.owner_user_id) as txn:
            cursor = txn.execute(
                """
                UPDATE jobs
                SET status = 'interrupted',
                    finished_at = :finished_at
                WHERE owner_user_id = :owner_user_id
                  AND status IN ('running', 'paused')
                RETURNING id
                """,
                {"owner_user_id": self.owner_user_id, "finished_at": now},
            )
            interrupted_ids = [row[0] for row in cursor.fetchall()]

            for jid in interrupted_ids:
                event_id = str(uuid.uuid4())
                txn.execute(
                    """
                    INSERT INTO job_events
                        (id, owner_user_id, job_id, level, event_code, message, created_at)
                    VALUES
                        (:id, :owner_user_id, :job_id, 'warning', 'JOB_INTERRUPTED',
                         'Tác vụ bị gián đoạn do ứng dụng đóng đột ngột ở phiên trước.', :created_at)
                    """,
                    {
                        "id": event_id,
                        "owner_user_id": self.owner_user_id,
                        "job_id": jid,
                        "created_at": now,
                    },
                )

        if interrupted_ids:
            logger.info("Marked %d jobs as interrupted during startup.", len(interrupted_ids))
        return len(interrupted_ids)

    # -----------------------------------------------------------------------
    # Job Submission
    # -----------------------------------------------------------------------

    def submit_job(self, account_id: str | None, kind: str = "dummy_test", config: dict[str, Any] | None = None) -> str:
        """Create and queue a new job in the database, then trigger dispatching."""
        job_id = str(uuid.uuid4())
        config_data = config or {}
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")

        with self._db.transaction(self.owner_user_id) as txn:
            txn.execute(
                """
                INSERT INTO jobs
                    (id, owner_user_id, account_id, kind, config_json, status, progress_json, created_at)
                VALUES
                    (:id, :owner_user_id, :account_id, :kind, :config_json, 'queued', :progress_json, :created_at)
                """,
                {
                    "id": job_id,
                    "owner_user_id": self.owner_user_id,
                    "account_id": account_id,
                    "kind": kind,
                    "config_json": json.dumps(config_data, ensure_ascii=False),
                    "progress_json": json.dumps({"percent": 0.0}),
                    "created_at": now,
                },
            )

        self._record_event(
            job_id=job_id,
            level=LogLevel.INFO,
            code="JOB_QUEUED",
            message=f"Tác vụ đã được đưa vào hàng đợi chờ thực thi ({kind}).",
            timestamp=now,
        )
        self._notify_status(job_id, JobStatus.QUEUED, 0.0)
        self._notify_queue_changed()

        self._dispatch_next()
        return job_id

    def submit_batch(
        self,
        account_ids: list[str],
        kind: str = "dummy_test",
        config: dict[str, Any] | None = None,
    ) -> list[str]:
        """Queue multiple jobs at once for batch operations."""
        created_ids: list[str] = []
        for aid in account_ids:
            created_ids.append(self.submit_job(aid, kind, config))
        return created_ids

    # -----------------------------------------------------------------------
    # Dispatcher Logic
    # -----------------------------------------------------------------------

    def _dispatch_next(self) -> None:
        """Inspect queue and launch pending jobs up to the max_workers limit."""
        with self._lock:
            available_slots = self._max_workers - len(self._active_jobs)
            if available_slots <= 0:
                return

            conn = self._db.connect()
            try:
                rows = conn.execute(
                    """
                    SELECT id, account_id, kind, config_json
                    FROM jobs
                    WHERE owner_user_id = ?
                      AND status = 'queued'
                    ORDER BY created_at ASC
                    LIMIT ?
                    """,
                    (self.owner_user_id, available_slots),
                ).fetchall()
            finally:
                conn.close()

            for row in rows:
                if len(self._active_jobs) >= self._max_workers:
                    break
                self._spawn_worker(row["id"], row["account_id"], row["kind"], row["config_json"])

    def _spawn_worker(self, job_id: str, account_id: str | None, kind: str, config_json: str) -> None:
        """Prepare context, register running state, and start execution thread."""
        with self._lock:
            if job_id in self._active_jobs:
                return

        # Fetch account metadata & secrets
        context = self._build_context(job_id, account_id, config_json)

        # Mark running in database
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
        with self._db.transaction(self.owner_user_id) as txn:
            txn.execute(
                """
                UPDATE jobs
                SET status = 'running',
                    started_at = COALESCE(started_at, :now)
                WHERE id = :id AND owner_user_id = :owner_user_id
                """,
                {"id": job_id, "owner_user_id": self.owner_user_id, "now": now},
            )

        worker_thread = threading.Thread(
            target=self._worker_entrypoint,
            args=(job_id, kind, context),
            name=f"worker-{job_id[:8]}",
            daemon=True,
        )

        running_ref = _RunningJob(job_id, context, worker_thread)
        with self._lock:
            self._active_jobs[job_id] = running_ref

        self._record_event(
            job_id=job_id,
            level=LogLevel.INFO,
            code="JOB_STARTED",
            message=f"Bắt đầu thực thi luồng tác vụ {kind}.",
            timestamp=now,
            account_uid=context.account_uid,
        )
        self._notify_status(job_id, JobStatus.RUNNING, 0.0)
        self._notify_queue_changed()

        worker_thread.start()

    def _build_context(self, job_id: str, account_id: str | None, config_json: str) -> JobContext:
        """Hydrate account credentials, proxy config and callbacks into JobContext."""
        account_uid = "System"
        account_username = ""
        secrets: dict[str, str] = {}
        proxy_config: dict[str, Any] | None = None
        config: dict[str, Any] = {}

        try:
            config = json.loads(config_json) if config_json else {}
        except Exception:
            pass

        if account_id:
            conn = self._db.connect()
            try:
                acct = conn.execute(
                    """
                    SELECT external_id, username, secret_ref, proxy_id
                    FROM managed_accounts
                    WHERE id = ? AND owner_user_id = ?
                    """,
                    (account_id, self.owner_user_id),
                ).fetchone()

                if acct:
                    account_uid = acct["external_id"]
                    account_username = acct["username"] or ""
                    secret_ref = acct["secret_ref"]

                    # Load credentials from Windows Credential Manager
                    for key in ("password", "2fa", "cookie", "passmail", "oauth2"):
                        val = get_secret(self.owner_user_id, "account_secret", f"{secret_ref}:{key}")
                        if val:
                            secrets[key] = val

                    # Load proxy if assigned
                    if acct["proxy_id"]:
                        proxy_row = conn.execute(
                            """
                            SELECT scheme, host, port, secret_ref
                            FROM proxies
                            WHERE id = ? AND owner_user_id = ?
                            """,
                            (acct["proxy_id"], self.owner_user_id),
                        ).fetchone()
                        if proxy_row:
                            proxy_auth = None
                            if proxy_row["secret_ref"]:
                                p_cred = get_secret(self.owner_user_id, "proxy_secret", proxy_row["secret_ref"])
                                if p_cred and ":" in p_cred:
                                    u, p = p_cred.split(":", 1)
                                    proxy_auth = (u, p)
                            proxy_config = {
                                "scheme": proxy_row["scheme"],
                                "host": proxy_row["host"],
                                "port": proxy_row["port"],
                                "auth": proxy_auth,
                            }
            finally:
                conn.close()

        def _emit_cb(
            level: LogLevel | str,
            code: str,
            message: str,
            progress: float | None = None,
            metadata: dict[str, Any] | None = None,
        ) -> None:
            self._handle_worker_event(job_id, level, code, message, progress, metadata, account_uid)

        return JobContext(
            job_id=job_id,
            owner_user_id=self.owner_user_id,
            account_id=account_id,
            account_uid=account_uid,
            account_username=account_username,
            secrets=secrets,
            proxy_config=proxy_config,
            config=config,
            emit_event_fn=_emit_cb,
        )

    def _worker_entrypoint(self, job_id: str, kind: str, context: JobContext) -> None:
        """Supervises the task adapter execution and handles normal completion or errors."""
        final_status = JobStatus.COMPLETED
        error_msg = ""

        try:
            adapter = get_adapter(kind)
            if adapter is not None:
                adapter.execute(context)
            elif kind in ("dummy_test", "Dummy Test"):
                run_dummy_task(context)
            else:
                raise ValueError(f"Không tìm thấy adapter phù hợp cho loại tác vụ: {kind}")
        except JobCancelledError as exc:
            final_status = JobStatus.STOPPED
            error_msg = str(exc)
        except Exception as exc:
            final_status = JobStatus.FAILED
            error_msg = str(exc)
            logger.exception("Task error in job %s (%s)", job_id, kind)

        # Mark final status in SQLite and clean up active slot
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
        with self._db.transaction(self.owner_user_id) as txn:
            txn.execute(
                """
                UPDATE jobs
                SET status = :status,
                    finished_at = :finished_at
                WHERE id = :id AND owner_user_id = :owner_user_id
                """,
                {
                    "status": final_status.value,
                    "finished_at": now,
                    "id": job_id,
                    "owner_user_id": self.owner_user_id,
                },
            )

        if final_status == JobStatus.STOPPED:
            self._record_event(
                job_id=job_id,
                level=LogLevel.WARNING,
                code="JOB_STOPPED",
                message=f"Tác vụ đã dừng lại an toàn theo yêu cầu ({error_msg or 'Người dùng dừng'}).",
                timestamp=now,
                account_uid=context.account_uid,
            )
        elif final_status == JobStatus.FAILED:
            self._record_event(
                job_id=job_id,
                level=LogLevel.ERROR,
                code="JOB_FAILED",
                message=f"Tác vụ thất bại do lỗi ngoại lệ: {error_msg}",
                timestamp=now,
                account_uid=context.account_uid,
            )

        with self._lock:
            self._active_jobs.pop(job_id, None)

        self._notify_status(job_id, final_status, 100.0 if final_status == JobStatus.COMPLETED else -1.0)
        self._notify_queue_changed()

        # Chain to next waiting job
        self._dispatch_next()

    # -----------------------------------------------------------------------
    # Event Recording & Progress Tracking
    # -----------------------------------------------------------------------

    def _handle_worker_event(
        self,
        job_id: str,
        level: LogLevel | str,
        code: str,
        message: str,
        progress: float | None,
        metadata: dict[str, Any] | None,
        account_uid: str,
    ) -> None:
        """Handles event emission from worker threads."""
        lvl = LogLevel(level) if isinstance(level, str) else level
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")

        if progress is not None:
            pct = max(0.0, min(100.0, float(progress)))
            with self._db.transaction(self.owner_user_id) as txn:
                txn.execute(
                    """
                    UPDATE jobs
                    SET progress_json = :progress_json
                    WHERE id = :id AND owner_user_id = :owner_user_id
                    """,
                    {
                        "progress_json": json.dumps({"percent": pct}),
                        "id": job_id,
                        "owner_user_id": self.owner_user_id,
                    },
                )
            with self._lock:
                current_job = self._active_jobs.get(job_id)
                current_status = current_job.status if current_job else JobStatus.RUNNING
            self._notify_status(job_id, current_status, pct)

        self._record_event(job_id, lvl, code, message, now, metadata, account_uid)

    def _record_event(
        self,
        job_id: str,
        level: LogLevel,
        code: str,
        message: str,
        timestamp: str,
        metadata: dict[str, Any] | None = None,
        account_uid: str = "",
    ) -> None:
        """Persist structured job event to SQLite and alert listeners."""
        event_id = str(uuid.uuid4())
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)

        try:
            with self._db.transaction(self.owner_user_id) as txn:
                txn.execute(
                    """
                    INSERT INTO job_events
                        (id, owner_user_id, job_id, level, event_code, message, metadata_json, created_at)
                    VALUES
                        (:id, :owner_user_id, :job_id, :level, :event_code, :message, :metadata_json, :created_at)
                    """,
                    {
                        "id": event_id,
                        "owner_user_id": self.owner_user_id,
                        "job_id": job_id,
                        "level": level.value,
                        "event_code": code,
                        "message": message,
                        "metadata_json": meta_str,
                        "created_at": timestamp,
                    },
                )
        except Exception:
            logger.exception("Failed to write job event to SQLite")

        ev = JobEvent(
            id=event_id,
            owner_user_id=self.owner_user_id,
            job_id=job_id,
            level=level,
            event_code=code,
            message=message,
            metadata_json=meta_str,
            created_at=timestamp,
            account_uid=account_uid,
        )
        self._notify_event(ev)

    # -----------------------------------------------------------------------
    # Pause / Resume / Stop Controls
    # -----------------------------------------------------------------------

    def pause_job(self, job_id: str) -> bool:
        """Pause a running job at its next safe execution checkpoint. Retains slot."""
        with self._lock:
            running = self._active_jobs.get(job_id)
            if not running or running.status != JobStatus.RUNNING:
                return False
            running.context.pause_event.set()
            running.status = JobStatus.PAUSED

        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
        with self._db.transaction(self.owner_user_id) as txn:
            txn.execute(
                """
                UPDATE jobs SET status = 'paused'
                WHERE id = :id AND owner_user_id = :owner_user_id
                """,
                {"id": job_id, "owner_user_id": self.owner_user_id},
            )

        self._record_event(
            job_id=job_id,
            level=LogLevel.INFO,
            code="JOB_PAUSED",
            message="Tác vụ đã nhận lệnh tạm dừng tại điểm an toàn kế tiếp.",
            timestamp=now,
            account_uid=running.context.account_uid,
        )
        self._notify_status(job_id, JobStatus.PAUSED, -1.0)
        return True

    def resume_job(self, job_id: str) -> bool:
        """Resume execution of a paused job."""
        with self._lock:
            running = self._active_jobs.get(job_id)
            if not running or running.status != JobStatus.PAUSED:
                return False
            running.context.pause_event.clear()
            running.status = JobStatus.RUNNING

        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
        with self._db.transaction(self.owner_user_id) as txn:
            txn.execute(
                """
                UPDATE jobs SET status = 'running'
                WHERE id = :id AND owner_user_id = :owner_user_id
                """,
                {"id": job_id, "owner_user_id": self.owner_user_id},
            )

        self._record_event(
            job_id=job_id,
            level=LogLevel.INFO,
            code="JOB_RESUMED",
            message="Tác vụ được tiếp tục hoạt động trở lại.",
            timestamp=now,
            account_uid=running.context.account_uid,
        )
        self._notify_status(job_id, JobStatus.RUNNING, -1.0)
        return True

    def stop_job(self, job_id: str) -> bool:
        """Cancel an individual job whether it is running, paused, or queued."""
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")

        with self._lock:
            running = self._active_jobs.get(job_id)
            if running:
                running.context.cancel_event.set()
                # Clear pause flag so thread unblocks to see cancellation immediately
                running.context.pause_event.clear()
                return True

        # If not active, check if it was waiting in the queue
        with self._db.transaction(self.owner_user_id) as txn:
            cursor = txn.execute(
                """
                UPDATE jobs
                SET status = 'stopped',
                    finished_at = :finished_at
                WHERE id = :id AND owner_user_id = :owner_user_id AND status = 'queued'
                """,
                {"id": job_id, "owner_user_id": self.owner_user_id, "finished_at": now},
            )
            affected = cursor.rowcount > 0

        if affected:
            self._record_event(
                job_id=job_id,
                level=LogLevel.WARNING,
                code="JOB_STOPPED",
                message="Tác vụ đã được hủy khỏi hàng đợi chờ.",
                timestamp=now,
            )
            self._notify_status(job_id, JobStatus.STOPPED, 0.0)
            self._notify_queue_changed()
            return True

        return False

    def pause_all(self) -> None:
        """Pause all currently running jobs."""
        with self._lock:
            job_ids = [jid for jid, r in self._active_jobs.items() if r.status == JobStatus.RUNNING]
        for jid in job_ids:
            self.pause_job(jid)

    def resume_all(self) -> None:
        """Resume all currently paused jobs."""
        with self._lock:
            job_ids = [jid for jid, r in self._active_jobs.items() if r.status == JobStatus.PAUSED]
        for jid in job_ids:
            self.resume_job(jid)

    def stop_all(self) -> None:
        """
        Emergency stop / Kill-switch: Immediately cancel every running,
        paused, and queued job. Unblocks all worker threads.
        """
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")

        # 1. Signal cancellation to all active threads
        with self._lock:
            for running in self._active_jobs.values():
                running.context.cancel_event.set()
                running.context.pause_event.clear()

        # 2. Cancel all queued jobs directly in SQLite
        with self._db.transaction(self.owner_user_id) as txn:
            cursor = txn.execute(
                """
                UPDATE jobs
                SET status = 'stopped',
                    finished_at = :finished_at
                WHERE owner_user_id = :owner_user_id
                  AND status = 'queued'
                RETURNING id
                """,
                {"owner_user_id": self.owner_user_id, "finished_at": now},
            )
            queued_stopped = [row[0] for row in cursor.fetchall()]

            for qid in queued_stopped:
                txn.execute(
                    """
                    INSERT INTO job_events
                        (id, owner_user_id, job_id, level, event_code, message, created_at)
                    VALUES
                        (:id, :owner_user_id, :job_id, 'warning', 'JOB_STOPPED',
                         'Tác vụ đã bị dừng do lệnh dừng toàn bộ (Stop All / Kill-switch).', :created_at)
                    """,
                    {
                        "id": str(uuid.uuid4()),
                        "owner_user_id": self.owner_user_id,
                        "job_id": qid,
                        "created_at": now,
                    },
                )

        self._notify_queue_changed()
        logger.info("stop_all() executed for owner %s. Cancelled active threads + %d queued jobs.", self.owner_user_id, len(queued_stopped))

    def start_all(self) -> None:
        """Resume paused jobs and dispatch pending queued jobs."""
        self.resume_all()
        self._dispatch_next()

    # -----------------------------------------------------------------------
    # Query Helpers for UI
    # -----------------------------------------------------------------------

    def get_all_jobs(self, limit: int = 200) -> list[Job]:
        """Fetch latest jobs ordered by created_at DESC."""
        conn = self._db.connect()
        try:
            rows = conn.execute(
                """
                SELECT j.id, j.owner_user_id, j.account_id, j.kind, j.config_json,
                       j.status, j.progress_json, j.created_at, j.started_at, j.finished_at,
                       COALESCE(a.external_id, 'System') AS account_uid,
                       COALESCE(a.username, '') AS account_username
                FROM jobs j
                LEFT JOIN managed_accounts a ON j.account_id = a.id AND j.owner_user_id = a.owner_user_id
                WHERE j.owner_user_id = ?
                ORDER BY j.created_at DESC
                LIMIT ?
                """,
                (self.owner_user_id, limit),
            ).fetchall()
        finally:
            conn.close()

        return [
            Job(
                id=r["id"],
                owner_user_id=r["owner_user_id"],
                account_id=r["account_id"],
                kind=r["kind"],
                config_json=r["config_json"],
                status=JobStatus(r["status"]),
                progress_json=r["progress_json"],
                created_at=r["created_at"] or "",
                started_at=r["started_at"],
                finished_at=r["finished_at"],
                account_uid=r["account_uid"],
                account_username=r["account_username"],
            )
            for r in rows
        ]

    def get_recent_events(self, limit: int = 150) -> list[JobEvent]:
        """Fetch latest job events ordered by created_at DESC."""
        conn = self._db.connect()
        try:
            rows = conn.execute(
                """
                SELECT e.id, e.owner_user_id, e.job_id, e.level, e.event_code,
                       e.message, e.metadata_json, e.created_at,
                       COALESCE(a.external_id, 'System') AS account_uid
                FROM job_events e
                LEFT JOIN jobs j ON e.job_id = j.id AND e.owner_user_id = j.owner_user_id
                LEFT JOIN managed_accounts a ON j.account_id = a.id AND j.owner_user_id = a.owner_user_id
                WHERE e.owner_user_id = ?
                ORDER BY e.created_at DESC
                LIMIT ?
                """,
                (self.owner_user_id, limit),
            ).fetchall()
        finally:
            conn.close()

        return [
            JobEvent(
                id=r["id"],
                owner_user_id=r["owner_user_id"],
                job_id=r["job_id"],
                level=LogLevel(r["level"]),
                event_code=r["event_code"],
                message=r["message"],
                metadata_json=r["metadata_json"],
                created_at=r["created_at"] or "",
                account_uid=r["account_uid"],
            )
            for r in rows
        ]
