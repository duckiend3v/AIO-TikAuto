"""Sign in to TikTok in a CDP-controlled Chrome from a ``user|pass|2fa`` line.

The browser is left open after the attempt so the user can take over, for example
to solve a CAPTCHA, which this module never tries to solve or bypass.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from tikauto.core.browser.manager import BrowserSession, CdpError

logger = logging.getLogger(__name__)

LOGIN_URL = "https://www.tiktok.com/login/phone-or-email/email"

_USERNAME_SELECTORS = ('input[name="username"]', 'input[autocomplete="username"]')
_PASSWORD_SELECTORS = ('input[type="password"]',)
_SUBMIT_SELECTORS = ('button[data-e2e="login-button"]', 'button[type="submit"]')
_CODE_SELECTORS = (
    'input[autocomplete="one-time-code"]',
    'input[placeholder*="code" i]',
    'input[placeholder*="mã" i]',
    'input[maxlength="6"]',
)
_CAPTCHA_SELECTORS = (
    "#captcha_container",
    "#captcha-verify-container-main-page",
    'div[class*="captcha_verify"]',
    'iframe[src*="captcha"]',
)
_ERROR_SELECTORS = ('div[type="error"]', 'span[role="status"]')

# Phrases TikTok shows when it temporarily blocks logins (matched lowercase, anywhere on
# the page, because this message is sometimes a toast outside the error selectors).
_LOGIN_BLOCKED_PHRASES = (
    "maximum number of attempts",
    "too many attempts",
    "số lần thử tối đa",
    "quá nhiều lần thử",
)
_LOGIN_BLOCKED_MESSAGE = (
    "TikTok đang tạm chặn đăng nhập cho tài khoản/mạng này (đã đạt số lần thử tối đa).\n"
    "App chỉ gửi 1 lần; giới hạn này do TikTok đặt. Hãy chờ vài giờ rồi thử lại, "
    "đừng bấm thử liên tục vì có thể kéo dài thời gian chặn."
)


def is_login_blocked_message(text: str) -> bool:
    """True if ``text`` is TikTok's temporary login block / attempt-limit message."""
    lowered = (text or "").lower()
    return any(phrase in lowered for phrase in _LOGIN_BLOCKED_PHRASES)


@dataclass(frozen=True, slots=True)
class LoginCredentials:
    username: str
    password: str
    two_fa: str = ""

    def __repr__(self) -> str:  # never print secrets in logs or tracebacks
        return f"LoginCredentials(username={self.username!r}, password=***, two_fa=***)"


class LoginOutcome(str, Enum):
    SUCCESS = "success"
    NEEDS_USER = "needs_user"  # CAPTCHA or another step the user must finish in the window
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class LoginResult:
    outcome: LoginOutcome
    message: str


def parse_login_line(line: str) -> LoginCredentials:
    """Parse ``user|pass`` or ``user|pass|2fa``. Raises ValueError on bad input."""
    parts = [p.strip() for p in (line or "").strip().split("|")]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise ValueError("Chuỗi phải có dạng user|pass|2fa (2fa có thể bỏ trống).")
    if len(parts) > 3:
        raise ValueError("Chuỗi có quá nhiều dấu '|'. Định dạng đúng: user|pass|2fa.")
    two_fa = parts[2] if len(parts) == 3 else ""
    return LoginCredentials(username=parts[0].lstrip("@"), password=parts[1], two_fa=two_fa)


