"""Account health verification adapter checking Live/Die/Checkpoint status."""
from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from tikauto.core.workers.context import JobContext
from tikauto.core.workers.models import LogLevel
from tikauto.infrastructure.database import get_database
from tikauto.integrations.base import BaseIntegrationAdapter

logger = logging.getLogger(__name__)

# Patterns indicating an account is suspended or not found
_DIE_PATTERNS = [
    re.compile(r"user-not-found", re.IGNORECASE),
    re.compile(r"couldn't find this account", re.IGNORECASE),
    re.compile(r"account not found", re.IGNORECASE),
    re.compile(r"không tìm thấy tài khoản", re.IGNORECASE),
    re.compile(r"account was suspended", re.IGNORECASE),
    re.compile(r"tài khoản này đã bị đình chỉ", re.IGNORECASE),
    re.compile(r'"statusCode":10202', re.IGNORECASE),
    re.compile(r'"statusCode":10221', re.IGNORECASE),
]

# Patterns indicating verification challenge / checkpoint
_CHECKPOINT_PATTERNS = [
    re.compile(r"verify-bar", re.IGNORECASE),
    re.compile(r"captcha", re.IGNORECASE),
    re.compile(r"sec-ch-ua", re.IGNORECASE),
    re.compile(r"security check", re.IGNORECASE),
    re.compile(r"x-waf-redirect", re.IGNORECASE),
]


