"""TikTok Account Warming & Interaction Integration Adapter."""
from __future__ import annotations

import logging
import random
import re
import time
from typing import Any

from tikauto.core.browser.manager import BrowserManager
from tikauto.core.workers.context import JobContext
from tikauto.core.workers.models import LogLevel
from tikauto.integrations.base import BaseIntegrationAdapter

logger = logging.getLogger(__name__)

_SPIN_PATTERN = re.compile(r"\{([^{}]+)\}")

_DEFAULT_COMMENTS = [
    "{Video hay quá|Tuyệt vời|Quá đỉnh|Hay thật sự} {ạ|bạn ơi|shop ơi|nè} {❤️|👍|🔥}",
    "{Nội dung rất ý nghĩa|Rất hữu ích|Học hỏi được nhiều} {cảm ơn bạn|chúc bạn ngày mới tốt lành}!",
    "{Thả tim cho bạn|Ủng hộ kênh nhé|Theo dõi nhau nhé} {bạn ơi|ạ}!",
    "{Chúc kênh ngày càng phát triển|Tương tác vui vẻ nhé|Video chất lượng lắm} {nè|nha|ạ}!",
]


def resolve_spin_text(text: str) -> str:
    """
    Recursively resolves nested spin text patterns like:
    '{Hay quá|{Tuyệt vời|Đỉnh cao}} {bạn ơi|shop ơi}!'
    """
    if not text:
        return ""
    # Continue resolving as long as there is an innermost {option1|option2}
    depth = 0
    while depth < 20:  # safety limit for deep nesting
        match = _SPIN_PATTERN.search(text)
        if not match:
            break
        options = [opt.strip() for opt in match.group(1).split("|")]
        chosen = random.choice(options) if options else ""
        text = text[:match.start()] + chosen + text[match.end():]
        depth += 1
    return text.strip()


