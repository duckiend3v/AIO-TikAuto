"""TikTok Campaign Sender Integration Adapter (Direct Messages & Latest Video Comments)."""
from __future__ import annotations

import json
import logging
import random
import re
import time
from datetime import UTC, datetime
from typing import Any

from tikauto.core.browser.manager import BrowserManager, BrowserSession
from tikauto.core.workers.context import JobContext
from tikauto.core.workers.models import LogLevel
from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.integrations.base import BaseIntegrationAdapter

logger = logging.getLogger(__name__)

CAMPAIGN_MODE_LABELS: dict[str, str] = {
    "direct_message": "Gửi tin nhắn trực tiếp (DM)",
    "latest_video_comment": "Bình luận vào video mới nhất",
}

_SPIN_PATTERN = re.compile(r"\{([^{}]*\|[^{}]*)\}")
_USERNAME_VAR_PATTERN = re.compile(r"\{username\}", re.IGNORECASE)
_DISPLAY_NAME_VAR_PATTERN = re.compile(r"\{display_name\}", re.IGNORECASE)
_PROFILE_URL_RE = re.compile(r"tiktok\.com/@([^/?#&\s]+)", re.IGNORECASE)

_DEFAULT_DM_MESSAGES = [
    "{Chào {display_name}|Hello {username}|Xin chào bạn}, {rất vui được kết nối với bạn|chúc bạn một ngày tốt lành nhé}!",
    "{Chào bạn {username}|Hi {display_name}}, {kênh của bạn nội dung rất hay|mình rất thích các video của bạn} {👍|❤️|✨}",
]

_DEFAULT_COMMENT_MESSAGES = [
    "{Video hay quá|Tuyệt vời|Nội dung chất lượng} {display_name} {ơi|nhé|ạ} {❤️|🔥|👏}",
    "{Ủng hộ kênh|Thả tim cho} @{username} {nhé|nè|nha}!",
]


def render_campaign_message(template: str, username: str, display_name: str = "") -> str:
    """
    Replace {username}/{display_name} placeholders cleanly, then resolve multi-level
    Spin Text patterns like '{Chào {username}|Hello {display_name}} {nhé|ạ}!'.
    """
    if not template:
        return ""

    clean_user = username.strip().lstrip("@").replace("{", "").replace("}", "")
    raw_display = (display_name or "").strip() or clean_user
    clean_display = raw_display.replace("{", "").replace("}", "")

    rendered = _USERNAME_VAR_PATTERN.sub(lambda _: clean_user, template)
    rendered = _DISPLAY_NAME_VAR_PATTERN.sub(lambda _: clean_display, rendered)

    depth = 0
    while depth < 20:
        match = _SPIN_PATTERN.search(rendered)
        if not match:
            break
        options = [opt.strip() for opt in match.group(1).split("|")]
        chosen = random.choice(options) if options else ""
        rendered = rendered[: match.start()] + chosen + rendered[match.end() :]
        depth += 1

    return rendered.strip()


def parse_manual_targets(raw_text: str) -> list[dict[str, Any]]:
    """Parse newline-separated @usernames, plain usernames, or TikTok profile links."""
    seen: set[str] = set()
    targets: list[dict[str, Any]] = []
    reserved = {"explore", "search", "login", "messages", "upload", "following", "foryou"}

    for line in (raw_text or "").splitlines():
        cleaned = line.strip()
        if not cleaned:
            continue
        url_match = _PROFILE_URL_RE.search(cleaned)
        if url_match:
            ext_id = url_match.group(1).strip().lstrip("@").lower()
        else:
            ext_id = cleaned.lstrip("@").split("/")[0].split("?")[0].split()[0].strip().lower()

        if not ext_id or ext_id in reserved or ext_id in seen:
            continue
        seen.add(ext_id)
        targets.append({
            "record_id": None,
            "external_id": ext_id,
            "display_name": ext_id,
            "profile_url": f"https://www.tiktok.com/@{ext_id}",
            "source": "manual",
        })

    return targets


