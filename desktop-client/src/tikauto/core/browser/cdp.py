"""Low-level Chrome DevTools Protocol (CDP) transport, proxy config, and browser discovery."""
from __future__ import annotations

import itertools
import json
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

logger = logging.getLogger(__name__)

_DEFAULT_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser_executable() -> str:
    """Find local Google Chrome or Microsoft Edge executable path."""
    for path_str in _DEFAULT_CHROME_PATHS:
        if path_str and Path(path_str).exists():
            return path_str
    raise FileNotFoundError(
        "Không tìm thấy Google Chrome hoặc Microsoft Edge trên máy tính để khởi chạy trình duyệt."
    )


class CdpError(RuntimeError):
    """A CDP command failed, timed out, or the connection is gone."""


@dataclass(frozen=True, slots=True)
class ProxySettings:
    scheme: str
    host: str
    port: int
    username: str = ""
    password: str = ""

    @classmethod
    def from_url(cls, url: str) -> ProxySettings:
        parts = urlsplit(url if "://" in url else f"http://{url}")
        if not parts.hostname or not parts.port:
            raise ValueError("Proxy phải có dạng scheme://[user:pass@]host:port.")
        return cls(
            scheme=(parts.scheme or "http").lower(),
            host=parts.hostname,
            port=parts.port,
            username=unquote(parts.username or ""),
            password=unquote(parts.password or ""),
        )

    @property
    def has_auth(self) -> bool:
        return bool(self.username or self.password)

    @property
    def server_arg(self) -> str:
        """Value for --proxy-server. Credentials are never put on the command line."""
        scheme = "socks5" if self.scheme.startswith("socks") else self.scheme
        return f"{scheme}://{self.host}:{self.port}"

    def __repr__(self) -> str:
        return f"ProxySettings({self.server_arg}, auth={'yes' if self.has_auth else 'no'})"


class _Pending:
    __slots__ = ("event", "response")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: dict[str, Any] | None = None


class CdpConnection:
    """One CDP WebSocket with a background reader thread."""

    def __init__(self, ws_url: str, name: str) -> None:
        self.name = name
        self._ws = connect(ws_url, open_timeout=5, close_timeout=2, max_size=64 * 1024 * 1024)
        self._ids = itertools.count(1)
        self._send_lock = threading.Lock()
        self._pending: dict[int, _Pending] = {}
        self._pending_lock = threading.Lock()
        self._listeners: dict[str, list[Callable[[dict[str, Any]], None]]] = {}
        self._closed = threading.Event()
        self._reader = threading.Thread(target=self._read_loop, name=f"cdp-{name}", daemon=True)
        self._reader.start()

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def on(self, method: str, handler: Callable[[dict[str, Any]], None]) -> None:
        """Register a handler for a CDP event. Handlers run on the reader thread."""
        self._listeners.setdefault(method, []).append(handler)

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
        """Send a command and wait for its result. Raises CdpError on error or timeout."""
        if self.closed:
            raise CdpError(f"Kết nối CDP '{self.name}' đã đóng.")
        cmd_id = next(self._ids)
        pending = _Pending()
        with self._pending_lock:
            self._pending[cmd_id] = pending
        try:
            self._send({"id": cmd_id, "method": method, "params": params or {}})
            if not pending.event.wait(timeout):
                raise CdpError(f"{method}: hết thời gian chờ phản hồi.")
        finally:
            with self._pending_lock:
                self._pending.pop(cmd_id, None)
        response = pending.response or {}
        if "error" in response:
            err = response["error"]
            raise CdpError(f"{method}: {err.get('message', err)}")
        if response.get("_closed"):
            raise CdpError(f"Kết nối CDP '{self.name}' đã đóng.")
        return response.get("result", {})

    def send_nowait(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Fire a command without waiting. Safe to call from an event handler."""
        if not self.closed:
            self._send({"id": next(self._ids), "method": method, "params": params or {}})

    def close(self) -> None:
        self._closed.set()
        try:
            self._ws.close()
        except Exception:
            pass

    def _send(self, message: dict[str, Any]) -> None:
        try:
            with self._send_lock:
                self._ws.send(json.dumps(message))
        except ConnectionClosed as exc:
            self._closed.set()
            raise CdpError(f"Kết nối CDP '{self.name}' đã đóng.") from exc

    def _read_loop(self) -> None:
        try:
            for raw in self._ws:
                try:
                    data = json.loads(raw)
                except ValueError:
                    continue
                if "id" in data:
                    with self._pending_lock:
                        pending = self._pending.get(data["id"])
                    if pending is not None:
                        pending.response = data
                        pending.event.set()
                elif "method" in data:
                    for handler in self._listeners.get(data["method"], ()):
                        try:
                            handler(data.get("params", {}))
                        except Exception:
                            logger.exception("CDP event handler for %s failed", data["method"])
        except ConnectionClosed:
            pass
        except Exception:
            logger.exception("CDP reader '%s' stopped unexpectedly", self.name)
        finally:
            self._closed.set()
            with self._pending_lock:
                waiting = list(self._pending.values())
            for pending in waiting:
                pending.response = {"_closed": True}
                pending.event.set()
