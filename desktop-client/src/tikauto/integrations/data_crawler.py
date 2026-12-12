"""TikTok Data Crawler Integration Adapter using Chrome CDP."""
from __future__ import annotations

import json
import logging
import random
import re
import time
import urllib.parse
import uuid
from datetime import UTC, datetime
from typing import Any

from tikauto.core.browser.manager import BrowserManager, BrowserSession
from tikauto.core.workers.context import JobContext
from tikauto.core.workers.models import LogLevel
from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.integrations.base import BaseIntegrationAdapter

logger = logging.getLogger(__name__)

CRAWL_MODE_LABELS: dict[str, str] = {
    "keyword_search": "Quét theo Từ khóa",
    "video_commenters": "Quét người bình luận Video",
    "profile_followers": "Quét Follower của kênh",
    "profile_following": "Quét Following của kênh",
}

_SCROLL_CONTAINER_BY_MODE: dict[str, str | None] = {
    "keyword_search": None,
    "video_commenters": 'div[class*="DivCommentListContainer"], [data-e2e="comment-list"]',
    "profile_followers": '[data-e2e="user-list-container"], div[class*="DivUserListContainer"], [role="dialog"] div[style*="overflow"]',
    "profile_following": '[data-e2e="user-list-container"], div[class*="DivUserListContainer"], [role="dialog"] div[style*="overflow"]',
}