class AccountHealthAdapter(BaseIntegrationAdapter):
    """
    Validates TikTok account viability over its dedicated proxy connection.
    Categorizes state into:
      - 'live': Profile active and publicly accessible.
      - 'die': Account suspended, deleted, or not found.
      - 'checkpoint': Encountered captcha, bot challenge, or security lock.
      - 'unchecked': Network or Proxy connection failed preventing verification.
    Updates the managed_accounts database row in real-time.
    """

    kind = "account_health"
    display_name = "Kiểm tra tài khoản (Live / Die)"
    description = "Kiểm tra trạng thái sống/chết/checkpoint của tài khoản qua Proxy được gán."
    required_feature_flag = None  # Core feature available to all tiers
    default_timeout_seconds = 18.0

    def execute(self, context: JobContext) -> None:
        account_label = context.account_uid
        if context.account_username:
            account_label += f" ({context.account_username})"

        context.emit_event(
            LogLevel.INFO,
            "HEALTH_CHECK_START",
            f"Bắt đầu quy trình kiểm tra trạng thái cho tài khoản [{account_label}]…",
            progress=5.0,
        )
        context.check_point()

        # Phase 1: Test Proxy Connectivity (if proxy assigned)
        client = None
        try:
            client = self.create_http_client(context, timeout=self.default_timeout_seconds)
            if context.proxy_config:
                self._verify_proxy_connectivity(context, client)
                context.check_point()

            # Phase 2: Inspect Account Status
            status = self._inspect_tiktok_account(context, client)

        except (httpx.ProxyError, httpx.ConnectTimeout, httpx.ConnectError) as exc:
            logger.warning("Proxy connection failed for job %s: %s", context.job_id, exc)
            status = "unchecked"
            context.emit_event(
                LogLevel.ERROR,
                "PROXY_ERROR",
                f"Lỗi Proxy: Không thể kết nối qua máy chủ trung gian ({exc}). Giữ nguyên trạng thái unchecked.",
                progress=85.0,
            )
        except Exception as exc:
            logger.exception("Unexpected error verifying account health for job %s", context.job_id)
            status = "unchecked"
            context.emit_event(
                LogLevel.ERROR,
                "HEALTH_CHECK_ERROR",
                f"Đã xảy ra lỗi không xác định khi kiểm tra tài khoản: {exc}",
                progress=85.0,
            )
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

        context.check_point()

        # Phase 3: Persist status update into SQLite managed_accounts table
        if context.account_id:
            self._update_db_status(context.owner_user_id, context.account_id, status)

        # Phase 4: Final Event Reporting
        status_vn = {
            "live": "HOẠT ĐỘNG (LIVE)",
            "die": "BỊ KHÓA / KHÔNG TỒN TẠI (DIE)",
            "checkpoint": "YÊU CẦU XÁC MINH (CHECKPOINT)",
            "unchecked": "CHƯA KIỂM TRA ĐƯỢC (LỖI KẾT NỐI)",
        }.get(status, status.upper())

        lvl = LogLevel.INFO if status == "live" else (LogLevel.ERROR if status == "die" else LogLevel.WARNING)
        context.emit_event(
            lvl,
            "HEALTH_CHECK_COMPLETED",
            f"Kiểm tra hoàn tất: Tài khoản [{account_label}] có trạng thái: {status_vn}.",
            progress=100.0,
            metadata={"status": status},
        )

    def _verify_proxy_connectivity(self, context: JobContext, client: httpx.Client) -> None:
        """Ping a lightweight diagnostic endpoint to confirm proxy tunnel functions."""
        p_info = context.proxy_config or {}
        proxy_str = f"{p_info.get('scheme', 'http').upper()}://{p_info.get('host')}:{p_info.get('port')}"

        context.emit_event(
            LogLevel.DEBUG,
            "PROXY_PING",
            f"Kiểm tra đường truyền Proxy [{proxy_str}]…",
            progress=20.0,
        )

        # Quick connectivity probe to a reliable endpoint
        resp = client.get("https://www.cloudflare.com/cdn-cgi/trace", timeout=10.0)
        if resp.status_code != 200:
            raise httpx.ProxyError(f"Proxy trả về HTTP status {resp.status_code}")

        context.emit_event(
            LogLevel.INFO,
            "PROXY_READY",
            f"Kết nối Proxy [{proxy_str}] thành công và ổn định.",
            progress=35.0,
        )

    def _inspect_tiktok_account(self, context: JobContext, client: httpx.Client) -> str:
        """
        Queries TikTok public display endpoint and checks returned markup/headers
        to determine whether the account is Live, Die, or Checkpoint.
        """
        # Determine username to check
        username = (context.account_username or context.account_uid).strip().lstrip("@")
        context.emit_event(
            LogLevel.INFO,
            "QUERY_PROFILE",
            f"Gửi yêu cầu kiểm tra hồ sơ @{username} tới máy chủ TikTok…",
            progress=50.0,
        )

        url = f"https://www.tiktok.com/@{username}"
        try:
            resp = client.get(
                url,
                headers={"Referer": "https://www.tiktok.com/"},
                timeout=12.0,
            )
        except (httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
            context.emit_event(
                LogLevel.WARNING,
                "TIMEOUT_RETRIEVING",
                f"Quá thời gian phản hồi khi tải trang profile ({exc}).",
                progress=75.0,
            )
            return "unchecked"

        context.check_point()
        context.emit_event(
            LogLevel.DEBUG,
            "PARSE_RESPONSE",
            f"Phân tích phản hồi máy chủ (HTTP {resp.status_code})…",
            progress=75.0,
        )

        text = resp.text

        # 1. Check HTTP 404
        if resp.status_code == 404:
            return "die"

        # 2. Check Die patterns in response text
        for pattern in _DIE_PATTERNS:
            if pattern.search(text):
                return "die"

        # 3. Check Captcha / Checkpoint challenge
        if resp.status_code in (403, 429):
            for pattern in _CHECKPOINT_PATTERNS:
                if pattern.search(text):
                    return "checkpoint"
            return "checkpoint"

        for pattern in _CHECKPOINT_PATTERNS:
            if pattern.search(text):
                return "checkpoint"

        # 4. Check Live indicators
        if resp.status_code == 200:
            # TikTok embeds user state in a JSON script tag or displays standard user container
            if "userInfo" in text or "webapp.user-detail" in text or f'"uniqueId":"{username}"' in text:
                return "live"
            # Fallback for valid returned profile pages
            if f"@{username}" in text and "tiktok-avatar" in text:
                return "live"

        # If HTTP 200 but ambiguous content, mark live if no error detected
        if resp.status_code == 200:
            return "live"

        return "unchecked"

    @staticmethod
    def _update_db_status(owner_user_id: str, account_id: str, status: str) -> None:
        """Persist the verified status in managed_accounts table."""
        db = get_database()
        with db.transaction(owner_user_id) as txn:
            txn.execute(
                """
                UPDATE managed_accounts
                SET status = :status,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = :id AND owner_user_id = :owner_user_id
                """,
                {
                    "status": status,
                    "id": account_id,
                    "owner_user_id": owner_user_id,
                },
            )
        logger.info("Updated account %s status to '%s'", account_id, status)
