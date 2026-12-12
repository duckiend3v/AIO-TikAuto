"""Browser Automation Session & Manager using Chrome DevTools Protocol (CDP)."""
from __future__ import annotations

import json
import logging
import os
import random
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
import urllib.request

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


def get_free_port() -> int:
    """Find a random available TCP port for Chrome remote debugging."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("", 0))
        return s.getsockname()[1]


class BrowserSession:
    """
    Encapsulates a dedicated Chrome browser instance with its own profile, proxy,
    CDP connection, and instant Show/Hide (Off-screen <-> On-screen) toggling.
    """

    def __init__(
        self,
        job_id: str,
        account_id: str,
        profile_dir: Path,
        proxy_url: str | None = None,
        cookies: str | None = None,
        start_hidden: bool = True,
        initial_url: str = "https://www.tiktok.com/",
    ) -> None:
        self.job_id = job_id
        self.account_id = account_id
        self.profile_dir = profile_dir
        self.proxy_url = proxy_url
        self.cookies = cookies
        self.start_hidden = start_hidden
        self.initial_url = initial_url or "https://www.tiktok.com/"

        self.port: int = get_free_port()
        self.process: subprocess.Popen | None = None
        self._browser_ws_url: str | None = None
        self._browser_ws = None
        self._page_ws = None
        self._window_id: int | None = None
        self.is_visible: bool = not start_hidden
        self._msg_id = 0
        self._browser_lock = threading.Lock()
        self._page_lock = threading.Lock()

    def start(self) -> None:
        """Launch Chrome process and establish CDP connections."""
        exe = find_browser_executable()
        self.profile_dir.mkdir(parents=True, exist_ok=True)

        init_pos = "-10000,-10000" if self.start_hidden else "120,80"
        args = [
            exe,
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={str(self.profile_dir)}",
            f"--window-position={init_pos}",
            "--window-size=440,840",
            "--test-type",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-session-crashed-bubble",
            "--disable-blink-features=AutomationControlled",
            "--disable-infobars",
            "--disable-notifications",
            "--disable-popup-blocking",
            self.initial_url,
        ]

        if self.proxy_url:
            args.append(f"--proxy-server={self.proxy_url}")

        logger.info(
            "Starting browser session for job %s on port %d (hidden: %s)",
            self.job_id,
            self.port,
            self.start_hidden,
        )
        self.process = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Wait for debugging port ready
        deadline = time.monotonic() + 10.0
        connected = False
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=1.0) as resp:
                    data = json.loads(resp.read().decode())
                    self._browser_ws_url = data.get("webSocketDebuggerUrl")
                    connected = True
                    break
            except Exception:
                time.sleep(0.3)

        if not connected or not self._browser_ws_url:
            self.close()
            raise RuntimeError(f"Không thể kết nối Chrome DevTools trên cổng {self.port}.")

        # Connect Browser WebSocket
        self._browser_ws = connect(self._browser_ws_url, open_timeout=5, close_timeout=2)

        # Locate active page target and connect
        time.sleep(1.0)
        target_id = self._get_active_target_id()
        if target_id:
            try:
                res = self._send_browser_cmd("Browser.getWindowForTarget", {"targetId": target_id})
                self._window_id = res.get("result", {}).get("windowId")
            except Exception as e:
                logger.warning("Could not determine browser windowId: %s", e)

        # Connect page websocket
        self._connect_page_ws()

        # Inject cookies if provided
        if self.cookies:
            self.inject_cookies(self.cookies, redirect_url=self.initial_url)

    def _get_active_target_id(self) -> str | None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=2.0) as resp:
                tabs = json.loads(resp.read().decode())
                for t in tabs:
                    if t.get("type") == "page":
                        return t.get("id")
        except Exception:
            pass
        return None

    def _connect_page_ws(self) -> None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=2.0) as resp:
                tabs = json.loads(resp.read().decode())
                page_tabs = [
                    t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
                ]
                chosen = next(
                    (t for t in page_tabs if "tiktok.com" in str(t.get("url", "")).lower()),
                    page_tabs[0] if page_tabs else None,
                )
                if chosen:
                    self._page_ws = connect(
                        chosen["webSocketDebuggerUrl"], open_timeout=5, close_timeout=2
                    )
        except Exception as e:
            logger.warning("Failed to connect page websocket: %s", e)

    def _send_ws_cmd(
        self,
        ws: Any,
        lock: threading.Lock,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float = 5.0,
        max_frames: int = 50,
    ) -> dict[str, Any]:
        """Send a CDP command and filter frames by command id to skip async events."""
        with lock:
            self._msg_id += 1
            cmd_id = self._msg_id
            msg: dict[str, Any] = {"id": cmd_id, "method": method}
            if params is not None:
                msg["params"] = params
            ws.send(json.dumps(msg))

            deadline = time.monotonic() + timeout
            for _ in range(max_frames):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                raw = ws.recv(timeout=remaining)
                data = json.loads(raw)
                if data.get("id") == cmd_id:
                    return data
        return {}

    def _send_browser_cmd(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._browser_ws:
            return {}
        try:
            return self._send_ws_cmd(self._browser_ws, self._browser_lock, method, params)
        except Exception as e:
            logger.debug("Browser command '%s' failed: %s", method, e)
            return {}

    def _send_page_cmd(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        for attempt in range(2):
            if not self._page_ws:
                self._connect_page_ws()
            if not self._page_ws:
                return {}
            try:
                return self._send_ws_cmd(self._page_ws, self._page_lock, method, params)
            except Exception as e:
                logger.debug("Page command '%s' failed (attempt %d): %s", method, attempt + 1, e)
                if self._page_ws:
                    try:
                        self._page_ws.close()
                    except Exception:
                        pass
                    self._page_ws = None
        return {}

    def set_visible(self, visible: bool) -> bool:
        """Move browser window onto the screen or hide it off-screen."""
        if not self._window_id or not self._browser_ws:
            return False

        if visible:
            bounds = {"left": 140, "top": 80, "width": 450, "height": 840, "windowState": "normal"}
        else:
            bounds = {"left": -10000, "top": -10000, "width": 450, "height": 840, "windowState": "normal"}

        try:
            self._send_browser_cmd("Browser.setWindowBounds", {
                "windowId": self._window_id,
                "bounds": bounds,
            })
            self.is_visible = visible
            logger.info("Browser session %s visibility set to %s", self.job_id, visible)
            return True
        except Exception as e:
            logger.error("Failed to set browser visibility: %s", e)
            return False

    def toggle_visibility(self) -> bool:
        """Toggle between visible and off-screen hidden mode."""
        self.set_visible(not self.is_visible)
        return self.is_visible

    def navigate(self, url: str) -> None:
        """Navigate page to target URL."""
        self._send_page_cmd("Page.navigate", {"url": url})

    def evaluate_js(self, expression: str, await_promise: bool = False) -> Any:
        """Evaluate JavaScript expression in page context and return its value."""
        params: dict[str, Any] = {
            "expression": expression,
            "returnByValue": True,
        }
        if await_promise:
            params["awaitPromise"] = True
        resp = self._send_page_cmd("Runtime.evaluate", params)
        result_obj = resp.get("result", {}).get("result", {})
        if "value" in result_obj:
            return result_obj["value"]
        return None

    def get_current_url(self) -> str:
        """Return the current page location URL."""
        val = self.evaluate_js("window.location.href")
        return str(val or "")

    def inject_cookies(self, cookie_string: str, redirect_url: str | None = None) -> None:
        """Inject raw cookie string into the browser session via CDP and reload."""
        self._send_page_cmd("Network.enable")
        parts = cookie_string.split(";")
        injected = 0
        for part in parts:
            if "=" in part:
                name, val = part.strip().split("=", 1)
                name = name.strip()
                val = val.strip()
                if name:
                    self._send_page_cmd("Network.setCookie", {
                        "name": name,
                        "value": val,
                        "domain": ".tiktok.com",
                        "path": "/",
                    })
                    injected += 1
        if injected > 0:
            logger.info("Injected %d cookies into Chrome session for %s", injected, self.job_id)
            time.sleep(0.5)
            self.navigate(redirect_url or self.initial_url)

    def dismiss_popups(self) -> None:
        """Dismiss guest login modals or overlay close buttons without changing URL."""
        script = """
        (() => {
            const closeBtns = document.querySelectorAll(
                'div[data-e2e="modal-close-inner-button"], ' +
                'button[data-e2e="modal-close-inner-button"], ' +
                'button[aria-label="Close"], ' +
                '[data-e2e="close-icon"], ' +
                'svg[class*="close"]'
            );
            closeBtns.forEach(btn => {
                try { btn.click(); } catch (e) {}
            });
        })()
        """
        self._send_page_cmd("Runtime.evaluate", {"expression": script})

    def ensure_for_you_feed(self) -> bool:
        """Dismiss popups and keep the browser on the TikTok For You feed (/foryou or /)."""
        pathname = str(self.evaluate_js("window.location.pathname || ''") or "").strip()
        if pathname not in ("", "/", "/foryou"):
            nav_pos = self.evaluate_js("""
            (() => {
                const selectors = [
                    'a[data-e2e="nav-foryou"]',
                    'a[href="/foryou"]',
                    'a[href="/"]'
                ];
                for (const sel of selectors) {
                    const el = document.querySelector(sel);
                    if (el) {
                        const r = el.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) {
                            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                        }
                    }
                }
                return null;
            })()
            """)
            if isinstance(nav_pos, dict):
                self.click_at(nav_pos["x"], nav_pos["y"])
                time.sleep(2.0)
                pathname = str(self.evaluate_js("window.location.pathname || ''") or "").strip()

            if pathname not in ("", "/", "/foryou"):
                self.navigate("https://www.tiktok.com/foryou")
                time.sleep(2.5)
                pathname = str(self.evaluate_js("window.location.pathname || ''") or "").strip()

        self.dismiss_popups()
        return pathname in ("", "/", "/foryou")

    def scroll_page(self, delta_y: int = 900, container_selector: str | None = None) -> None:
        """Scroll either a scrollable container element (e.g., modal) or the main window."""
        self.dismiss_popups()
        scroll_px = int(delta_y)
        if container_selector:
            sel_json = json.dumps(container_selector)
            script = f"""
            (() => {{
                const containers = document.querySelectorAll({sel_json});
                for (const el of containers) {{
                    if (el.scrollHeight > el.clientHeight + 20) {{
                        el.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
                        return true;
                    }}
                }}
                window.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
                return false;
            }})()
            """
        else:
            script = f"""
            (() => {{
                window.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
            }})()
            """
        self._send_page_cmd("Runtime.evaluate", {"expression": script})

    def press_key(self, key: str, code: str, vk_code: int) -> None:
        """Dispatch a trusted keyboard key press (rawKeyDown + keyUp) via CDP."""
        self._send_page_cmd("Input.dispatchKeyEvent", {
            "type": "rawKeyDown",
            "windowsVirtualKeyCode": vk_code,
            "code": code,
            "key": key,
        })
        time.sleep(0.05)
        self._send_page_cmd("Input.dispatchKeyEvent", {
            "type": "keyUp",
            "windowsVirtualKeyCode": vk_code,
            "code": code,
            "key": key,
        })

    def click_at(self, x: float, y: float) -> None:
        """Dispatch a trusted mouse click at viewport coordinates (x, y) via CDP."""
        px = float(x)
        py = float(y)
        self._send_page_cmd("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": px,
            "y": py,
        })
        time.sleep(0.04)
        self._send_page_cmd("Input.dispatchMouseEvent", {
            "type": "mousePressed",
            "x": px,
            "y": py,
            "button": "left",
            "clickCount": 1,
        })
        time.sleep(0.05)
        self._send_page_cmd("Input.dispatchMouseEvent", {
            "type": "mouseReleased",
            "x": px,
            "y": py,
            "button": "left",
            "clickCount": 1,
        })

    def insert_text(self, text: str) -> None:
        """Insert Unicode/emoji text at current focus via CDP Input.insertText."""
        self._send_page_cmd("Input.insertText", {"text": text})

    def _has_login_modal(self) -> bool:
        """Check whether TikTok is currently blocking interaction with a login prompt."""
        script = """
        (() => {
            const modal = document.querySelector(
                'div[data-e2e="login-modal"], #login-modal, div[id*="login-modal"]'
            );
            if (modal) {
                const r = modal.getBoundingClientRect();
                if (r.width > 0 && r.height > 0) return true;
            }
            const dialogs = document.querySelectorAll('div[role="dialog"]');
            for (const d of dialogs) {
                const r = d.getBoundingClientRect();
                if (r.width > 0 && r.height > 0) {
                    const txt = (d.innerText || '').toLowerCase();
                    if (txt.includes('log in to tiktok') || txt.includes('đăng nhập vào tiktok')) {
                        return true;
                    }
                }
            }
            return false;
        })()
        """
        return bool(self.evaluate_js(script))

    def scroll_next_video(self) -> None:
        """Simulate scrolling to the next video in the TikTok feed."""
        self.ensure_for_you_feed()

        # Method 1: Key dispatch ArrowDown
        self.press_key("ArrowDown", "ArrowDown", 40)

        # Method 2: Smooth scroll container or window
        script = """
        (() => {
            window.scrollBy({ top: window.innerHeight * 0.9, behavior: 'smooth' });
        })()
        """
        self._send_page_cmd("Runtime.evaluate", {"expression": script})

    def click_like(self) -> bool:
        """
        Locate the visible like button closest to viewport vertical center,
        click it via trusted CDP mouse events, and verify liked state.
        """
        self.ensure_for_you_feed()

        locate_script = """
        (() => {
            const centerY = window.innerHeight / 2;
            const raw = Array.from(document.querySelectorAll(
                'span[data-e2e="like-icon"], [data-e2e="feed-like-icon"], ' +
                'button[aria-label*="Like" i], button[aria-label*="Thích" i]'
            ));
            let best = null;
            let bestDist = Infinity;
            for (const el of raw) {
                const target = el.closest('button') || el;
                const r = target.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                if (r.bottom <= 0 || r.top >= window.innerHeight) continue;
                const cy = (r.top + r.bottom) / 2;
                const dist = Math.abs(cy - centerY);
                if (dist < bestDist) {
                    bestDist = dist;
                    best = target;
                }
            }
            if (!best) return null;

            const isActive = (node) => {
                if (node.getAttribute('aria-pressed') === 'true') return true;
                const nodes = [node, ...node.querySelectorAll('svg, path, span')];
                for (const n of nodes) {
                    const fillAttr = (n.getAttribute && (n.getAttribute('fill') || '')).toLowerCase();
                    if (fillAttr.includes('fe2c55') || fillAttr.includes('ff3b5c')) return true;
                    const st = window.getComputedStyle(n);
                    const c = (st.color || '') + ' ' + (st.fill || '');
                    if (c.includes('254, 44, 85') || c.includes('255, 59, 92')) return true;
                }
                return false;
            };

            const r = best.getBoundingClientRect();
            return {
                x: r.left + r.width / 2,
                y: r.top + r.height / 2,
                alreadyLiked: isActive(best)
            };
        })()
        """

        info = self.evaluate_js(locate_script)
        if not isinstance(info, dict):
            return False
        if info.get("alreadyLiked"):
            return True

        self.click_at(info["x"], info["y"])
        time.sleep(0.6)

        if self._has_login_modal():
            self.dismiss_popups()
            return False

        after = self.evaluate_js(locate_script)
        if isinstance(after, dict) and after.get("alreadyLiked"):
            return True

        # Fallback: TikTok Web shortcut 'L' toggles like on active feed video
        self.press_key("l", "KeyL", 76)
        time.sleep(0.6)

        if self._has_login_modal():
            self.dismiss_popups()
            return False

        after_key = self.evaluate_js(locate_script)
        return bool(isinstance(after_key, dict) and after_key.get("alreadyLiked"))

    def post_comment(self, comment_text: str) -> bool:
        """
        Open the comment drawer if hidden, focus the comment editor with a trusted
        mouse click, insert text via CDP, submit, and close the drawer cleanly.
        """
        self.ensure_for_you_feed()

        find_input_script = """
        (() => {
            const selectors = [
                'div[data-e2e="comment-input"] div[contenteditable="true"]',
                'div[data-e2e="comment-input"] .public-DraftEditor-content',
                'div[data-e2e="comment-input"]',
                'div[contenteditable="true"][role="textbox"]'
            ];
            for (const sel of selectors) {
                const els = document.querySelectorAll(sel);
                for (const el of els) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 20 && r.height > 10 && r.bottom > 0 && r.top < window.innerHeight) {
                        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                    }
                }
            }
            return null;
        })()
        """

        find_trigger_script = """
        (() => {
            const centerY = window.innerHeight / 2;
            const raw = Array.from(document.querySelectorAll(
                'span[data-e2e="comment-icon"], [data-e2e="browse-comment-icon"], ' +
                'button[aria-label*="comment" i], button[aria-label*="bình luận" i]'
            ));
            let best = null;
            let bestDist = Infinity;
            for (const el of raw) {
                const target = el.closest('button') || el;
                const r = target.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                if (r.bottom <= 0 || r.top >= window.innerHeight) continue;
                const dist = Math.abs((r.top + r.bottom) / 2 - centerY);
                if (dist < bestDist) {
                    bestDist = dist;
                    best = target;
                }
            }
            if (!best) return null;
            const r = best.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        })()
        """

        opened_drawer = False
        input_pos = self.evaluate_js(find_input_script)

        if not isinstance(input_pos, dict):
            trigger_pos = self.evaluate_js(find_trigger_script)
            if not isinstance(trigger_pos, dict):
                return False
            self.click_at(trigger_pos["x"], trigger_pos["y"])
            opened_drawer = True

            deadline = time.monotonic() + 3.5
            while time.monotonic() < deadline:
                time.sleep(0.25)
                if self._has_login_modal():
                    self.dismiss_popups()
                    return False
                input_pos = self.evaluate_js(find_input_script)
                if isinstance(input_pos, dict):
                    break

        if not isinstance(input_pos, dict):
            return False

        # Trusted click inside the comment box to activate Draft.js / Lexical editor
        self.click_at(input_pos["x"], input_pos["y"])
        time.sleep(0.2)

        if self._has_login_modal():
            self.dismiss_popups()
            return False

        self.insert_text(comment_text)
        time.sleep(0.3)

        has_text_script = """
        (() => {
            const selectors = [
                'div[data-e2e="comment-input"] div[contenteditable="true"]',
                'div[data-e2e="comment-input"] .public-DraftEditor-content',
                'div[data-e2e="comment-input"]',
                'div[contenteditable="true"][role="textbox"]'
            ];
            for (const sel of selectors) {
                const els = document.querySelectorAll(sel);
                for (const el of els) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 20 && r.height > 10) {
                        const txt = (el.innerText || el.textContent || '').trim();
                        if (txt.length > 0) return txt;
                    }
                }
            }
            return '';
        })()
        """
        typed_val = str(self.evaluate_js(has_text_script) or "").strip()
        if not typed_val:
            clean_text = json.dumps(comment_text)
            fallback_type = f"""
            (() => {{
                const el = document.querySelector(
                    'div[data-e2e="comment-input"] div[contenteditable="true"], ' +
                    'div[data-e2e="comment-input"] .public-DraftEditor-content, ' +
                    'div[contenteditable="true"][role="textbox"]'
                );
                if (!el) return false;
                el.focus();
                document.execCommand('insertText', false, {clean_text});
                el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                return (el.innerText || el.textContent || '').trim().length > 0;
            }})()
            """
            if not self.evaluate_js(fallback_type):
                if opened_drawer:
                    self._close_comment_drawer()
                return False
            time.sleep(0.25)

        find_post_btn_script = """
        (() => {
            const selectors = [
                'div[data-e2e="comment-post"]',
                'button[data-e2e="comment-post"]'
            ];
            for (const sel of selectors) {
                const el = document.querySelector(sel);
                if (el) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) {
                        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                    }
                }
            }
            const btns = Array.from(document.querySelectorAll('div[role="button"], button'));
            for (const b of btns) {
                const label = (b.textContent || '').trim().toLowerCase();
                if (label === 'post' || label === 'đăng') {
                    const r = b.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0) {
                        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                    }
                }
            }
            return null;
        })()
        """

        post_pos = self.evaluate_js(find_post_btn_script)
        if isinstance(post_pos, dict):
            self.click_at(post_pos["x"], post_pos["y"])
        else:
            self.press_key("Enter", "Enter", 13)

        time.sleep(0.9)

        if self._has_login_modal():
            self.dismiss_popups()
            return False

        # Verify submission: input cleared or comment text appeared in list
        clean_snippet = json.dumps(comment_text[:30])
        verify_script = f"""
        (() => {{
            const input = document.querySelector(
                'div[data-e2e="comment-input"] div[contenteditable="true"], ' +
                'div[data-e2e="comment-input"] .public-DraftEditor-content, ' +
                'div[contenteditable="true"][role="textbox"]'
            );
            const cur = input ? (input.innerText || input.textContent || '').trim() : '';
            if (!cur || cur === 'Add comment...' || cur === 'Thêm bình luận...') return true;
            const listTxt = Array.from(document.querySelectorAll('[data-e2e="comment-level-1"]'))
                .map(n => n.textContent || '').join(' ');
            return listTxt.includes({clean_snippet});
        }})()
        """
        submitted = bool(self.evaluate_js(verify_script))

        if opened_drawer:
            self._close_comment_drawer()

        return submitted

    def _close_comment_drawer(self) -> None:
        """Close the comment panel/drawer so vertical feed scrolling keeps working."""
        close_script = """
        (() => {
            const btn = document.querySelector(
                'button[data-e2e="browse-close"], ' +
                'div[data-e2e="browse-close"], ' +
                'div[class*="DivCommentContainer"] button[aria-label="Close"]'
            );
            if (btn) {
                btn.click();
                return true;
            }
            return false;
        })()
        """
        closed = bool(self.evaluate_js(close_script))
        if not closed:
            self.press_key("Escape", "Escape", 27)
        time.sleep(0.3)

    def close(self) -> None:
        """Safely terminate browser process and close sockets."""
        if self._page_ws:
            try:
                self._page_ws.close()
            except Exception:
                pass
            self._page_ws = None

        if self._browser_ws:
            try:
                self._browser_ws.close()
            except Exception:
                pass
            self._browser_ws = None

        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=2.0)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None


class BrowserManager:
    """Singleton registry tracking active browser sessions by job_id."""

    _instance: BrowserManager | None = None

    def __init__(self) -> None:
        self._sessions: dict[str, BrowserSession] = {}
        base_dir = Path(os.path.expandvars(r"%LOCALAPPDATA%\AIO-TikAuto\profiles"))
        base_dir.mkdir(parents=True, exist_ok=True)
        self._profiles_base = base_dir

    @classmethod
    def get_instance(cls) -> BrowserManager:
        if cls._instance is None:
            cls._instance = BrowserManager()
        return cls._instance

    def start_session(
        self,
        job_id: str,
        account_id: str,
        proxy_url: str | None = None,
        cookies: str | None = None,
        start_hidden: bool = True,
        initial_url: str = "https://www.tiktok.com/",
    ) -> BrowserSession:
        """Create and start a new browser session for a specific worker job."""
        if job_id in self._sessions:
            self.close_session(job_id)

        clean_id = account_id.replace(":", "_").replace("/", "_")
        profile_dir = self._profiles_base / clean_id

        session = BrowserSession(
            job_id=job_id,
            account_id=account_id,
            profile_dir=profile_dir,
            proxy_url=proxy_url,
            cookies=cookies,
            start_hidden=start_hidden,
            initial_url=initial_url,
        )
        session.start()
        self._sessions[job_id] = session
        return session

    def get_session(self, job_id: str) -> BrowserSession | None:
        return self._sessions.get(job_id)

    def has_session(self, job_id: str) -> bool:
        return job_id in self._sessions and self._sessions[job_id].process is not None

    def is_visible(self, job_id: str) -> bool:
        session = self._sessions.get(job_id)
        return session.is_visible if session else False

    def toggle_visibility(self, job_id: str) -> bool:
        session = self._sessions.get(job_id)
        if session:
            return session.toggle_visibility()
        return False

    def close_session(self, job_id: str) -> None:
        session = self._sessions.pop(job_id, None)
        if session:
            session.close()

    def close_all(self) -> None:
        for jid in list(self._sessions.keys()):
            self.close_session(jid)

    def open_manual_profile(self, account_id: str, proxy_url: str | None = None) -> subprocess.Popen:
        """Launch Chrome directly for the user to manually log in, inspect, or manage cookies."""
        clean_id = account_id.replace(":", "_").replace("/", "_")
        profile_dir = self._profiles_base / clean_id
        profile_dir.mkdir(parents=True, exist_ok=True)
        exe = find_browser_executable()
        args = [
            exe,
            f"--user-data-dir={str(profile_dir)}",
            "--window-size=1000,800",
            "--test-type",
            "--no-first-run",
            "--no-default-browser-check",
            "https://www.tiktok.com/login",
        ]
        if proxy_url:
            args.append(f"--proxy-server={proxy_url}")
        return subprocess.Popen(args)