class DataCrawlerAdapter(BaseIntegrationAdapter):
    """
    Crawls TikTok user targets via Chrome DevTools Protocol (CDP) across 3 categories:
      1. Keyword Search (authors & videos matching a query)
      2. Video Commenters (users who commented on a specific video)
      3. Profile Followers / Following (subscribers or followings of a target channel)
    Stores deduplicated targets directly into SQLite `collected_targets`.
    """

    kind = "data_crawler"
    display_name = "Thu thập dữ liệu (Crawl)"
    required_feature_flag = "data_crawler"
    default_timeout_seconds = 60.0
    description = (
        "Thu thập danh sách người dùng/video theo từ khóa, bình luận video, "
        "hoặc follower/following của kênh mục tiêu."
    )

    def execute(self, context: JobContext) -> dict[str, Any]:
        """Run the configured crawl scenario and persist unique targets to SQLite."""
        config = context.config or {}
        crawl_mode = str(config.get("crawl_mode") or "keyword_search").strip()
        if crawl_mode not in CRAWL_MODE_LABELS:
            raise ValueError(f"Chế độ quét không hợp lệ: {crawl_mode}")

        raw_target = str(config.get("target_input") or "").strip()
        if not raw_target:
            raise ValueError("Thiếu từ khóa hoặc đường dẫn mục tiêu để thu thập dữ liệu.")

        max_items = max(1, min(5000, int(config.get("max_items", 50))))
        scroll_delay = max(0.5, min(60.0, float(config.get("scroll_delay_sec", 2.5))))
        skip_duplicates = bool(config.get("skip_duplicates", True))
        dedup_scope = str(config.get("dedup_scope") or "source").strip().lower()
        if dedup_scope not in ("source", "all"):
            dedup_scope = "source"

        target_url, source_label = self._resolve_target(crawl_mode, raw_target)
        mode_name = CRAWL_MODE_LABELS[crawl_mode]
        account_desc = self._format_account_label(context)

        db = get_database()
        known_ids = self._load_existing_ids(db, context.owner_user_id, source_label, dedup_scope)
        seen_in_session: set[str] = set()

        context.emit_event(
            LogLevel.INFO,
            "CRAWL_START",
            f"[{account_desc}] Bắt đầu {mode_name} · Nguồn: {source_label} "
            f"(Tối đa: {max_items}, Lọc trùng: {'Bật' if skip_duplicates else 'Cập nhật lại'})…",
            progress=2.0,
            metadata={
                "crawl_mode": crawl_mode,
                "target_url": target_url,
                "source": source_label,
                "max_items": max_items,
            },
        )
        context.check_point()

        browser_manager = BrowserManager.get_instance()
        proxy_url = self.build_proxy_url(context.proxy_config)
        cookie = context.secrets.get("cookie") or context.secrets.get("COOKIE")

        session: BrowserSession | None = None
        saved_total = 0
        skipped_total = 0
        updated_total = 0

        try:
            try:
                session = browser_manager.start_session(
                    job_id=context.job_id,
                    account_id=context.account_id or context.account_uid,
                    proxy_url=proxy_url,
                    cookies=cookie,
                    start_hidden=True,
                    initial_url=target_url,
                )
            except Exception as exc:
                context.emit_event(
                    LogLevel.ERROR,
                    "BROWSER_START_FAILED",
                    f"Không thể khởi chạy trình duyệt Chrome để crawl dữ liệu: {exc}",
                    progress=5.0,
                )
                raise

            context.emit_event(
                LogLevel.INFO,
                "CRAWL_PAGE_LOADING",
                f"Đang tải trang mục tiêu: {target_url}",
                progress=8.0,
            )
            self._sleep_with_checkpoints(context, random.uniform(3.2, 4.5))
            session.dismiss_popups()

            # For followers / following, click the profile button to open the list modal
            if crawl_mode in ("profile_followers", "profile_following"):
                opened = self._open_profile_list_modal(session, crawl_mode)
                if not opened:
                    context.emit_event(
                        LogLevel.WARNING,
                        "MODAL_NOT_FOUND",
                        "Chưa mở được hộp thoại Follower/Following (có thể cần đăng nhập nick trước hoặc kênh đặt chế độ riêng tư).",
                        progress=15.0,
                    )
                else:
                    self._sleep_with_checkpoints(context, random.uniform(2.0, 3.0))

            extract_script = self._build_extract_script(crawl_mode)
            scroll_selector = _SCROLL_CONTAINER_BY_MODE.get(crawl_mode)
            stagnant_rounds = 0
            max_stagnant_rounds = 6
            scroll_round = 0

            while True:
                context.check_point()
                if crawl_mode == "video_commenters":
                    self._ensure_comments_expanded(session)

                raw_items = session.evaluate_js(extract_script)
                extracted = raw_items if isinstance(raw_items, list) else []

                batch_to_save: list[dict[str, Any]] = []
                new_discovered_in_round = 0

                for item in extracted:
                    if not isinstance(item, dict):
                        continue
                    ext_id = str(item.get("external_id") or "").strip().lstrip("@").lower()
                    if not ext_id or ext_id in seen_in_session:
                        continue
                    seen_in_session.add(ext_id)
                    new_discovered_in_round += 1

                    if skip_duplicates and ext_id in known_ids:
                        skipped_total += 1
                        continue

                    batch_to_save.append({
                        "external_id": ext_id,
                        "display_name": str(item.get("display_name") or "").strip() or ext_id,
                        "profile_url": str(item.get("profile_url") or f"https://www.tiktok.com/@{ext_id}").strip(),
                        "metadata": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
                    })
                    known_ids.add(ext_id)

                    processed_goal = saved_total + len(batch_to_save)
                    if processed_goal >= max_items:
                        break

                if batch_to_save:
                    inserted, updated = self._persist_targets(
                        db=db,
                        owner_user_id=context.owner_user_id,
                        source=source_label,
                        items=batch_to_save,
                        skip_duplicates=skip_duplicates,
                    )
                    saved_total += inserted
                    updated_total += updated
                    stagnant_rounds = 0
                elif new_discovered_in_round == 0:
                    stagnant_rounds += 1
                else:
                    # Discovered items on screen, though all were duplicates
                    stagnant_rounds = stagnant_rounds + 1 if skip_duplicates else 0

                pct = min(97.0, 10.0 + (saved_total / max_items) * 87.0)
                context.emit_event(
                    LogLevel.INFO,
                    "CRAWL_PROGRESS",
                    f"[{account_desc}] Đã lưu {saved_total}/{max_items} mục tiêu mới "
                    f"(Bỏ qua trùng: {skipped_total}, Cập nhật: {updated_total}, Lần cuộn #{scroll_round + 1}).",
                    progress=pct,
                    metadata={
                        "saved": saved_total,
                        "skipped_duplicates": skipped_total,
                        "updated": updated_total,
                        "scroll_round": scroll_round + 1,
                    },
                )

                if (saved_total + updated_total) >= max_items:
                    break
                if stagnant_rounds >= max_stagnant_rounds:
                    context.emit_event(
                        LogLevel.INFO,
                        "CRAWL_END_OF_LIST",
                        f"Không phát hiện thêm mục tiêu mới sau {max_stagnant_rounds} lần cuộn liên tiếp. Kết thúc phiên quét.",
                        progress=pct,
                    )
                    break

                scroll_round += 1
                session.scroll_page(delta_y=random.randint(750, 1150), container_selector=scroll_selector)
                wait_sec = random.uniform(scroll_delay * 0.7, scroll_delay * 1.3)
                self._sleep_with_checkpoints(context, wait_sec)

            context.emit_event(
                LogLevel.INFO,
                "CRAWL_COMPLETED",
                f"Hoàn tất {mode_name} [{source_label}]: "
                f"Lưu mới {saved_total}, cập nhật {updated_total}, bỏ qua trùng lặp {skipped_total}.",
                progress=100.0,
                metadata={
                    "source": source_label,
                    "saved": saved_total,
                    "updated": updated_total,
                    "skipped_duplicates": skipped_total,
                },
            )
            return {
                "source": source_label,
                "saved": saved_total,
                "updated": updated_total,
                "skipped_duplicates": skipped_total,
            }
        finally:
            if session is not None:
                try:
                    browser_manager.close_session(context.job_id)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Target Resolution & Browser DOM Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_account_label(context: JobContext) -> str:
        if context.account_username:
            return f"{context.account_uid} (@{context.account_username})"
        return context.account_uid

    @staticmethod
    def _resolve_target(crawl_mode: str, raw_target: str) -> tuple[str, str]:
        """Convert user input into target TikTok URL and normalized source identifier."""
        cleaned = raw_target.strip()
        if crawl_mode == "keyword_search":
            encoded_q = urllib.parse.quote(cleaned)
            return f"https://www.tiktok.com/search?q={encoded_q}", f"keyword:{cleaned}"

        if crawl_mode == "video_commenters":
            if cleaned.startswith(("http://", "https://")):
                url = cleaned
            elif cleaned.isdigit():
                url = f"https://www.tiktok.com/@tiktok/video/{cleaned}"
            else:
                url = f"https://{cleaned.lstrip('/')}"
            vid_match = re.search(r"/video/(\d+)", url)
            vid_tag = vid_match.group(1) if vid_match else cleaned[:80]
            return url, f"comment:{vid_tag}"

        # profile_followers or profile_following
        url_match = re.search(r"tiktok\.com/@([^/?#&]+)", cleaned, re.IGNORECASE)
        if url_match:
            username = url_match.group(1).strip()
        else:
            username = cleaned.lstrip("@").split("/")[0].split("?")[0].strip()
        if not username:
            raise ValueError("Tên kênh TikTok mục tiêu không hợp lệ.")
        prefix = "followers" if crawl_mode == "profile_followers" else "following"
        return f"https://www.tiktok.com/@{username}", f"{prefix}:@{username}"

    @staticmethod
    def _open_profile_list_modal(session: BrowserSession, crawl_mode: str) -> bool:
        """Click followers or following counter on a TikTok profile page."""
        selector = (
            '[data-e2e="followers"], a[href*="/followers"]'
            if crawl_mode == "profile_followers"
            else '[data-e2e="following"], a[href*="/following"]'
        )
        script = f"""
        (() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (el) {{
                el.click();
                return true;
            }}
            return false;
        }})()
        """
        return bool(session.evaluate_js(script))

    @staticmethod
    def _ensure_comments_expanded(session: BrowserSession) -> None:
        """Attempt to expand comment drawer if video page collapsed it."""
        script = """
        (() => {
            const list = document.querySelector('[data-e2e="comment-list"], div[class*="DivCommentListContainer"]');
            if (!list) {
                const icon = document.querySelector('[data-e2e="comment-icon"], button[aria-label*="comment" i]');
                if (icon) { icon.click(); }
            }
        })()
        """
        session.evaluate_js(script)

    @staticmethod
    def _build_extract_script(crawl_mode: str) -> str:
        """Build self-contained DOM extraction script for each crawl mode."""
        if crawl_mode == "keyword_search":
            return """
            (() => {
                const out = [];
                const seen = new Set();
                const cards = document.querySelectorAll(
                    '[data-e2e="search_top-item"], [data-e2e="search_video-item"], ' +
                    '[data-e2e="search-user-info-container"], [data-e2e="search-user-item"], ' +
                    'div[class*="DivItemContainerV2"]'
                );
                const pushUser = (username, displayName, profileUrl, meta) => {
                    const clean = (username || '').replace(/^@+/, '').trim();
                    if (!clean || clean === 'explore' || clean === 'search' || clean === 'login') return;
                    const key = clean.toLowerCase();
                    if (seen.has(key)) return;
                    seen.add(key);
                    out.push({
                        external_id: key,
                        display_name: (displayName || clean).trim(),
                        profile_url: profileUrl || ('https://www.tiktok.com/@' + clean),
                        metadata: meta || {}
                    });
                };

                cards.forEach(card => {
                    const userLink = card.querySelector('a[href*="/@"]');
                    const href = userLink ? (userLink.getAttribute('href') || '') : '';
                    const match = href.match(/\\/@([A-Za-z0-9_.]+)/);
                    if (!match) return;
                    const username = match[1];
                    const nameEl = card.querySelector(
                        '[data-e2e="search-card-user-unique-id"], [data-e2e="search-user-nickname"], ' +
                        'p[data-e2e="search-card-user-unique-id"], span[data-e2e="search-card-user-unique-id"]'
                    );
                    const descEl = card.querySelector('[data-e2e="search-card-desc"], [data-e2e="new-desc-span"]');
                    const videoLink = card.querySelector('a[href*="/video/"]');
                    pushUser(
                        username,
                        nameEl ? nameEl.textContent : username,
                        'https://www.tiktok.com/@' + username,
                        {
                            mode: 'keyword_search',
                            video_url: videoLink ? videoLink.href : '',
                            caption: descEl ? descEl.textContent.trim().slice(0, 240) : ''
                        }
                    );
                });

                // Fallback to direct profile links in main search area
                if (out.length === 0) {
                    const mainArea = document.querySelector('main') || document.body;
                    mainArea.querySelectorAll('a[href*="/@"]').forEach(a => {
                        const m = (a.getAttribute('href') || '').match(/\\/@([A-Za-z0-9_.]+)/);
                        if (m) {
                            pushUser(m[1], a.textContent || m[1], 'https://www.tiktok.com/@' + m[1], {mode: 'keyword_search'});
                        }
                    });
                }
                return out;
            })()
            """

        if crawl_mode == "video_commenters":
            return """
            (() => {
                const out = [];
                const seen = new Set();
                const items = document.querySelectorAll(
                    '[data-e2e="comment-item"], div[class*="DivCommentItemContainer"], div[class*="DivCommentContentWrapper"]'
                );
                items.forEach(item => {
                    const link = item.querySelector('a[href*="/@"]');
                    if (!link) return;
                    const href = link.getAttribute('href') || '';
                    const m = href.match(/\\/@([A-Za-z0-9_.]+)/);
                    if (!m) return;
                    const key = m[1].toLowerCase();
                    if (seen.has(key)) return;
                    seen.add(key);

                    const authorEl = item.querySelector('[data-e2e="comment-username-1"] span, [data-e2e="comment-username-1"]');
                    const textEl = item.querySelector('[data-e2e="comment-level-1"] span, [data-e2e="comment-level-1"]');
                    out.push({
                        external_id: key,
                        display_name: (authorEl ? authorEl.textContent : m[1]).trim() || m[1],
                        profile_url: 'https://www.tiktok.com/@' + m[1],
                        metadata: {
                            mode: 'video_commenters',
                            video_url: window.location.href,
                            comment: textEl ? textEl.textContent.trim().slice(0, 300) : ''
                        }
                    });
                });
                return out;
            })()
            """

        # profile_followers / profile_following
        return f"""
        (() => {{
            const out = [];
            const seen = new Set();
            const modal = document.querySelector('[role="dialog"], [data-e2e="user-list-container"], div[class*="DivUserListContainer"]') || document;
            const rows = modal.querySelectorAll('[data-e2e="user-list-item"], [data-e2e="follow-user-item"], li, a[href*="/@"]');
            rows.forEach(row => {{
                const link = row.tagName === 'A' ? row : row.querySelector('a[href*="/@"]');
                if (!link) return;
                const href = link.getAttribute('href') || '';
                const m = href.match(/\\/@([A-Za-z0-9_.]+)/);
                if (!m) return;
                const key = m[1].toLowerCase();
                if (seen.has(key)) return;
                seen.add(key);

                const nickEl = row.querySelector ? row.querySelector('[data-e2e="user-nickname"], span[class*="SpanNickname"], p[class*="PUniqueId"]') : null;
                out.push({{
                    external_id: key,
                    display_name: (nickEl ? nickEl.textContent : link.textContent || m[1]).trim() || m[1],
                    profile_url: 'https://www.tiktok.com/@' + m[1],
                    metadata: {{
                        mode: {json.dumps(crawl_mode)},
                        channel_url: window.location.href
                    }}
                }});
            }});
            return out;
        }})()
        """

    # ------------------------------------------------------------------
    # SQLite Persistence & Deduplication
    # ------------------------------------------------------------------

    @staticmethod
    def _load_existing_ids(
        db: LocalDatabase,
        owner_user_id: str,
        source: str,
        dedup_scope: str,
    ) -> set[str]:
        """Fetch existing external_ids to prevent duplicates before insert."""
        conn = db.connect()
        try:
            if dedup_scope == "all":
                rows = conn.execute(
                    "SELECT external_id FROM collected_targets WHERE owner_user_id = ?",
                    (owner_user_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT external_id FROM collected_targets WHERE owner_user_id = ? AND source = ?",
                    (owner_user_id, source),
                ).fetchall()
            return {str(r[0]).lower() for r in rows if r[0]}
        finally:
            conn.close()

    @staticmethod
    def _persist_targets(
        db: LocalDatabase,
        owner_user_id: str,
        source: str,
        items: list[dict[str, Any]],
        skip_duplicates: bool,
    ) -> tuple[int, int]:
        """Insert collected targets into SQLite using owner-scoped transaction."""
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
        inserted = 0
        updated = 0

        with db.transaction(owner_user_id) as txn:
            for item in items:
                meta_json = json.dumps(item.get("metadata") or {}, ensure_ascii=False)
                if skip_duplicates:
                    cursor = txn.execute(
                        """
                        INSERT OR IGNORE INTO collected_targets
                            (id, owner_user_id, external_id, source, display_name, profile_url, metadata_json, collected_at)
                        VALUES
                            (:id, :owner_user_id, :external_id, :source, :display_name, :profile_url, :metadata_json, :collected_at)
                        """,
                        {
                            "id": str(uuid.uuid4()),
                            "owner_user_id": owner_user_id,
                            "external_id": item["external_id"],
                            "source": source,
                            "display_name": item.get("display_name") or item["external_id"],
                            "profile_url": item.get("profile_url") or "",
                            "metadata_json": meta_json,
                            "collected_at": now,
                        },
                    )
                    if cursor.rowcount > 0:
                        inserted += 1
                else:
                    exists = txn.execute(
                        """
                        SELECT 1 FROM collected_targets
                        WHERE owner_user_id = :owner_user_id
                          AND external_id = :external_id
                          AND source = :source
                        """,
                        {
                            "owner_user_id": owner_user_id,
                            "external_id": item["external_id"],
                            "source": source,
                        },
                    ).fetchone()
                    txn.execute(
                        """
                        INSERT INTO collected_targets
                            (id, owner_user_id, external_id, source, display_name, profile_url, metadata_json, collected_at)
                        VALUES
                            (:id, :owner_user_id, :external_id, :source, :display_name, :profile_url, :metadata_json, :collected_at)
                        ON CONFLICT(owner_user_id, external_id, source) DO UPDATE SET
                            display_name = excluded.display_name,
                            profile_url = excluded.profile_url,
                            metadata_json = excluded.metadata_json,
                            collected_at = excluded.collected_at
                        """,
                        {
                            "id": str(uuid.uuid4()),
                            "owner_user_id": owner_user_id,
                            "external_id": item["external_id"],
                            "source": source,
                            "display_name": item.get("display_name") or item["external_id"],
                            "profile_url": item.get("profile_url") or "",
                            "metadata_json": meta_json,
                            "collected_at": now,
                        },
                    )
                    if exists:
                        updated += 1
                    else:
                        inserted += 1

        return inserted, updated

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
