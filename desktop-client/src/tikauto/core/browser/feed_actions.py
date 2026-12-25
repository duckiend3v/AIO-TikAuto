"""TikTok For You feed interaction helpers executed over a BrowserSession."""
from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tikauto.core.browser.manager import BrowserSession


def has_captcha(session: BrowserSession) -> bool:
    """Detect whether TikTok is currently showing a CAPTCHA challenge (never bypass)."""
    script = """
    (() => {
        const cap = document.querySelector(
            '.captcha-verify-container, #captcha-verify-container-main-page, #tiktok-verify-ele'
        );
        if (!cap) return false;
        const r = cap.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    })()
    """
    return bool(session.evaluate_js(script))


def dismiss_popups(session: BrowserSession) -> None:
    """Dismiss guest modals, passkey prompts, and onboarding guide overlays safely (never CAPTCHA)."""
    script = """
    (() => {
        const isCaptcha = (node) => Boolean(
            node && node.closest && node.closest(
                '.captcha-verify-container, #captcha-verify-container-main-page, #tiktok-verify-ele'
            )
        );

        // 1. Dismiss floating Lottie guide overlay (e.g. "Got it")
        const guides = document.querySelectorAll('[class*="DivGuideContainer"]');
        guides.forEach(g => {
            try {
                if (isCaptcha(g)) return;
                const btn = g.querySelector('button, [role="button"]');
                if (btn) btn.click();
                else g.click();
            } catch (e) {}
        });

        // 2. Dismiss passkey / promo TUXModal dialogs (e.g. "Maybe later") without touching CAPTCHA
        const dismissTexts = [
            'maybe later', 'not now', 'skip', 'no thanks', 'got it',
            'để sau', 'lúc khác', 'bỏ qua', 'không, cảm ơn'
        ];
        const modals = document.querySelectorAll('.TUXModal[role="dialog"], div[role="dialog"]');
        modals.forEach(m => {
            try {
                if (isCaptcha(m)) return;
                const r = m.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) return;
                const btns = m.querySelectorAll('button, [role="button"]');
                for (const b of btns) {
                    const txt = (b.innerText || b.textContent || '').trim().toLowerCase();
                    if (dismissTexts.some(k => txt === k || txt.includes(k))) {
                        b.click();
                        return;
                    }
                }
            } catch (e) {}
        });

        // 3. Dismiss guest/promo close buttons without touching comment drawer or CAPTCHA
        const closeBtns = document.querySelectorAll(
            'div[data-e2e="modal-close-inner-button"], ' +
            'button[data-e2e="modal-close-inner-button"], ' +
            '[data-e2e="close-icon"], ' +
            'button[aria-label="Close"], ' +
            'button[aria-label="Đóng"]'
        );
        closeBtns.forEach(btn => {
            try {
                if (isCaptcha(btn)) return;
                if (btn.closest('[class*="CommentSidebar"], [class*="DivComment"]')) return;
                btn.click();
            } catch (e) {}
        });
    })()
    """
    session.evaluate_js(script)


def close_comment_drawer(session: BrowserSession) -> None:
    """Close the comment sidebar/drawer so vertical feed scrolling keeps working."""
    find_close_script = """
    (() => {
        const selectors = [
            '[class*="CommentSidebar"] button[aria-label*="Close" i]',
            '[class*="CommentSidebar"] button[aria-label*="Đóng" i]',
            '[class*="DivComment"] button[aria-label*="Close" i]',
            '[class*="DivComment"] button[aria-label*="Đóng" i]',
            'button[data-e2e="browse-close"]',
            'div[data-e2e="browse-close"]'
        ];
        for (const sel of selectors) {
            const els = document.querySelectorAll(sel);
            for (const el of els) {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < window.innerHeight) {
                    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                }
            }
        }
        return null;
    })()
    """
    pos = session.evaluate_js(find_close_script)
    if isinstance(pos, dict):
        session.click_at(pos["x"], pos["y"])
        time.sleep(0.45)
    elif not has_captcha(session):
        # At 450x840 mobile-width view, opening comments navigates SPA to /@user/video/...
        path = str(session.evaluate_js("window.location.pathname || ''") or "").strip()
        if path not in ("", "/", "/foryou"):
            session.evaluate_js("window.history.back();")
            time.sleep(0.8)
        else:
            session.press_key("Escape", "Escape", 27)
            time.sleep(0.45)