def totp_code(secret: str, *, at: float | None = None, digits: int = 6, period: int = 30) -> str:
    """Return the current TOTP code (RFC 6238, SHA-1) for a base32 secret.

    A value that is already a 6-8 digit code is returned unchanged.
    """
    cleaned = re.sub(r"[\s-]", "", secret or "").upper()
    if not cleaned:
        raise ValueError("Thiếu mã 2FA.")
    if cleaned.isdigit() and 6 <= len(cleaned) <= 8:
        return cleaned
    try:
        key = base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Mã 2FA không phải khóa base32 hợp lệ.") from exc
    counter = int((time.time() if at is None else at) // period)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**digits)).zfill(digits)


def login_tiktok(
    session: BrowserSession,
    creds: LoginCredentials,
    *,
    on_status: Callable[[str], None] | None = None,
    timeout: float = 60.0,
) -> LoginResult:
    """Fill and submit the TikTok email/username login form in ``session``."""

    def status(msg: str) -> None:
        logger.info("[login %s] %s", creds.username, msg)
        if on_status:
            on_status(msg)

    try:
        return _run_login(session, creds, status, timeout)
    except CdpError as exc:
        if session.proxy_auth_failed:
            return LoginResult(
                LoginOutcome.FAILED,
                "Proxy từ chối tài khoản/mật khẩu proxy. Kiểm tra lại proxy của nick này.",
            )
        return LoginResult(LoginOutcome.FAILED, f"Lỗi trình duyệt: {exc}")


def is_logged_in(session: BrowserSession) -> bool:
    url = session.get_current_url().lower()
    if "tiktok.com" not in url or "/login" in url:
        return False
    cookies = session.get_cookies(["https://www.tiktok.com/"])
    return any(c.get("name") == "sessionid" and c.get("value") for c in cookies)


def _run_login(
    session: BrowserSession,
    creds: LoginCredentials,
    status: Callable[[str], None],
    timeout: float,
) -> LoginResult:
    status("Đang mở trang đăng nhập TikTok…")
    session.navigate(LOGIN_URL)
    if is_logged_in(session):
        return LoginResult(LoginOutcome.SUCCESS, "Profile này đã đăng nhập sẵn.")

    status("Đang điền tài khoản và mật khẩu…")
    if not _wait_for(session, _USERNAME_SELECTORS, 20) or not _wait_for(session, _PASSWORD_SELECTORS, 5):
        if _find(session, _CAPTCHA_SELECTORS):
            return _needs_user("TikTok đang hiện CAPTCHA.")
        if is_logged_in(session):
            return LoginResult(LoginOutcome.SUCCESS, "Profile này đã đăng nhập sẵn.")
        return LoginResult(LoginOutcome.FAILED, "Không tìm thấy ô đăng nhập trên trang TikTok.")

    if not _fill(session, _USERNAME_SELECTORS, creds.username):
        return _needs_user("Không điền được ô tài khoản.")
    if not _fill(session, _PASSWORD_SELECTORS, creds.password):
        return _needs_user("Không điền được ô mật khẩu.")

    if not _click(session, _SUBMIT_SELECTORS, wait_seconds=5):
        return _needs_user("Không bấm được nút Đăng nhập.")
    status("Đã gửi đăng nhập, đang chờ TikTok phản hồi…")

    code_sent = False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(1.0)
        if is_logged_in(session):
            return LoginResult(LoginOutcome.SUCCESS, "Đăng nhập thành công.")
        if _find(session, _CAPTCHA_SELECTORS):
            return _needs_user("TikTok yêu cầu giải CAPTCHA.")
        if not code_sent and _find(session, _CODE_SELECTORS):
            if not creds.two_fa:
                return _needs_user("TikTok yêu cầu mã xác minh nhưng chuỗi không có 2FA.")
            try:
                code = totp_code(creds.two_fa)
            except ValueError as exc:
                return _needs_user(str(exc))
            status("Đang nhập mã 2FA…")
            if not _fill(session, _CODE_SELECTORS, code):
                return _needs_user("Không điền được ô mã xác minh.")
            if not _click(session, _SUBMIT_SELECTORS, wait_seconds=2):
                session.press_enter()
            code_sent = True
        error = _error_text(session)
        if is_login_blocked_message(error) or _page_shows_login_block(session):
            return LoginResult(LoginOutcome.FAILED, _LOGIN_BLOCKED_MESSAGE)
        if error:
            return LoginResult(LoginOutcome.FAILED, f"TikTok báo lỗi: {error}")

    return _needs_user("Hết thời gian chờ TikTok phản hồi.")


def _needs_user(reason: str) -> LoginResult:
    return LoginResult(
        LoginOutcome.NEEDS_USER,
        f"{reason}\nCửa sổ Chrome vẫn mở, bạn hãy hoàn tất bước còn lại trong đó.",
    )


# ---------------------------------------------------------------------------
# DOM helpers (all element lookups run as JavaScript in the page)
# ---------------------------------------------------------------------------

_FIND_JS = """
((selectors, scroll) => {
    for (const sel of selectors) {
        for (const el of document.querySelectorAll(sel)) {
            const style = getComputedStyle(el);
            let r = el.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0 || style.visibility === 'hidden' || style.display === 'none') continue;
            if (scroll) { el.scrollIntoView({block: 'center'}); r = el.getBoundingClientRect(); }
            return {x: r.left + r.width / 2, y: r.top + r.height / 2, disabled: !!el.disabled};
        }
    }
    return null;
})(%s, %s)
"""

_FOCUS_JS = """
((selectors) => {
    for (const sel of selectors) {
        for (const el of document.querySelectorAll(sel)) {
            const r = el.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) continue;
            el.scrollIntoView({block: 'center'});
            el.focus();
            if (typeof el.select === 'function') el.select();
            return document.activeElement === el;
        }
    }
    return false;
})(%s)
"""

_VALUE_LENGTH_JS = "(document.activeElement && 'value' in document.activeElement) ? document.activeElement.value.length : -1"


def _find(session: BrowserSession, selectors: tuple[str, ...], scroll: bool = False) -> dict[str, Any] | None:
    found = session.evaluate_js(_FIND_JS % (json.dumps(list(selectors)), "true" if scroll else "false"))
    return found if isinstance(found, dict) else None


def _wait_for(session: BrowserSession, selectors: tuple[str, ...], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _find(session, selectors):
            return True
        time.sleep(0.3)
    return False


def _fill(session: BrowserSession, selectors: tuple[str, ...], text: str) -> bool:
    """Focus the first visible match, replace its content and check the length."""
    if not session.evaluate_js(_FOCUS_JS % json.dumps(list(selectors))):
        return False
    session.insert_text(text)
    time.sleep(0.2)
    return session.evaluate_js(_VALUE_LENGTH_JS) == len(text)


_JS_CLICK = """
((selectors) => {
    for (const sel of selectors) {
        for (const el of document.querySelectorAll(sel)) {
            const r = el.getBoundingClientRect();
            if (r.width > 0 && r.height > 0 && !el.disabled) { el.click(); return true; }
        }
    }
    return false;
})(%s)
"""


def _click(session: BrowserSession, selectors: tuple[str, ...], wait_seconds: float) -> bool:
    """Click the first visible, enabled match.

    A visible window gets a real mouse click. Chrome ignores synthetic mouse input in a
    window moved off-screen, so a hidden window gets a DOM click instead.
    """
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        target = _find(session, selectors, scroll=True)
        if target and not target.get("disabled"):
            if session.is_visible:
                session.click_at(target["x"], target["y"])
                return True
            if session.evaluate_js(_JS_CLICK % json.dumps(list(selectors))):
                return True
        time.sleep(0.3)
    return False


def _error_text(session: BrowserSession) -> str:
    js = """
    ((selectors) => {
        for (const sel of selectors) {
            for (const el of document.querySelectorAll(sel)) {
                const t = (el.innerText || '').trim();
                if (t) return t;
            }
        }
        return '';
    })(%s)
    """ % json.dumps(list(_ERROR_SELECTORS))
    return str(session.evaluate_js(js) or "")


def _page_shows_login_block(session: BrowserSession) -> bool:
    js = """
    ((phrases) => {
        const text = ((document.body && document.body.innerText) || '').toLowerCase();
        return phrases.some(p => text.includes(p));
    })(%s)
    """ % json.dumps(list(_LOGIN_BLOCKED_PHRASES))
    return bool(session.evaluate_js(js))