def load_collected_targets_for_campaign(
    db: LocalDatabase,
    owner_user_id: str,
    source: str = "",
    only_unsent: bool = True,
) -> list[dict[str, Any]]:
    """
    Query crawled targets from SQLite for a campaign, optionally filtered by source
    and excluding targets whose metadata_json already records campaign_status == 'sent'.
    """
    conn = db.connect()
    try:
        if source:
            rows = conn.execute(
                """
                SELECT id, external_id, source, display_name, profile_url, metadata_json
                FROM collected_targets
                WHERE owner_user_id = ? AND source = ?
                ORDER BY collected_at DESC
                """,
                (owner_user_id, source),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, external_id, source, display_name, profile_url, metadata_json
                FROM collected_targets
                WHERE owner_user_id = ?
                ORDER BY collected_at DESC
                """,
                (owner_user_id,),
            ).fetchall()
    finally:
        conn.close()

    targets: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        ext_id = str(row["external_id"] or "").strip().lstrip("@").lower()
        if not ext_id or ext_id in seen:
            continue

        if only_unsent:
            raw_meta = row["metadata_json"]
            if isinstance(raw_meta, str) and raw_meta.strip():
                try:
                    meta = json.loads(raw_meta)
                    if isinstance(meta, dict) and meta.get("campaign_status") == "sent":
                        continue
                except (ValueError, TypeError):
                    pass

        seen.add(ext_id)
        display_name = str(row["display_name"] or "").strip() or ext_id
        profile_url = str(row["profile_url"] or f"https://www.tiktok.com/@{ext_id}").strip()
        targets.append({
            "record_id": row["id"],
            "external_id": ext_id,
            "display_name": display_name,
            "profile_url": profile_url,
            "source": str(row["source"] or ""),
        })

    return targets


def distribute_targets_to_accounts(
    account_ids: list[str],
    targets: list[dict[str, Any]],
    max_per_account: int,
) -> dict[str, list[dict[str, Any]]]:
    """
    Partition deduplicated targets evenly across selected accounts so concurrent workers
    never send duplicate DMs or comments to the same recipient.
    """
    unique_accounts: list[str] = []
    seen_accts: set[str] = set()
    for aid in account_ids:
        clean_aid = str(aid).strip()
        if clean_aid and clean_aid not in seen_accts:
            seen_accts.add(clean_aid)
            unique_accounts.append(clean_aid)

    unique_targets: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    for t in targets:
        if not isinstance(t, dict):
            continue
        ext_id = str(t.get("external_id") or "").strip().lstrip("@").lower()
        if not ext_id or ext_id in seen_targets:
            continue
        seen_targets.add(ext_id)
        unique_targets.append({
            "record_id": t.get("record_id"),
            "external_id": ext_id,
            "display_name": str(t.get("display_name") or "").strip() or ext_id,
            "profile_url": str(t.get("profile_url") or f"https://www.tiktok.com/@{ext_id}").strip(),
            "source": str(t.get("source") or ""),
        })

    if not unique_accounts or not unique_targets:
        return {}

    per_limit = max(1, int(max_per_account))
    usable = unique_targets[: len(unique_accounts) * per_limit]
    base, rem = divmod(len(usable), len(unique_accounts))

    assigned: dict[str, list[dict[str, Any]]] = {}
    cursor = 0
    for idx, aid in enumerate(unique_accounts):
        chunk_size = base + (1 if idx < rem else 0)
        if chunk_size <= 0:
            continue
        chunk = usable[cursor : cursor + chunk_size]
        cursor += chunk_size
        if chunk:
            assigned[aid] = chunk

    return assigned


class CampaignSenderAdapter(BaseIntegrationAdapter):
    """
    Executes automated outreach campaigns via Chrome CDP across a pre-partitioned
    slice of target users (Direct Message or Latest Video Comment), tracking sent status
    back into SQLite `collected_targets.metadata_json`.
    """

    kind = "campaign_sender"
    display_name = "Chiến dịch Tin nhắn / Bình luận"
    required_feature_flag = "campaign_sender"
    default_timeout_seconds = 60.0
    description = (
        "Tự động gửi tin nhắn trực tiếp (DM) hoặc bình luận vào video mới nhất "
        "của danh sách mục tiêu với Spin Text và chia đều chống trùng giữa các luồng."
    )

    def execute(self, context: JobContext) -> dict[str, Any]:
        config = context.config or {}
        campaign_mode = str(config.get("campaign_mode") or "direct_message").strip()
        if campaign_mode not in CAMPAIGN_MODE_LABELS:
            raise ValueError(f"Chế độ chiến dịch không hợp lệ: {campaign_mode}")

        max_actions = max(1, min(1000, int(config.get("max_actions_per_account", 20))))
        min_delay = max(1.0, float(config.get("min_delay_sec", 5.0)))
        max_delay = max(min_delay, float(config.get("max_delay_sec", 15.0)))

        raw_targets = config.get("targets") or []
        targets: list[dict[str, Any]] = []
        for item in raw_targets:
            if isinstance(item, dict):
                ext_id = str(item.get("external_id") or "").strip().lstrip("@").lower()
                if ext_id:
                    targets.append({
                        "record_id": item.get("record_id"),
                        "external_id": ext_id,
                        "display_name": str(item.get("display_name") or "").strip() or ext_id,
                        "profile_url": str(item.get("profile_url") or f"https://www.tiktok.com/@{ext_id}").strip(),
                    })
            elif isinstance(item, str) and item.strip():
                ext_id = item.strip().lstrip("@").lower()
                targets.append({
                    "record_id": None,
                    "external_id": ext_id,
                    "display_name": ext_id,
                    "profile_url": f"https://www.tiktok.com/@{ext_id}",
                })
        targets = targets[:max_actions]

        account_desc = self._format_account_label(context)
        if not targets:
            context.emit_event(
                LogLevel.WARNING,
                "CAMPAIGN_NO_TARGETS",
                f"[{account_desc}] Không có mục tiêu nào được phân bổ cho tài khoản này.",
                progress=100.0,
            )
            return {"sent": 0, "failed": 0, "total": 0}

        raw_messages = config.get("messages_pool") or []
        if isinstance(raw_messages, str):
            messages_pool = [line.strip() for line in raw_messages.splitlines() if line.strip()]
        else:
            messages_pool = [str(m).strip() for m in raw_messages if str(m).strip()]
        if not messages_pool:
            messages_pool = (
                _DEFAULT_DM_MESSAGES if campaign_mode == "direct_message" else _DEFAULT_COMMENT_MESSAGES
            )

        mode_label = CAMPAIGN_MODE_LABELS[campaign_mode]
        context.emit_event(
            LogLevel.INFO,
            "CAMPAIGN_START",
            f"[{account_desc}] Bắt đầu {mode_label} cho {len(targets)} mục tiêu "
            f"(Nghỉ {min_delay:.0f}-{max_delay:.0f}s)…",
            progress=2.0,
            metadata={"campaign_mode": campaign_mode, "assigned_targets": len(targets)},
        )
        context.check_point()

        db = get_database()
        browser_manager = BrowserManager.get_instance()
        proxy_url = self.build_proxy_url(context.proxy_config)
        cookie = context.secrets.get("cookie") or context.secrets.get("COOKIE")

        session: BrowserSession | None = None
        sent_count = 0
        failed_count = 0

        try:
            try:
                session = browser_manager.start_session(
                    job_id=context.job_id,
                    account_id=context.account_id or context.account_uid,
                    proxy_url=proxy_url,
                    cookies=cookie,
                    start_hidden=True,
                    initial_url="https://www.tiktok.com/",
                )
            except Exception as exc:
                context.emit_event(
                    LogLevel.ERROR,
                    "BROWSER_START_FAILED",
                    f"Không thể khởi chạy trình duyệt Chrome cho chiến dịch: {exc}",
                    progress=5.0,
                )
                raise

            self._sleep_with_checkpoints(context, random.uniform(2.5, 3.5))
            session.dismiss_popups()

            total = len(targets)
            for idx, target in enumerate(targets, start=1):
                context.check_point()
                ext_id = target["external_id"]
                display_name = target["display_name"]
                profile_url = target["profile_url"]

                rendered_text = render_campaign_message(
                    random.choice(messages_pool),
                    username=ext_id,
                    display_name=display_name,
                )
                pct = min(98.0, 5.0 + (idx / total) * 93.0)

                context.emit_event(
                    LogLevel.INFO,
                    "CAMPAIGN_TARGET_NAVIGATE",
                    f"[{idx}/{total}] Truy cập mục tiêu @{ext_id} ({profile_url})…",
                    progress=max(5.0, pct - 3.0),
                )

                session.navigate(profile_url)
                self._sleep_with_checkpoints(context, random.uniform(2.6, 3.8))
                session.dismiss_popups()

                if campaign_mode == "direct_message":
                    ok, detail = self._send_direct_message(session, context, rendered_text)
                else:
                    ok, detail = self._comment_latest_video(session, context, rendered_text)

                self._update_target_metadata(
                    db=db,
                    owner_user_id=context.owner_user_id,
                    target=target,
                    campaign_mode=campaign_mode,
                    success=ok,
                    account_uid=context.account_uid,
                    rendered_text=rendered_text,
                    detail=detail,
                )

                if ok:
                    sent_count += 1
                    context.emit_event(
                        LogLevel.INFO,
                        "CAMPAIGN_ACTION_SENT",
                        f"[{idx}/{total}] ✅ @{ext_id}: Đã gửi thành công -> \"{rendered_text}\"",
                        progress=pct,
                        metadata={
                            "target": ext_id,
                            "campaign_mode": campaign_mode,
                            "message": rendered_text,
                        },
                    )
                else:
                    failed_count += 1
                    context.emit_event(
                        LogLevel.WARNING,
                        "CAMPAIGN_ACTION_FAILED",
                        f"[{idx}/{total}] ⚠️ @{ext_id}: Không thể gửi ({detail}).",
                        progress=pct,
                        metadata={"target": ext_id, "reason": detail},
                    )

                if idx < total:
                    wait_sec = random.uniform(min_delay, max_delay)
                    self._sleep_with_checkpoints(context, wait_sec)

            context.emit_event(
                LogLevel.INFO,
                "CAMPAIGN_COMPLETED",
                f"Hoàn tất chiến dịch [{account_desc}]: "
                f"Thành công {sent_count}/{total}, Thất bại {failed_count}.",
                progress=100.0,
                metadata={"sent": sent_count, "failed": failed_count, "total": total},
            )
            return {"sent": sent_count, "failed": failed_count, "total": total}
        finally:
            if session is not None:
                try:
                    browser_manager.close_session(context.job_id)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Browser Automation Actions
    # ------------------------------------------------------------------

    def _send_direct_message(
        self,
        session: BrowserSession,
        context: JobContext,
        message_text: str,
    ) -> tuple[bool, str]:
        """Open DM conversation from profile page and send message_text."""
        open_dm_script = """
        (() => {
            const directBtn = document.querySelector(
                '[data-e2e="message-button"], a[href*="/messages"]'
            );
            if (directBtn) {
                directBtn.click();
                return 'clicked';
            }
            const btns = Array.from(document.querySelectorAll('button, a'));
            for (const btn of btns) {
                const label = (btn.textContent || '').trim().toLowerCase();
                if (label === 'message' || label === 'messages' || label === 'nhắn tin') {
                    btn.click();
                    return 'clicked';
                }
            }
            return 'missing';
        })()
        """
        trigger_res = session.evaluate_js(open_dm_script)
        if trigger_res != "clicked":
            return False, "Không tìm thấy nút Nhắn tin (có thể chưa đăng nhập hoặc mục tiêu tắt DM)"

        self._sleep_with_checkpoints(context, random.uniform(2.2, 3.2))
        session.dismiss_popups()

        clean_msg = json.dumps(message_text)
        type_and_send_script = f"""
        (() => {{
            const editors = [
                '[data-e2e="message-input"] [contenteditable="true"]',
                'div[contenteditable="true"][role="textbox"]',
                '[contenteditable="true"]',
                'textarea'
            ];
            let input = null;
            for (const sel of editors) {{
                const candidate = document.querySelector(sel);
                if (candidate) {{
                    input = candidate;
                    break;
                }}
            }}
            if (!input) return 'no_input';

            input.focus();
            if (input.tagName === 'TEXTAREA') {{
                input.value = {clean_msg};
            }} else {{
                document.execCommand('insertText', false, {clean_msg});
            }}
            input.dispatchEvent(new Event('input', {{ bubbles: true }}));

            const sendBtn = document.querySelector(
                '[data-e2e="message-send"], button[aria-label*="Send" i], svg[data-e2e="message-send"]'
            );
            if (sendBtn) {{
                sendBtn.click();
                return 'sent_btn';
            }}
            return 'typed_need_enter';
        }})()
        """
        step_res = session.evaluate_js(type_and_send_script)
        if step_res == "no_input":
            return False, "Không mở được khung nhập tin nhắn"
        if step_res == "typed_need_enter":
            self._press_enter(session)
        return True, "ok"

    def _comment_latest_video(
        self,
        session: BrowserSession,
        context: JobContext,
        comment_text: str,
    ) -> tuple[bool, str]:
        """Locate the latest video on target profile, navigate, and submit comment."""
        find_video_script = """
        (() => {
            const selectors = [
                '[data-e2e="user-post-item"] a[href*="/video/"]',
                'div[class*="DivItemContainer"] a[href*="/video/"]',
                'a[href*="/video/"]'
            ];
            for (const sel of selectors) {
                const link = document.querySelector(sel);
                if (link && link.href) {
                    return link.href;
                }
            }
            return '';
        })()
        """
        latest_url = str(session.evaluate_js(find_video_script) or "").strip()
        if not latest_url:
            return False, "Không tìm thấy video công khai nào trên kênh mục tiêu"

        session.navigate(latest_url)
        self._sleep_with_checkpoints(context, random.uniform(2.8, 4.0))
        session.dismiss_popups()

        clean_comment = json.dumps(comment_text)
        post_script = f"""
        (() => {{
            const icon = document.querySelector('[data-e2e="comment-icon"], button[aria-label*="comment" i]');
            let input = document.querySelector(
                '[data-e2e="comment-input"] [contenteditable="true"], [data-e2e="comment-input"], [contenteditable="true"]'
            );
            if (!input && icon) {{
                icon.click();
                input = document.querySelector(
                    '[data-e2e="comment-input"] [contenteditable="true"], [data-e2e="comment-input"], [contenteditable="true"]'
                );
            }}
            if (!input) return 'no_input';

            input.focus();
            document.execCommand('insertText', false, {clean_comment});
            input.dispatchEvent(new Event('input', {{ bubbles: true }}));

            const postBtn = document.querySelector('[data-e2e="comment-post"]');
            if (postBtn) {{
                postBtn.click();
                return 'sent_btn';
            }}
            return 'typed_need_enter';
        }})()
        """
        step_res = session.evaluate_js(post_script)
        if step_res == "no_input":
            return False, "Không tìm thấy ô nhập bình luận trên video"
        if step_res == "typed_need_enter":
            self._press_enter(session)
        return True, "ok"

    @staticmethod
    def _press_enter(session: BrowserSession) -> None:
        """Dispatch an Enter key press via CDP when no explicit send button is clicked."""
        session._send_page_cmd("Input.dispatchKeyEvent", {
            "type": "rawKeyDown",
            "windowsVirtualKeyCode": 13,
            "code": "Enter",
            "key": "Enter",
        })
        time.sleep(0.05)
        session._send_page_cmd("Input.dispatchKeyEvent", {
            "type": "keyUp",
            "windowsVirtualKeyCode": 13,
            "code": "Enter",
            "key": "Enter",
        })

    # ------------------------------------------------------------------
    # SQLite Metadata Persistence & Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _update_target_metadata(
        db: LocalDatabase,
        owner_user_id: str,
        target: dict[str, Any],
        campaign_mode: str,
        success: bool,
        account_uid: str,
        rendered_text: str,
        detail: str,
    ) -> None:
        """Record campaign delivery outcome inside collected_targets.metadata_json."""
        record_id = target.get("record_id")
        ext_id = str(target.get("external_id") or "").strip().lstrip("@").lower()
        now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")

        with db.transaction(owner_user_id) as txn:
            if record_id:
                rows = txn.execute(
                    """
                    SELECT id, metadata_json
                    FROM collected_targets
                    WHERE owner_user_id = :owner_user_id
                      AND (id = :id OR LOWER(external_id) = :external_id)
                    """,
                    {
                        "owner_user_id": owner_user_id,
                        "id": str(record_id),
                        "external_id": ext_id,
                    },
                ).fetchall()
            else:
                rows = txn.execute(
                    """
                    SELECT id, metadata_json
                    FROM collected_targets
                    WHERE owner_user_id = :owner_user_id
                      AND LOWER(external_id) = :external_id
                    """,
                    {
                        "owner_user_id": owner_user_id,
                        "external_id": ext_id,
                    },
                ).fetchall()

            for row in rows:
                try:
                    existing_meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
                    if not isinstance(existing_meta, dict):
                        existing_meta = {}
                except (ValueError, TypeError):
                    existing_meta = {}

                existing_meta.update({
                    "campaign_status": "sent" if success else "failed",
                    "campaign_mode": campaign_mode,
                    "campaign_sent_at": now_iso,
                    "campaign_account": account_uid,
                    "campaign_message": rendered_text[:240] if success else "",
                    "campaign_error": "" if success else detail[:240],
                })

                txn.execute(
                    """
                    UPDATE collected_targets
                    SET metadata_json = :metadata_json
                    WHERE id = :id AND owner_user_id = :owner_user_id
                    """,
                    {
                        "id": row["id"],
                        "owner_user_id": owner_user_id,
                        "metadata_json": json.dumps(existing_meta, ensure_ascii=False),
                    },
                )

    @staticmethod
    def _format_account_label(context: JobContext) -> str:
        if context.account_username:
            return f"{context.account_uid} (@{context.account_username})"
        return context.account_uid

    @staticmethod
    def _sleep_with_checkpoints(context: JobContext, seconds: float) -> None:
        """Sleep in 0.2s slices checking Pause/Stop/Kill-switch immediately."""
        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < deadline:
            context.check_point()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.2, remaining))