class AccountWarmingAdapter(BaseIntegrationAdapter):
    """
    Simulates human-like TikTok browsing, video watching, automatic likes,
    and comment posting with multi-level spin text resolution.
    """
    kind = "account_warming"
    display_name = "Nuôi tài khoản & Tương tác"
    required_feature_flag = "account_warming"
    default_timeout_seconds = 60
    description = "Tự động lướt video theo kịch bản, thả tim ngẫu nhiên và bình luận với nội dung Spin Text."

    def execute(self, context: JobContext) -> dict[str, Any]:
        """
        Main execution loop for account warming scenario.
        Continuously performs video browsing cycles while periodically checking for
        pause, cancellation, and kill-switch events.
        """
        config = context.config or {}
        duration_minutes = float(config.get("duration_minutes", 5.0))
        total_duration_sec = max(10.0, duration_minutes * 60.0)
        like_prob = float(config.get("like_probability", 30.0))
        comment_prob = float(config.get("comment_probability", 15.0))
        min_delay = max(1.0, float(config.get("min_delay_sec", 3.0)))
        max_delay = max(min_delay, float(config.get("max_delay_sec", 8.0)))

        raw_comments = config.get("comments_pool", [])
        if isinstance(raw_comments, str):
            comments_pool = [line.strip() for line in raw_comments.splitlines() if line.strip()]
        else:
            comments_pool = [str(c).strip() for c in raw_comments if str(c).strip()]
        if not comments_pool:
            comments_pool = _DEFAULT_COMMENTS

        account_desc = f"{context.account_uid}"
        if context.account_username:
            account_desc += f" (@{context.account_username})"

        # Initialize Browser Automation (Hidden by default, can be toggled on-screen)
        browser_manager = BrowserManager.get_instance()
        proxy_url = self.build_proxy_url(context.proxy_config)
        cookie = context.secrets.get("cookie") or context.secrets.get("COOKIE")
        session = None
        try:
            session = browser_manager.start_session(
                job_id=context.job_id,
                account_id=context.account_id or context.account_uid,
                proxy_url=proxy_url,
                cookies=cookie,
                start_hidden=True,
                initial_url="https://www.tiktok.com/foryou",
            )
            logger.info("Browser session initialized for job %s (running hidden)", context.job_id)
        except Exception as e:
            context.emit_event(
                LogLevel.ERROR,
                "BROWSER_START_FAILED",
                f"Không thể khởi chạy trình duyệt Chrome để nuôi tài khoản: {e}",
                progress=5.0,
            )
            raise

        client = self.create_http_client(context)

        context.emit_event(
            LogLevel.INFO,
            "WARMING_STARTED",
            f"Bắt đầu phiên nuôi tài khoản [{account_desc}] trong {duration_minutes:.1f} phút "
            f"(Thả tim: {like_prob:.0f}%, Bình luận: {comment_prob:.0f}%, Nghỉ: {min_delay:.0f}-{max_delay:.0f}s)...",
            progress=1.0,
            metadata={
                "duration_minutes": duration_minutes,
                "like_prob": like_prob,
                "comment_prob": comment_prob,
                "browser_active": session is not None,
            },
        )

        start_time = time.monotonic()
        videos_watched = 0
        likes_count = 0
        comments_count = 0
        video_index = 0

        try:
            if session:
                self._sleep_with_checkpoints(context, 3.0)
                try:
                    session.ensure_for_you_feed()
                except Exception:
                    pass

            while True:
                context.check_point()
                now = time.monotonic()
                elapsed = now - start_time
                if elapsed >= total_duration_sec:
                    break

                video_index += 1
                progress = min(98.0, 1.0 + (elapsed / total_duration_sec) * 97.0)

                # Simulated video watch duration
                watch_time = random.uniform(min_delay, max_delay)
                remaining = total_duration_sec - elapsed
                if watch_time > remaining:
                    watch_time = remaining

                context.emit_event(
                    LogLevel.INFO,
                    "WATCH_VIDEO",
                    f"[Video #{video_index}] Đang xem video theo kịch bản ({watch_time:.1f}s)...",
                    progress=progress,
                    metadata={"video_index": video_index, "watch_seconds": round(watch_time, 1)},
                )

                # Browser scrolls to next video (keep video #1 on screen first) or HTTP probe keepalive
                if session:
                    if video_index > 1:
                        try:
                            session.scroll_next_video()
                        except Exception:
                            pass
                else:
                    self._probe_feed_activity(client, context)

                # Watch video in fine-grained intervals to respond instantly to Pause/Stop
                self._sleep_with_checkpoints(context, watch_time)
                videos_watched += 1

                # Like decision based on probability
                if random.uniform(0.0, 100.0) < like_prob:
                    if session:
                        liked = False
                        like_error = ""
                        try:
                            liked = session.click_like()
                        except Exception as exc:
                            like_error = str(exc)

                        if liked:
                            likes_count += 1
                            context.emit_event(
                                LogLevel.INFO,
                                "LIKE_VIDEO",
                                f"[Video #{video_index}] ❤️ Đã thả tim video thành công (Tổng tim: {likes_count}).",
                                progress=progress,
                                metadata={"video_index": video_index, "total_likes": likes_count},
                            )
                        else:
                            if session.has_captcha():
                                reason = "TikTok yêu cầu giải CAPTCHA — hãy bấm nút 'Xem' để xác minh thủ công"
                            else:
                                reason = (
                                    like_error
                                    or "Không tìm thấy nút tim hoặc tài khoản chưa đăng nhập TikTok"
                                )
                            context.emit_event(
                                LogLevel.WARNING,
                                "LIKE_VIDEO_FAILED",
                                f"[Video #{video_index}] ⚠️ Thả tim không thành công ({reason}).",
                                progress=progress,
                                metadata={"video_index": video_index, "reason": reason},
                            )
                    else:
                        context.emit_event(
                            LogLevel.WARNING,
                            "LIKE_VIDEO_FAILED",
                            f"[Video #{video_index}] ⚠️ Bỏ qua thả tim vì trình duyệt chưa khởi chạy.",
                            progress=progress,
                            metadata={"video_index": video_index, "reason": "no_browser_session"},
                        )
                    self._sleep_with_checkpoints(context, random.uniform(0.6, 1.4))

                # Comment decision based on probability
                if random.uniform(0.0, 100.0) < comment_prob:
                    template = random.choice(comments_pool)
                    final_comment = resolve_spin_text(template)
                    if session:
                        commented = False
                        comment_error = ""
                        try:
                            commented = session.post_comment(final_comment)
                        except Exception as exc:
                            comment_error = str(exc)

                        if commented:
                            comments_count += 1
                            context.emit_event(
                                LogLevel.INFO,
                                "POST_COMMENT",
                                f'[Video #{video_index}] 💬 Đã gửi bình luận: "{final_comment}" (Tổng bình luận: {comments_count}).',
                                progress=progress,
                                metadata={
                                    "video_index": video_index,
                                    "comment": final_comment,
                                    "total_comments": comments_count,
                                },
                            )
                        else:
                            if session.has_captcha():
                                reason = "TikTok yêu cầu giải CAPTCHA — hãy bấm nút 'Xem' để xác minh thủ công"
                            else:
                                reason = (
                                    comment_error
                                    or "Không mở được khung bình luận hoặc tài khoản chưa đăng nhập TikTok"
                                )
                            context.emit_event(
                                LogLevel.WARNING,
                                "POST_COMMENT_FAILED",
                                f'[Video #{video_index}] ⚠️ Gửi bình luận không thành công ({reason}).',
                                progress=progress,
                                metadata={"video_index": video_index, "reason": reason},
                            )
                    else:
                        context.emit_event(
                            LogLevel.WARNING,
                            "POST_COMMENT_FAILED",
                            f"[Video #{video_index}] ⚠️ Bỏ qua bình luận vì trình duyệt chưa khởi chạy.",
                            progress=progress,
                            metadata={"video_index": video_index, "reason": "no_browser_session"},
                        )
                    self._sleep_with_checkpoints(context, random.uniform(0.8, 2.0))

                # Natural pause between scrolling to the next video
                scroll_interval = random.uniform(0.5, 1.5)
                self._sleep_with_checkpoints(context, scroll_interval)

            # Final completion milestone
            context.emit_event(
                LogLevel.INFO,
                "WARMING_COMPLETED",
                f"Hoàn thành kịch bản nuôi nick [{account_desc}]: "
                f"Đã xem {videos_watched} video, thả {likes_count} tim, gửi {comments_count} bình luận.",
                progress=100.0,
                metadata={
                    "videos_watched": videos_watched,
                    "likes_count": likes_count,
                    "comments_count": comments_count,
                    "total_duration_minutes": duration_minutes,
                },
            )

            return {
                "videos_watched": videos_watched,
                "likes_count": likes_count,
                "comments_count": comments_count,
                "duration_minutes": duration_minutes,
            }

        finally:
            if session:
                try:
                    browser_manager.close_session(context.job_id)
                except Exception:
                    pass
            client.close()

    def _sleep_with_checkpoints(self, context: JobContext, seconds: float) -> None:
        """
        Sleep for the specified duration divided into 0.2s slices,
        invoking check_point() at each step to catch Pause / Stop / Kill-switch immediately.
        """
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            context.check_point()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            step = min(0.2, remaining)
            time.sleep(step)

    def _probe_feed_activity(self, client: Any, context: JobContext) -> None:
        """
        Lightweight simulated request through the assigned proxy to ensure
        the session and proxy keepalive stay active.
        """
        try:
            # TikTok trending / explore endpoint check with low timeout
            client.get("https://www.tiktok.com/explore", timeout=4.0)
        except Exception:
            # Transient networking hiccups while browsing shouldn't crash the scenario
            pass
