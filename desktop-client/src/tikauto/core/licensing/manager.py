from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal

from tikauto.infrastructure.api_client import ApiClient, ApiClientError

_REVOKED_CODES = frozenset(
    {
        "ACCOUNT_LOCKED",
        "SUBSCRIPTION_EXPIRED",
        "DEVICE_REVOKED",
        "SESSION_REVOKED",
    }
)


class LicensingManager(QObject):
    license_updated = pyqtSignal(dict)
    license_revoked = pyqtSignal(str)
    heartbeat_failed = pyqtSignal(str)

    def __init__(
        self,
        api_client: ApiClient,
        *,
        heartbeat_interval_seconds: int = 300,
        monotonic: Any = time.monotonic,
    ) -> None:
        super().__init__()
        if heartbeat_interval_seconds <= 0:
            raise ValueError("heartbeat_interval_seconds must be positive.")
        self._api = api_client
        self._interval = heartbeat_interval_seconds
        self._monotonic = monotonic
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._state_lock = threading.RLock()
        self._lease_deadline: float | None = None
        self._revoked = False

    @property
    def lease_remaining_seconds(self) -> float | None:
        with self._state_lock:
            if self._lease_deadline is None:
                return None
            return max(0.0, self._lease_deadline - self._monotonic())

    @property
    def is_authorized(self) -> bool:
        remaining = self.lease_remaining_seconds
        return remaining is not None and remaining > 0 and not self._revoked

    def start(self, initial_license: dict[str, Any] | None = None) -> None:
        if initial_license is not None:
            self._accept_license(initial_license)
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._heartbeat_loop,
                name="aio-tikauto-heartbeat",
                daemon=True,
            )
            self._thread.start()

    def stop(self, *, wait: bool = True, timeout: float = 3.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, timeout))

    def check_lease(self) -> bool:
        with self._state_lock:
            deadline = self._lease_deadline
            if self._revoked:
                return False
            if deadline is None:
                return True
            expired = self._monotonic() >= deadline
        if expired:
            self._revoke("LICENSE_LEASE_EXPIRED")
            return False
        return True

    def handle_api_error(self, error: ApiClientError) -> None:
        if error.code in _REVOKED_CODES:
            self._revoke(error.code)

    def _accept_license(self, payload: dict[str, Any]) -> None:
        try:
            server_time = _parse_datetime(payload["server_time"])
            lease_expiry = _parse_datetime(payload["lease_expires_at"])
            heartbeat_interval = int(payload["heartbeat_interval_seconds"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            self._revoke("INVALID_LICENSE_RESPONSE")
            raise ValueError("The server returned an invalid license lease.") from exc

        remaining = (lease_expiry - server_time).total_seconds()
        if remaining <= 0 or heartbeat_interval <= 0:
            self._revoke("LICENSE_LEASE_EXPIRED")
            return

        license_data = payload.get("entitlements")
        if not isinstance(license_data, dict):
            self._revoke("INVALID_LICENSE_RESPONSE")
            raise ValueError("The server returned invalid entitlements.")

        with self._state_lock:
            if self._revoked:
                return
            self._interval = min(self._interval, heartbeat_interval)
            self._lease_deadline = self._monotonic() + remaining
        self.license_updated.emit(license_data)

    def _heartbeat_loop(self) -> None:
        while not self._stop_event.is_set():
            if not self.check_lease():
                return
            try:
                payload = self._api.heartbeat()
                self._accept_license(payload)
            except ApiClientError as exc:
                if exc.code in _REVOKED_CODES:
                    self._revoke(exc.code)
                    return
                self.heartbeat_failed.emit(exc.code)
            except Exception:
                self.heartbeat_failed.emit("SERVICE_UNAVAILABLE")

            remaining = self.lease_remaining_seconds
            if remaining is None:
                self._revoke("LICENSE_LEASE_EXPIRED")
                return
            if self._stop_event.wait(min(self._interval, remaining)):
                return
            if not self.check_lease():
                return

    def _revoke(self, reason: str) -> None:
        with self._state_lock:
            if self._revoked:
                return
            self._revoked = True
            self._lease_deadline = None
        self._stop_event.set()
        try:
            self._api.clear_local_session()
        except Exception:
            pass
        self.license_revoked.emit(reason)


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Server timestamps must include a timezone.")
    return parsed.astimezone(UTC)
