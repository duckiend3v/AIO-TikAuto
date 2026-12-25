"""Browser session lifecycle & singleton manager driven over CDP."""
from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from tikauto.core.browser import feed_actions
from tikauto.core.browser.cdp import (
    CdpConnection,
    CdpError,
    ProxySettings,
    find_browser_executable,
)

logger = logging.getLogger(__name__)

_HIDDEN_POSITION = (-10000, -10000)
_VISIBLE_POSITION = (120, 60)

__all__ = [
    "BrowserManager",
    "BrowserSession",
    "CdpConnection",
    "CdpError",
    "ProxySettings",
    "find_browser_executable",
]


class BrowserSession:
    """A dedicated Chrome process with its own profile, optional proxy and CDP control."""

    def __init__(
        self,
        job_id: str,
        account_id: str,
        profile_dir: Path,
        proxy: ProxySettings | None = None,
        cookies: str | None = None,
        start_hidden: bool = True,
        initial_url: str = "https://www.tiktok.com/",
        window_size: tuple[int, int] = (450, 840),
    ) -> None:
        self.job_id = job_id
        self.account_id = account_id
        self.profile_dir = profile_dir
        self.proxy = proxy
        self.cookies = cookies
        self.start_hidden = start_hidden
        self.initial_url = initial_url or "https://www.tiktok.com/"
        self.window_size = window_size

        self.process: subprocess.Popen | None = None
        self.port: int | None = None
        self._browser: CdpConnection | None = None
        self._page: CdpConnection | None = None
        self._window_id: int | None = None
        self.is_visible: bool = not start_hidden
        self._auth_attempts: dict[str, int] = {}
        self.proxy_auth_failed = False

    def start(self, timeout: float = 20.0) -> None:
        """Launch Chrome and connect to it. Raises CdpError if Chrome cannot be controlled."""
        if self.proxy and self.proxy.has_auth and self.proxy.scheme.startswith("socks"):
            raise CdpError("Chrome không hỗ trợ proxy SOCKS5 có tài khoản/mật khẩu. Hãy dùng proxy HTTP.")

        exe = find_browser_executable()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        port_file = self.profile_dir / "DevToolsActivePort"
        try:
            port_file.unlink()
        except FileNotFoundError:
            pass

        x, y = _HIDDEN_POSITION if self.start_hidden else _VISIBLE_POSITION
        width, height = self.window_size
        args = [
            exe,
            "--remote-debugging-port=0",
            f"--user-data-dir={self.profile_dir}",
            f"--window-position={x},{y}",
            f"--window-size={width},{height}",
            "--test-type",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--disable-blink-features=AutomationControlled",
            "--disable-infobars",
            "--disable-notifications",
            "--disable-popup-blocking",
            "about:blank",
        ]
        if self.proxy:
            args.append(f"--proxy-server={self.proxy.server_arg}")

        logger.info("Starting browser for %s (hidden=%s, proxy=%r)", self.job_id, self.start_hidden, self.proxy)
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        try:
            browser_ws_url = self._wait_for_devtools(port_file, timeout)
            self._browser = CdpConnection(browser_ws_url, f"{self.job_id}/browser")
            target_id = self._first_page_target()
            self._window_id = self._browser.call("Browser.getWindowForTarget", {"targetId": target_id}).get("windowId")
            self._page = CdpConnection(
                f"ws://127.0.0.1:{self.port}/devtools/page/{target_id}", f"{self.job_id}/page"
            )
            self._page.call("Page.enable")
            self._page.call("Network.enable")
            if self.proxy and self.proxy.has_auth:
                self._enable_proxy_auth()
            if self.cookies:
                self.inject_cookies(self.cookies)
            self.navigate(self.initial_url, wait=(self.initial_url == "about:blank"))
        except Exception:
            self.close()
            raise

    def _wait_for_devtools(self, port_file: Path, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process is not None and self.process.poll() is not None:
                raise CdpError(
                    "Chrome đã thoát ngay khi mở. Thường là do Profile này đang mở ở một cửa sổ "
                    "Chrome khác; hãy đóng cửa sổ đó rồi thử lại."
                )
            try:
                lines = port_file.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            if len(lines) >= 2 and lines[0].strip().isdigit():
                self.port = int(lines[0].strip())
                return f"ws://127.0.0.1:{self.port}{lines[1].strip()}"
            time.sleep(0.2)
        raise CdpError("Không kết nối được Chrome DevTools (hết thời gian chờ).")

    def _first_page_target(self) -> str:
        assert self._browser is not None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            targets = self._browser.call("Target.getTargets").get("targetInfos", [])
            for t in targets:
                if t.get("type") == "page":
                    return str(t["targetId"])
            time.sleep(0.2)
        raise CdpError("Không tìm thấy tab nào trong Chrome.")

    def _enable_proxy_auth(self) -> None:
        """Answer proxy authentication challenges with the stored credentials."""
        page = self._page
        proxy = self.proxy
        assert page is not None and proxy is not None

        def on_paused(params: dict[str, Any]) -> None:
            page.send_nowait("Fetch.continueRequest", {"requestId": params["requestId"]})

        def on_auth(params: dict[str, Any]) -> None:
            request_id = params["requestId"]
            if params.get("authChallenge", {}).get("source") != "Proxy":
                response = {"response": "Default"}
            else:
                attempts = self._auth_attempts.pop(request_id, 0) + 1
                if attempts > 1 or self.proxy_auth_failed:
                    if not self.proxy_auth_failed:
                        logger.warning("Proxy rejected credentials for %s", self.job_id)
                    self.proxy_auth_failed = True
                    response = {"response": "CancelAuth"}
                else:
                    self._auth_attempts[request_id] = attempts
                    response = {
                        "response": "ProvideCredentials",
                        "username": proxy.username,
                        "password": proxy.password,
                    }
            page.send_nowait(
                "Fetch.continueWithAuth", {"requestId": request_id, "authChallengeResponse": response}
            )

        page.on("Fetch.requestPaused", on_paused)
        page.on("Fetch.authRequired", on_auth)
        page.call("Fetch.enable", {"handleAuthRequests": True, "patterns": [{"urlPattern": "*"}]})

    @property
    def is_alive(self) -> bool:
        return (
            self.process is not None
            and self.process.poll() is None
            and self._page is not None
            and not self._page.closed
        )

    def close(self) -> None:
        """Close the CDP connections and terminate Chrome."""
        for conn in (self._page, self._browser):
            if conn is not None:
                conn.close()
        self._page = None
        self._browser = None
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=3.0)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None

    def detach(self) -> None:
        """Disconnect CDP but leave Chrome open for the user."""
        for conn in (self._page, self._browser):
            if conn is not None:
                conn.close()
        self._page = None
        self._browser = None

    def page_call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
        if self._page is None:
            raise CdpError("Chưa kết nối tới tab Chrome.")
        return self._page.call(method, params, timeout)

    def set_visible(self, visible: bool) -> bool:
        """Move the window onto the screen or off-screen."""
        if self._window_id is None or self._browser is None:
            return False
        x, y = _VISIBLE_POSITION if visible else _HIDDEN_POSITION
        width, height = self.window_size
        try:
            self._browser.call("Browser.setWindowBounds", {
                "windowId": self._window_id,
                "bounds": {"left": x, "top": y, "width": width, "height": height, "windowState": "normal"},
            })
        except CdpError as exc:
            logger.warning("Failed to set browser visibility: %s", exc)
            return False
        self.is_visible = visible
        return True

    def toggle_visibility(self) -> bool:
        self.set_visible(not self.is_visible)
        return self.is_visible

    def navigate(self, url: str, wait: bool = True, timeout: float = 30.0) -> None:
        """Navigate and, by default, wait until the document has finished loading."""
        result = self.page_call("Page.navigate", {"url": url}, timeout=timeout)
        if result.get("errorText"):
            raise CdpError(f"Không mở được {url}: {result['errorText']}")
        if wait:
            self.wait_for_load(timeout)

    def wait_for_load(self, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.evaluate_js("document.readyState") == "complete":
                return True
            time.sleep(0.3)
        return False

    def evaluate_js(self, expression: str, await_promise: bool = False) -> Any:
        """Evaluate JavaScript in the page and return its value, or None if it failed."""
        try:
            result = self.page_call("Runtime.evaluate", {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            })
        except CdpError as exc:
            logger.debug("evaluate_js failed: %s", exc)
            return None
        if "exceptionDetails" in result:
            logger.debug("evaluate_js raised in page: %s", result["exceptionDetails"].get("text"))
            return None
        return result.get("result", {}).get("value")

    def get_current_url(self) -> str:
        try:
            history = self.page_call("Page.getNavigationHistory")
            entries = history.get("entries", [])
            return str(entries[history.get("currentIndex", -1)].get("url", "")) if entries else ""
        except (CdpError, IndexError):
            return ""

    def get_cookies(self, urls: list[str]) -> list[dict[str, Any]]:
        return self.page_call("Network.getCookies", {"urls": urls}).get("cookies", [])

    def inject_cookies(self, cookie_string: str, domain: str = ".tiktok.com") -> int:
        """Set cookies from a raw ``name=value; name2=value2`` string."""
        injected = 0
        for part in cookie_string.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name.strip():
                self.page_call("Network.setCookie", {
                    "name": name.strip(),
                    "value": value.strip(),
                    "domain": domain,
                    "path": "/",
                    "secure": True,
                })
                injected += 1
        logger.info("Injected %d cookies into %s", injected, self.job_id)
        return injected

    def click_at(self, x: float, y: float) -> None:
        """Dispatch a real mouse click at viewport coordinates."""
        for event_type in ("mouseMoved", "mousePressed", "mouseReleased"):
            params: dict[str, Any] = {"type": event_type, "x": float(x), "y": float(y)}
            if event_type != "mouseMoved":
                params.update(button="left", clickCount=1)
            self.page_call("Input.dispatchMouseEvent", params)
            time.sleep(0.05)

    def insert_text(self, text: str) -> None:
        """Insert text at the focused element, as if typed or pasted."""
        self.page_call("Input.insertText", {"text": text})

    def press_enter(self) -> None:
        for event_type in ("rawKeyDown", "char", "keyUp"):
            params: dict[str, Any] = {
                "type": event_type,
                "key": "Enter",
                "code": "Enter",
                "windowsVirtualKeyCode": 13,
            }
            if event_type == "char":
                params["text"] = "\r"
            self.page_call("Input.dispatchKeyEvent", params)

    def press_key(self, key: str, code: str, vk_code: int) -> None:
        """Dispatch a trusted keyboard key press (rawKeyDown + keyUp) via CDP."""
        self.page_call("Input.dispatchKeyEvent", {
            "type": "rawKeyDown",
            "windowsVirtualKeyCode": vk_code,
            "code": code,
            "key": key,
        })
        time.sleep(0.05)
        self.page_call("Input.dispatchKeyEvent", {
            "type": "keyUp",
            "windowsVirtualKeyCode": vk_code,
            "code": code,
            "key": key,
        })

    # -- Delegated TikTok feed helpers -------------------------------------

    def dismiss_popups(self) -> None:
        feed_actions.dismiss_popups(self)

    def ensure_for_you_feed(self) -> bool:
        return feed_actions.ensure_for_you_feed(self)

    def scroll_page(self, delta_y: int = 900, container_selector: str | None = None) -> None:
        feed_actions.scroll_page(self, delta_y=delta_y, container_selector=container_selector)

    def _has_login_modal(self) -> bool:
        return feed_actions.has_login_modal(self)

    def has_captcha(self) -> bool:
        return feed_actions.has_captcha(self)

    def scroll_next_video(self) -> None:
        feed_actions.scroll_next_video(self)

    def click_like(self) -> bool:
        return feed_actions.click_like(self)

    def post_comment(self, comment_text: str) -> bool:
        return feed_actions.post_comment(self, comment_text)

    def _close_comment_drawer(self) -> None:
        feed_actions.close_comment_drawer(self)


def _profile_key(profile_dir: Path) -> str:
    return os.path.normcase(os.path.abspath(str(profile_dir)))


def _terminate_profile_browsers(profile_dir: Path) -> bool:
    """Stop any orphaned Chrome/Edge processes holding ``profile_dir`` (Windows)."""
    if os.name != "nt":
        return False
    target = str(profile_dir.resolve()).replace("'", "''")
    ps_script = (
        "$p = '" + target + "'; "
        "$procs = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" "
        "| Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($p, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 }; "
        "$killed = 0; "
        "foreach ($proc in $procs) { try { Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop; $killed++ } catch {} }; "
        "Write-Output $killed"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return res.returncode == 0 and any(ch.isdigit() and ch != "0" for ch in (res.stdout or ""))
    except Exception:
        return False


class BrowserManager:
    """Singleton registry tracking browser sessions by job id."""

    _instance: BrowserManager | None = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._sessions: dict[str, BrowserSession] = {}
        self._manual_processes: dict[str, subprocess.Popen] = {}
        self._lock = threading.RLock()
        base_dir = Path(os.path.expandvars(r"%LOCALAPPDATA%\AIO-TikAuto\profiles"))
        base_dir.mkdir(parents=True, exist_ok=True)
        self._profiles_base = base_dir

    @classmethod
    def get_instance(cls) -> BrowserManager:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = BrowserManager()
            return cls._instance

    def profile_dir(self, account_id: str) -> Path:
        clean_id = "".join(c if c.isalnum() or c in "._-" else "_" for c in account_id) or "default"
        return self._profiles_base / clean_id

    def _release_profile(self, profile_dir: Path, *, exclude_job_id: str | None = None) -> None:
        """Close any active managed/manual browser holding the same profile directory."""
        key = _profile_key(profile_dir)
        closed_any = False

        with self._lock:
            conflicting_ids = [
                jid
                for jid, sess in self._sessions.items()
                if jid != exclude_job_id and _profile_key(sess.profile_dir) == key
            ]
            conflicting_sessions = [self._sessions.pop(jid) for jid in conflicting_ids]
            manual_proc = self._manual_processes.pop(key, None)

        for sess in conflicting_sessions:
            logger.info("Closing conflicting session %s sharing profile %s", sess.job_id, profile_dir)
            try:
                sess.close()
                closed_any = True
            except Exception:
                pass

        if manual_proc is not None and manual_proc.poll() is None:
            logger.info("Closing manual browser holding profile %s", profile_dir)
            try:
                manual_proc.terminate()
                manual_proc.wait(timeout=3.0)
            except Exception:
                try:
                    manual_proc.kill()
                except Exception:
                    pass
            closed_any = True

        if closed_any:
            time.sleep(0.6)

    def start_session(
        self,
        job_id: str,
        account_id: str,
        proxy_url: str | None = None,
        cookies: str | None = None,
        start_hidden: bool = True,
        initial_url: str = "https://www.tiktok.com/",
        *,
        proxy: ProxySettings | None = None,
        window_size: tuple[int, int] = (450, 840),
        reuse: bool = False,
    ) -> BrowserSession:
        """Start a browser session, or return the live one for ``job_id`` when ``reuse`` is set."""
        profile_dir = self.profile_dir(account_id)
        with self._lock:
            existing = self._sessions.get(job_id)
            if existing is not None:
                if reuse and existing.is_alive:
                    return existing
                self._sessions.pop(job_id, None)
                existing.close()

        self._release_profile(profile_dir, exclude_job_id=job_id)

        if proxy is None and proxy_url:
            proxy = ProxySettings.from_url(proxy_url)

        session = BrowserSession(
            job_id=job_id,
            account_id=account_id,
            profile_dir=profile_dir,
            proxy=proxy,
            cookies=cookies,
            start_hidden=start_hidden,
            initial_url=initial_url,
            window_size=window_size,
        )
        try:
            session.start()
        except CdpError:
            # Recover if an orphaned Chrome/Edge process from an earlier run still locks profile_dir
            if _terminate_profile_browsers(profile_dir):
                time.sleep(0.8)
                session = BrowserSession(
                    job_id=job_id,
                    account_id=account_id,
                    profile_dir=profile_dir,
                    proxy=proxy,
                    cookies=cookies,
                    start_hidden=start_hidden,
                    initial_url=initial_url,
                    window_size=window_size,
                )
                session.start()
            else:
                raise

        with self._lock:
            self._sessions[job_id] = session
        return session

    def get_session(self, job_id: str) -> BrowserSession | None:
        with self._lock:
            return self._sessions.get(job_id)

    def has_session(self, job_id: str) -> bool:
        session = self.get_session(job_id)
        return session is not None and session.is_alive

    def is_visible(self, job_id: str) -> bool:
        session = self.get_session(job_id)
        return session.is_visible if session else False

    def toggle_visibility(self, job_id: str) -> bool:
        session = self.get_session(job_id)
        return session.toggle_visibility() if session else False

    def close_session(self, job_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(job_id, None)
        if session:
            session.close()

    def detach_all(self) -> None:
        """Disconnect from every session but leave the Chrome windows open."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.detach()

    def close_all(self) -> None:
        with self._lock:
            job_ids = list(self._sessions.keys())
        for jid in job_ids:
            self.close_session(jid)

    def open_manual_profile(self, account_id: str, proxy_url: str | None = None) -> subprocess.Popen:
        """Launch Chrome without automation so the user can use the profile by hand."""
        profile_dir = self.profile_dir(account_id)
        profile_dir.mkdir(parents=True, exist_ok=True)
        self._release_profile(profile_dir)
        args = [
            find_browser_executable(),
            f"--user-data-dir={profile_dir}",
            "--window-size=1000,800",
            "--test-type",
            "--no-first-run",
            "--no-default-browser-check",
            "https://www.tiktok.com/login",
        ]
        if proxy_url:
            args.append(f"--proxy-server={ProxySettings.from_url(proxy_url).server_arg}")
        proc = subprocess.Popen(args)
        with self._lock:
            self._manual_processes[_profile_key(profile_dir)] = proc
        return proc