def ensure_for_you_feed(session: BrowserSession) -> bool:
    """Dismiss overlays and keep the browser on the TikTok For You feed (/foryou or /)."""
    # If a comment sidebar is currently open, close it first so TikTok returns to /foryou
    has_drawer = bool(session.evaluate_js(
        'Boolean(document.querySelector(\'[data-e2e="comment-input"], [class*="CommentSidebar"]\'))'
    ))
    if has_drawer:
        close_comment_drawer(session)

    pathname = str(session.evaluate_js("window.location.pathname || ''") or "").strip()
    if pathname not in ("", "/", "/foryou"):
        nav_pos = session.evaluate_js("""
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
            session.click_at(nav_pos["x"], nav_pos["y"])
            time.sleep(2.0)
            pathname = str(session.evaluate_js("window.location.pathname || ''") or "").strip()

        if pathname not in ("", "/", "/foryou"):
            session.navigate("https://www.tiktok.com/foryou", wait=False)
            time.sleep(2.5)
            pathname = str(session.evaluate_js("window.location.pathname || ''") or "").strip()

    dismiss_popups(session)
    return pathname in ("", "/", "/foryou")


def scroll_page(
    session: BrowserSession,
    delta_y: int = 900,
    container_selector: str | None = None,
) -> None:
    """Scroll either a scrollable container element (e.g., modal/#column-list-container) or window."""
    dismiss_popups(session)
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
            const feed = document.querySelector('#column-list-container');
            if (feed && feed.scrollHeight > feed.clientHeight + 20) {{
                feed.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
                return true;
            }}
            window.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
            return false;
        }})()
        """
    else:
        script = f"""
        (() => {{
            const feed = document.querySelector('#column-list-container');
            if (feed && feed.scrollHeight > feed.clientHeight + 20) {{
                feed.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
                return true;
            }}
            window.scrollBy({{ top: {scroll_px}, behavior: 'smooth' }});
            return false;
        }})()
        """
    session.evaluate_js(script)


def has_login_modal(session: BrowserSession) -> bool:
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
    return bool(session.evaluate_js(script))


def scroll_next_video(session: BrowserSession) -> None:
    """Advance to the next video on the TikTok For You feed."""
    ensure_for_you_feed(session)
    dismiss_popups(session)

    next_pos = session.evaluate_js("""
    (() => {
        const btn = document.querySelector(
            'button[data-e2e="feed-navigation-next"], [data-key-interaction="feed_nav_next"]'
        );
        if (!btn) return null;
        if (btn.disabled || btn.getAttribute('aria-disabled') === 'true') return null;
        const r = btn.getBoundingClientRect();
        if (r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < window.innerHeight) {
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }
        return null;
    })()
    """)
    if isinstance(next_pos, dict):
        session.click_at(next_pos["x"], next_pos["y"])
        return

    session.press_key("ArrowDown", "ArrowDown", 40)
    scroll_page(session, delta_y=700)


def click_like(session: BrowserSession) -> bool:
    """Locate the visible like button closest to center, click via CDP, and verify."""
    ensure_for_you_feed(session)
    dismiss_popups(session)

    locate_script = """
    (() => {
        const centerY = window.innerHeight / 2;
        const raw = Array.from(document.querySelectorAll(
            '[data-e2e="like-icon"], [data-e2e="feed-like-icon"], ' +
            '[data-key-interaction="action_like"], ' +
            '[role="button"][aria-label*="Like" i], [role="button"][aria-label*="Thích" i], ' +
            'button[aria-label*="Like" i], button[aria-label*="Thích" i]'
        ));
        let best = null;
        let bestDist = Infinity;
        for (const el of raw) {
            const clickEl = el.querySelector('button[data-testid="tux-web-icon-button"], button') || el;
            const r = clickEl.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) continue;
            if (r.bottom <= 0 || r.top >= window.innerHeight) continue;
            const cy = (r.top + r.bottom) / 2;
            const dist = Math.abs(cy - centerY);
            if (dist < bestDist) {
                bestDist = dist;
                best = { container: el, clickEl: clickEl, rect: r };
            }
        }
        if (!best) return null;

        const isActive = (container, clickEl) => {
            const targets = [container, clickEl, container.closest('[aria-pressed]')].filter(Boolean);
            for (const t of targets) {
                if (t.getAttribute && t.getAttribute('aria-pressed') === 'true') return true;
            }
            const nodes = [container, ...container.querySelectorAll('svg, path, span')];
            for (const n of nodes) {
                const fillAttr = (n.getAttribute && (n.getAttribute('fill') || '')).toLowerCase();
                if (fillAttr.includes('fe2c55') || fillAttr.includes('ff3b5c')) return true;
                const st = window.getComputedStyle(n);
                const c = (st.color || '') + ' ' + (st.fill || '');
                if (c.includes('254, 44, 85') || c.includes('255, 59, 92')) return true;
            }
            return false;
        };

        const countEl = best.container.querySelector('[data-e2e="like-count"]') ||
                        (best.container.parentElement && best.container.parentElement.querySelector('[data-e2e="like-count"]'));
        const r = best.rect;
        return {
            x: r.left + r.width / 2,
            y: r.top + r.height / 2,
            alreadyLiked: isActive(best.container, best.clickEl),
            likeCount: countEl ? (countEl.innerText || '').trim() : ''
        };
    })()
    """

    info = session.evaluate_js(locate_script)
    if not isinstance(info, dict):
        return False
    if info.get("alreadyLiked"):
        return True

    session.click_at(info["x"], info["y"])
    time.sleep(0.85)

    if has_login_modal(session) or has_captcha(session):
        dismiss_popups(session)
        return False

    after = session.evaluate_js(locate_script)
    if isinstance(after, dict) and after.get("alreadyLiked"):
        return True

    # Fallback shortcut L (For You feed like hotkey)
    session.press_key("l", "KeyL", 76)
    time.sleep(0.85)

    if has_login_modal(session) or has_captcha(session):
        dismiss_popups(session)
        return False

    after_key = session.evaluate_js(locate_script)
    return bool(isinstance(after_key, dict) and after_key.get("alreadyLiked"))


def post_comment(session: BrowserSession, comment_text: str) -> bool:
    """Open comment drawer if hidden, focus Draft.js editor, insert text via CDP, and submit."""
    ensure_for_you_feed(session)
    dismiss_popups(session)

    find_editor_script = """
    (() => {
        const selectors = [
            '[data-e2e="comment-text"] .public-DraftEditor-content',
            'div[data-e2e="comment-input"] .public-DraftEditor-content',
            'div[data-e2e="comment-input"] div[contenteditable="true"]',
            'div[data-e2e="comment-input"] [role="textbox"]',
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
            '[data-e2e="comment-icon"], [data-e2e="browse-comment-icon"], ' +
            '[data-key-interaction="action_comment"], ' +
            '[role="button"][aria-label*="comment" i], [role="button"][aria-label*="bình luận" i], ' +
            'button[aria-label*="comment" i], button[aria-label*="bình luận" i]'
        ));
        let best = null;
        let bestDist = Infinity;
        for (const el of raw) {
            const clickEl = el.querySelector('button[data-testid="tux-web-icon-button"], button') || el;
            const r = clickEl.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) continue;
            if (r.bottom <= 0 || r.top >= window.innerHeight) continue;
            const dist = Math.abs((r.top + r.bottom) / 2 - centerY);
            if (dist < bestDist) {
                bestDist = dist;
                best = r;
            }
        }
        if (!best) return null;
        return { x: best.left + best.width / 2, y: best.top + best.height / 2 };
    })()
    """

    opened_drawer = False
    input_pos = session.evaluate_js(find_editor_script)

    if not isinstance(input_pos, dict):
        trigger_pos = session.evaluate_js(find_trigger_script)
        if not isinstance(trigger_pos, dict):
            return False
        session.click_at(trigger_pos["x"], trigger_pos["y"])
        opened_drawer = True

        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            time.sleep(0.25)
            if has_captcha(session):
                return False
            if has_login_modal(session):
                dismiss_popups(session)
                close_comment_drawer(session)
                return False
            has_login_bar = bool(session.evaluate_js(
                'Boolean(document.querySelector(\'[class*="DivLoginBar"], .comment-login-bar\'))'
            ))
            if has_login_bar:
                close_comment_drawer(session)
                return False
            input_pos = session.evaluate_js(find_editor_script)
            if isinstance(input_pos, dict):
                break

    if not isinstance(input_pos, dict):
        if opened_drawer:
            close_comment_drawer(session)
        return False

    if has_captcha(session):
        return False

    # Focus the Draft.js contenteditable textbox directly
    session.click_at(input_pos["x"], input_pos["y"])
    time.sleep(0.25)

    if has_captcha(session):
        return False
    if has_login_modal(session):
        dismiss_popups(session)
        if opened_drawer:
            close_comment_drawer(session)
        return False

    session.insert_text(comment_text)
    time.sleep(0.35)

    editor_state_script = """
    (() => {
        const editor = document.querySelector(
            '[data-e2e="comment-text"] .public-DraftEditor-content, ' +
            'div[data-e2e="comment-input"] .public-DraftEditor-content, ' +
            'div[data-e2e="comment-input"] div[contenteditable="true"], ' +
            'div[contenteditable="true"][role="textbox"]'
        );
        const postBtn = document.querySelector(
            'button[data-e2e="comment-post"], div[data-e2e="comment-post"]'
        );
        const rawTxt = editor ? (editor.innerText || editor.textContent || '') : '';
        const cleaned = rawTxt.replace(/\\u200b/g, '').trim();
        const isPlaceholder = cleaned === 'Add comment...' || cleaned === 'Thêm bình luận...';
        const btnEnabled = postBtn ? (!postBtn.disabled && postBtn.getAttribute('aria-disabled') !== 'true') : false;
        let postPos = null;
        if (postBtn) {
            const r = postBtn.getBoundingClientRect();
            if (r.width > 0 && r.height > 0) {
                postPos = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
            }
        }
        return {
            text: isPlaceholder ? '' : cleaned,
            btnEnabled,
            postPos
        };
    })()
    """
    state = session.evaluate_js(editor_state_script) or {}
    if not state.get("text"):
        clean_text = json.dumps(comment_text)
        fallback_type = f"""
        (() => {{
            const el = document.querySelector(
                '[data-e2e="comment-text"] .public-DraftEditor-content, ' +
                'div[data-e2e="comment-input"] .public-DraftEditor-content, ' +
                'div[data-e2e="comment-input"] div[contenteditable="true"], ' +
                'div[contenteditable="true"][role="textbox"]'
            );
            if (!el) return false;
            el.focus();
            document.execCommand('insertText', false, {clean_text});
            el.dispatchEvent(new InputEvent('input', {{ bubbles: true, inputType: 'insertText', data: {clean_text} }}));
            return (el.innerText || el.textContent || '').replace(/\\u200b/g, '').trim().length > 0;
        }})()
        """
        if not session.evaluate_js(fallback_type):
            if opened_drawer:
                close_comment_drawer(session)
            return False
        time.sleep(0.35)
        state = session.evaluate_js(editor_state_script) or {}

    # Wait briefly for Draft.js to enable the Post button
    wait_enable = time.monotonic() + 1.2
    while time.monotonic() < wait_enable and not state.get("btnEnabled"):
        time.sleep(0.15)
        state = session.evaluate_js(editor_state_script) or {}

    post_pos = state.get("postPos")
    was_btn_enabled = bool(state.get("btnEnabled"))
    if isinstance(post_pos, dict) and was_btn_enabled:
        session.click_at(post_pos["x"], post_pos["y"])
    else:
        session.press_enter()

    clean_snippet = json.dumps(comment_text[:30])
    submitted = False
    verify_deadline = time.monotonic() + 2.8
    while time.monotonic() < verify_deadline:
        time.sleep(0.3)
        if has_captcha(session):
            return False
        if has_login_modal(session):
            dismiss_popups(session)
            if opened_drawer:
                close_comment_drawer(session)
            return False
        cur_state = session.evaluate_js(editor_state_script) or {}
        if not cur_state.get("text"):
            submitted = True
            break
        if was_btn_enabled and not cur_state.get("btnEnabled"):
            submitted = True
            break
        in_list = bool(session.evaluate_js(f"""
        (() => {{
            const items = document.querySelectorAll('[data-e2e="comment-level-1"]');
            for (const n of items) {{
                if ((n.textContent || '').includes({clean_snippet})) return true;
            }}
            return false;
        }})()
        """))
        if in_list:
            submitted = True
            break

    if opened_drawer:
        close_comment_drawer(session)

    return submitted
