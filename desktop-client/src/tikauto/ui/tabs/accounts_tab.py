"""Accounts management tab — table, KPI tiles, live filter, quick login, bulk import, export, proxy assign."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from PyQt6.QtCore import QSize, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tikauto.core.accounts.importer import _delete_account_secrets
from tikauto.core.browser.manager import BrowserManager, ProxySettings
from tikauto.core.browser.tiktok_login import (
    LoginCredentials,
    LoginOutcome,
    login_tiktok,
    parse_login_line,
)
from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.infrastructure.secret_store import get_secret
from tikauto.ui.dialogs.export_dialog import ExportDialog
from tikauto.ui.dialogs.import_dialog import ImportDialog
from tikauto.ui.dialogs.quota_dialog import QuotaEnforcementDialog
from tikauto.ui.icons import icon, status_dot_icon
from tikauto.ui.theme import COLORS, mono_font
from tikauto.ui.widgets import MetricTile

_STATUS_DOT_COLORS = {
    "imported": COLORS["info"],
    "live": COLORS["success"],
    "die": COLORS["danger"],
    "unchecked": COLORS["text_muted"],
    "quota_suspended": COLORS["warning"],
}
_STATUS_TEXT_COLORS = {
    "imported": COLORS["text_primary"],
    "live": COLORS["text_primary"],
    "die": COLORS["danger"],
    "unchecked": COLORS["text_secondary"],
    "quota_suspended": COLORS["warning"],
}
_STATUS_LABELS = {
    "imported": "Imported",
    "live": "Live",
    "die": "Die",
    "unchecked": "Unchecked",
    "quota_suspended": "Suspended",
}
_LOG_COLORS = {
    "info": QColor(COLORS["text_secondary"]),
    "success": QColor(COLORS["success"]),
    "warning": QColor(COLORS["warning"]),
    "error": QColor(COLORS["danger"]),
}
_LOG_DOT_COLORS = {
    "info": COLORS["info"],
    "success": COLORS["success"],
    "warning": COLORS["warning"],
    "error": COLORS["danger"],
}


def _login_job_id(profile_key: str) -> str:
    return f"login:{profile_key}"


class _LoginWorker(QThread):
    """Opens (or reuses) the account's Chrome over CDP and signs in, off the GUI thread."""

    status = pyqtSignal(str)
    finished_with_result = pyqtSignal(str, str)  # outcome value, message

    def __init__(self, creds: LoginCredentials, profile_key: str, proxy: ProxySettings | None) -> None:
        super().__init__()
        self._creds = creds
        self._profile_key = profile_key
        self._proxy = proxy

    def run(self) -> None:
        try:
            self.status.emit("Đang mở Chrome…")
            session = BrowserManager.get_instance().start_session(
                job_id=_login_job_id(self._profile_key),
                account_id=self._profile_key,
                proxy=self._proxy,
                start_hidden=False,
                initial_url="about:blank",
                window_size=(1000, 820),
                reuse=True,
            )
            session.set_visible(True)
            result = login_tiktok(session, self._creds, on_status=self.status.emit)
            self.finished_with_result.emit(result.outcome.value, result.message)
        except Exception as exc:
            self.finished_with_result.emit(LoginOutcome.FAILED.value, str(exc))


class AccountsTab(QWidget):
    """Tab for managing TikTok accounts."""

    def __init__(
        self,
        owner_user_id: str,
        entitlements: dict[str, Any],
        proxies_tab: Any = None,
        db: LocalDatabase | None = None,
    ) -> None:
        super().__init__()
        self._owner = owner_user_id
        self._entitlements = entitlements
        self._proxies_tab = proxies_tab
        self._db = db or get_database()
        self._account_cache: list[dict[str, Any]] = []
        self._account_logs: dict[str, tuple[str, str, str]] = {}
        self._login_worker: _LoginWorker | None = None
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(14)

        # ------------------------------------------------------------------
        # Page Header
        # ------------------------------------------------------------------
        header_row = QHBoxLayout()
        header_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Quản lý tài khoản")
        title.setObjectName("page-title")
        subtitle = QLabel("Quản lý phiên đăng nhập, trạng thái nick và cấu hình proxy.")
        subtitle.setObjectName("page-subtitle")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header_row.addLayout(title_col, 1)

        tiktok_login_button = QPushButton("Mở TikTok")
        tiktok_login_button.setIcon(icon("external_link", COLORS["text_secondary"], 14))
        tiktok_login_button.setIconSize(QSize(14, 14))
        tiktok_login_button.setToolTip("Mở trang đăng nhập TikTok trong trình duyệt mặc định.")
        tiktok_login_button.clicked.connect(self._open_tiktok_login)
        header_row.addWidget(tiktok_login_button)

        self._export_button = QPushButton("Xuất dữ liệu")
        self._export_button.setIcon(icon("download", COLORS["text_secondary"], 14))
        self._export_button.setIconSize(QSize(14, 14))
        self._export_button.clicked.connect(self._open_export)
        header_row.addWidget(self._export_button)

        self._import_button = QPushButton("Nhập tài khoản")
        self._import_button.setObjectName("primary")
        self._import_button.setIcon(icon("plus", "#FFFFFF", 14))
        self._import_button.setIconSize(QSize(14, 14))
        self._import_button.clicked.connect(self._open_import)
        header_row.addWidget(self._import_button)

        layout.addLayout(header_row)

        # ------------------------------------------------------------------
        # KPI Metric Tiles
        # ------------------------------------------------------------------
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._tile_total = MetricTile("Tất cả", "0")
        self._tile_live = MetricTile("Hoạt động", "0", dot_color=COLORS["success"])
        self._tile_pending = MetricTile("Chờ kiểm tra", "0", dot_color=COLORS["warning"])
        self._tile_error = MetricTile("Lỗi / Khóa", "0", dot_color=COLORS["danger"])
        for tile in (self._tile_total, self._tile_live, self._tile_pending, self._tile_error):
            kpi_row.addWidget(tile, 1)
        layout.addLayout(kpi_row)

        # ------------------------------------------------------------------
        # Toolbar: Filter + Quick Login (CDP)
        # ------------------------------------------------------------------
        toolbar_row = QHBoxLayout()
        toolbar_row.setSpacing(8)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Tìm UID, tên hiển thị, email…")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.textChanged.connect(self._render_filtered_rows)
        toolbar_row.addWidget(self._search_input, 2)

        self._status_filter_combo = QComboBox()
        self._status_filter_combo.setMinimumWidth(140)
        self._status_filter_combo.addItem("Tất cả trạng thái", "")
        self._status_filter_combo.addItem("Live", "live")
        self._status_filter_combo.addItem("Imported", "imported")
        self._status_filter_combo.addItem("Unchecked", "unchecked")
        self._status_filter_combo.addItem("Die", "die")
        self._status_filter_combo.addItem("Suspended", "quota_suspended")
        self._status_filter_combo.currentIndexChanged.connect(self._render_filtered_rows)
        toolbar_row.addWidget(self._status_filter_combo)

        refresh_btn = QPushButton("Làm mới")
        refresh_btn.setIcon(icon("refresh", COLORS["text_secondary"], 13))
        refresh_btn.setIconSize(QSize(13, 13))
        refresh_btn.clicked.connect(self.refresh)
        toolbar_row.addWidget(refresh_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: {COLORS['border_subtle']};")
        toolbar_row.addWidget(sep)

        self._login_input = QLineEdit()
        self._login_input.setPlaceholderText("Đăng nhập nhanh: user|pass|2fa")
        self._login_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self._login_input.setToolTip(
            "Dán chuỗi user|pass|2fa (2fa là khóa base32 hoặc mã 6 số, có thể bỏ trống) rồi bấm Đăng nhập."
        )
        self._login_input.returnPressed.connect(self._start_login)
        toolbar_row.addWidget(self._login_input, 2)

        self._login_button = QPushButton("Đăng nhập")
        self._login_button.setIcon(icon("key", COLORS["text_primary"], 13))
        self._login_button.setIconSize(QSize(13, 13))
        self._login_button.clicked.connect(self._start_login)
        toolbar_row.addWidget(self._login_button)

        layout.addLayout(toolbar_row)

        self._login_status = QLabel("")
        self._login_status.setObjectName("status-banner")
        self._login_status.setWordWrap(True)
        self._login_status.setVisible(False)
        layout.addWidget(self._login_status)

        # ------------------------------------------------------------------
        # Accounts Data Table (8 columns; col 7 hidden internal ID)
        # ------------------------------------------------------------------
        self._table = QTableWidget()
        self._table.setColumnCount(8)
        self._table.setHorizontalHeaderLabels([
            "UID", "Tên hiển thị", "Email", "Trạng thái", "Proxy", "Kích hoạt", "Nhật ký", "ID"
        ])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.setColumnHidden(7, True)

        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)  # UID
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)  # Tên hiển thị
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)  # Email
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)  # Trạng thái
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)  # Proxy
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)  # Kích hoạt
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)      # Nhật ký

        self._table.setColumnWidth(0, 115)
        self._table.setColumnWidth(1, 120)
        self._table.setColumnWidth(2, 135)
        self._table.setColumnWidth(3, 108)
        self._table.setColumnWidth(4, 130)
        self._table.setColumnWidth(5, 86)
        layout.addWidget(self._table, 1)

        # ------------------------------------------------------------------
        # Bottom Actions Bar
        # ------------------------------------------------------------------
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self._count_label = QLabel("0 / 0")
        self._count_label.setObjectName("muted")
        actions.addWidget(self._count_label)
        actions.addStretch()

        self._proxy_combo = QComboBox()
        self._proxy_combo.setMinimumWidth(120)
        actions.addWidget(self._proxy_combo)

        self._assign_proxy_button = QPushButton("Gắn proxy")
        self._assign_proxy_button.setIcon(icon("link", COLORS["text_secondary"], 13))
        self._assign_proxy_button.setIconSize(QSize(13, 13))
        self._assign_proxy_button.clicked.connect(self._assign_proxy)
        actions.addWidget(self._assign_proxy_button)

        self._login_selected_button = QPushButton("Đăng nhập")
        self._login_selected_button.setIcon(icon("key", COLORS["text_secondary"], 13))
        self._login_selected_button.setIconSize(QSize(13, 13))
        self._login_selected_button.setToolTip(
            "Tự động điền tài khoản, mật khẩu, mã 2FA đã lưu để đăng nhập vào Profile Chrome của nick đang chọn."
        )
        self._login_selected_button.clicked.connect(self._login_selected_account)
        actions.addWidget(self._login_selected_button)

        self._open_browser_button = QPushButton("Mở Profile")
        self._open_browser_button.setIcon(icon("folder_open", COLORS["text_secondary"], 13))
        self._open_browser_button.setIconSize(QSize(13, 13))
        self._open_browser_button.setToolTip(
            "Mở trình duyệt Chrome của nick này để đăng nhập thủ công 1 lần và lưu phiên vĩnh viễn"
        )
        self._open_browser_button.clicked.connect(self._open_browser_for_selected)
        actions.addWidget(self._open_browser_button)

        self._delete_button = QPushButton("Xóa")
        self._delete_button.setObjectName("danger")
        self._delete_button.setIcon(icon("trash", COLORS["danger"], 13))
        self._delete_button.setIconSize(QSize(13, 13))
        self._delete_button.setToolTip("Xóa các tài khoản đã chọn")
        self._delete_button.clicked.connect(self._delete_selected)
        actions.addWidget(self._delete_button)

        layout.addLayout(actions)

    # ------------------------------------------------------------------
    # Data loading & rendering
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Reload accounts from SQLite and update KPIs + table."""
        conn = self._db.connect()
        try:
            rows = conn.execute(
                """SELECT a.id, a.external_id, a.username, a.email, a.status,
                          a.secret_ref, a.proxy_id,
                          COALESCE(p.label, '') AS proxy_label
                   FROM managed_accounts a
                   LEFT JOIN proxies p ON a.proxy_id = p.id AND a.owner_user_id = p.owner_user_id
                   WHERE a.owner_user_id = ?
                   ORDER BY a.created_at""",
                (self._owner,),
            ).fetchall()
        finally:
            conn.close()

        self._account_cache = [dict(r) for r in rows]

        # Update KPI tiles from full cache
        total_count = len(self._account_cache)
        live_count = sum(1 for r in self._account_cache if r["status"] == "live")
        pending_count = sum(1 for r in self._account_cache if r["status"] in ("imported", "unchecked"))
        error_count = sum(1 for r in self._account_cache if r["status"] in ("die", "quota_suspended"))

        self._tile_total.set_value(total_count)
        self._tile_live.set_value(live_count)
        self._tile_pending.set_value(pending_count)
        self._tile_error.set_value(error_count)

        max_accts = self._entitlements.get("max_accounts", 0)
        over_quota = total_count >= max_accts
        self._import_button.setEnabled(not over_quota)
        if over_quota:
            self._import_button.setToolTip(f"Đã đạt giới hạn {max_accts} tài khoản của gói cước")
        else:
            self._import_button.setToolTip("")

        self._render_filtered_rows()
        self._refresh_proxy_combo()

    def _render_filtered_rows(self) -> None:
        keyword = self._search_input.text().strip().lower() if hasattr(self, "_search_input") else ""
        status_filter = (
            str(self._status_filter_combo.currentData() or "")
            if hasattr(self, "_status_filter_combo")
            else ""
        )

        visible_rows: list[dict[str, Any]] = []
        for r in self._account_cache:
            if status_filter and r["status"] != status_filter:
                continue
            if keyword:
                hay = f"{r['external_id']} {r['username'] or ''} {r['email'] or ''} {r['proxy_label']}".lower()
                if keyword not in hay:
                    continue
            visible_rows.append(r)

        m_font = mono_font(9)
        self._table.setRowCount(len(visible_rows))
        for idx, r in enumerate(visible_rows):
            status = r["status"]
            is_active = status not in ("quota_suspended", "die")

            # Col 0: UID (monospace)
            uid_item = QTableWidgetItem(r["external_id"])
            uid_item.setFont(m_font)
            uid_item.setForeground(QColor(COLORS["text_primary"]))
            self._table.setItem(idx, 0, uid_item)

            # Col 1: Username
            user_item = QTableWidgetItem(r["username"] or "—")
            user_item.setForeground(
                QColor(COLORS["text_primary"] if r["username"] else COLORS["text_muted"])
            )
            self._table.setItem(idx, 1, user_item)

            # Col 2: Email
            email_item = QTableWidgetItem(r["email"] or "")
            email_item.setForeground(QColor(COLORS["text_secondary"]))
            self._table.setItem(idx, 2, email_item)

            # Col 3: Status with vector dot
            dot_color = _STATUS_DOT_COLORS.get(status, COLORS["text_muted"])
            txt_color = _STATUS_TEXT_COLORS.get(status, COLORS["text_primary"])
            status_item = QTableWidgetItem(status_dot_icon(dot_color, 10), _STATUS_LABELS.get(status, status))
            status_item.setForeground(QColor(txt_color))
            self._table.setItem(idx, 3, status_item)

            # Col 4: Proxy (monospace)
            proxy_lbl = r["proxy_label"] or "—"
            proxy_item = QTableWidgetItem(proxy_lbl)
            proxy_item.setFont(m_font)
            proxy_item.setForeground(
                QColor(COLORS["text_secondary"] if r["proxy_label"] else COLORS["text_muted"])
            )
            self._table.setItem(idx, 4, proxy_item)

            # Col 5: Active indicator
            act_item = QTableWidgetItem(
                icon("check" if is_active else "pause", COLORS["success"] if is_active else COLORS["warning"], 13),
                "Bật" if is_active else "Tạm tắt",
            )
            act_item.setForeground(QColor(COLORS["success"] if is_active else COLORS["warning"]))
            self._table.setItem(idx, 5, act_item)

            # Col 6: Per-account inline log
            log_short, log_tip, log_level = self._account_logs.get(r["id"], ("", "", "info"))
            log_item = QTableWidgetItem(log_short)
            log_item.setFont(m_font)
            if log_short:
                log_item.setIcon(status_dot_icon(_LOG_DOT_COLORS.get(log_level, COLORS["info"]), 8))
            log_item.setForeground(_LOG_COLORS.get(log_level, QColor(COLORS["text_secondary"])))
            if log_tip:
                log_item.setToolTip(log_tip)
            self._table.setItem(idx, 6, log_item)

            # Col 7: Hidden ID
            id_item = QTableWidgetItem(r["id"])
            self._table.setItem(idx, 7, id_item)

        total_count = len(self._account_cache)
        max_accts = self._entitlements.get("max_accounts", 0)
        if len(visible_rows) == total_count:
            self._count_label.setText(f"{total_count} nick · Gói {max_accts}")
        else:
            self._count_label.setText(f"{len(visible_rows)} / {total_count} nick")

    def _refresh_proxy_combo(self) -> None:
        self._proxy_combo.clear()
        self._proxy_combo.addItem("— Không gắn proxy —", None)
        if self._proxies_tab:
            for proxy in self._proxies_tab.get_proxy_list():
                self._proxy_combo.addItem(proxy["label"], proxy["id"])

    def update_entitlements(self, entitlements: dict[str, Any]) -> None:
        """Called when license_updated fires to apply new quota."""
        old_max = self._entitlements.get("max_accounts", 0)
        self._entitlements = entitlements
        new_max = entitlements.get("max_accounts", 0)
        self.refresh()

        if new_max < old_max:
            self._check_quota_enforcement()

    def _check_quota_enforcement(self) -> None:
        """Show quota dialog if current account count exceeds max_accounts."""
        max_accts = self._entitlements.get("max_accounts", 0)
        conn = self._db.connect()
        try:
            count = conn.execute(
                "SELECT COUNT(*) FROM managed_accounts WHERE owner_user_id = ?",
                (self._owner,),
            ).fetchone()[0]
        finally:
            conn.close()

        if count > max_accts:
            dialog = QuotaEnforcementDialog(
                self._owner, max_accts, parent=self, db=self._db,
            )
            dialog.enforcement_completed.connect(self.refresh)
            dialog.exec()

    # ------------------------------------------------------------------
    # Import / Export
    # ------------------------------------------------------------------

    def _open_import(self) -> None:
        max_accts = self._entitlements.get("max_accounts", 0)
        dialog = ImportDialog(self._owner, max_accts, parent=self)
        dialog.import_completed.connect(lambda _: self.refresh())
        dialog.exec()

    def _open_export(self) -> None:
        selected_ids = self._get_selected_ids()
        dialog = ExportDialog(
            self._owner,
            account_ids=selected_ids if selected_ids else None,
            parent=self,
        )
        dialog.exec()

    # ------------------------------------------------------------------
    # Proxy assignment
    # ------------------------------------------------------------------

    def _assign_proxy(self) -> None:
        selected_ids = self._get_selected_ids()
        if not selected_ids:
            self._set_account_log(None, "Hãy chọn ít nhất 1 tài khoản cần gắn proxy.", "warning")
            return

        proxy_id = self._proxy_combo.currentData()
        proxy_label = self._proxy_combo.currentText()

        try:
            with self._db.transaction(self._owner) as txn:
                for account_id in selected_ids:
                    txn.execute(
                        """UPDATE managed_accounts SET proxy_id = :proxy_id,
                              updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                           WHERE id = :id AND owner_user_id = :owner_user_id""",
                        {
                            "proxy_id": proxy_id,
                            "id": account_id,
                            "owner_user_id": self._owner,
                        },
                    )
        except Exception as e:
            self._set_account_log(selected_ids[0], f"Không thể gắn proxy: {e}", "error")
            return

        msg = "Đã bỏ gắn proxy." if proxy_id is None else f"Đã gắn proxy {proxy_label}."
        for account_id in selected_ids:
            self._set_account_log(account_id, msg, "success")
        self.refresh()
        self._set_account_log(None, f"{msg} ({len(selected_ids)} nick)", "success")

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def _delete_selected(self) -> None:
        selected_ids = self._get_selected_ids()
        if not selected_ids:
            self._set_account_log(None, "Hãy chọn tài khoản cần xóa.", "warning")
            return

        confirm = QMessageBox.question(
            self, "Xác nhận xóa",
            f"Bạn có chắc muốn xóa {len(selected_ids)} tài khoản?\n"
            f"Tất cả bí mật (mật khẩu, 2FA, cookie…) sẽ bị xóa vĩnh viễn.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        refs: dict[str, str] = {}
        for acct in self._account_cache:
            if acct["id"] in selected_ids:
                refs[acct["id"]] = acct["secret_ref"]

        try:
            with self._db.transaction(self._owner) as txn:
                for account_id in selected_ids:
                    # Unlink historical jobs (and cancel any still queued) so FK on jobs.account_id does not block deletion
                    txn.execute(
                        """UPDATE jobs
                           SET account_id = NULL,
                               status = CASE WHEN status = 'queued' THEN 'stopped' ELSE status END,
                               finished_at = CASE
                                   WHEN status = 'queued' THEN strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                                   ELSE finished_at
                               END
                           WHERE account_id = :id AND owner_user_id = :owner_user_id""",
                        {"id": account_id, "owner_user_id": self._owner},
                    )
                    txn.execute(
                        """DELETE FROM managed_accounts
                           WHERE id = :id AND owner_user_id = :owner_user_id""",
                        {"id": account_id, "owner_user_id": self._owner},
                    )
        except Exception as e:
            self._set_account_log(selected_ids[0], f"Không thể xóa tài khoản: {e}", "error")
            return

        manager = BrowserManager.get_instance()
        for account_id, secret_ref in refs.items():
            self._account_logs.pop(account_id, None)
            try:
                manager.close_session(_login_job_id(account_id))
            except Exception:
                pass
            try:
                _delete_account_secrets(self._owner, secret_ref)
            except Exception:
                pass

        self.refresh()
        self._set_account_log(None, f"Đã xóa {len(selected_ids)} tài khoản.", "success")

    # ------------------------------------------------------------------
    # Quick login (CDP) & Per-account inline logging
    # ------------------------------------------------------------------

    def _set_account_log(self, account_id: str | None, message: str, level: str = "info") -> None:
        """Write status/log directly into the account's row and the inline status banner."""
        clean_msg = (message or "").strip()
        first_line = clean_msg.splitlines()[0] if clean_msg else ""
        now_str = datetime.now().strftime("%H:%M:%S")
        short_text = f"[{now_str}] {first_line}"
        full_tooltip = f"[{now_str}] {clean_msg}"
        color = _LOG_COLORS.get(level, QColor(COLORS["text_secondary"]))

        self._login_status.setStyleSheet(f"color: {color.name()}; font-size: 12px;")
        self._login_status.setText(short_text)
        self._login_status.setVisible(bool(first_line))

        if not account_id:
            return

        self._account_logs[account_id] = (short_text, full_tooltip, level)
        for row_idx in range(self._table.rowCount()):
            id_item = self._table.item(row_idx, 7)
            if id_item and id_item.text() == account_id:
                log_item = self._table.item(row_idx, 6)
                if log_item is None:
                    log_item = QTableWidgetItem()
                    self._table.setItem(row_idx, 6, log_item)
                log_item.setFont(mono_font(9))
                log_item.setIcon(status_dot_icon(_LOG_DOT_COLORS.get(level, COLORS["info"]), 8))
                log_item.setText(short_text)
                log_item.setForeground(color)
                log_item.setToolTip(full_tooltip)
                break

    def _start_login(self) -> None:
        if self._login_worker is not None and self._login_worker.isRunning():
            return
        try:
            creds = parse_login_line(self._login_input.text())
        except ValueError as exc:
            self._set_account_log(None, str(exc), "warning")
            return

        account_id = self._find_account_id(creds.username)
        if account_id is None:
            profile_key, proxy = f"login_{creds.username.lower()}", None
            self._set_account_log(
                None,
                f"@{creds.username}: chưa có trong bảng, đăng nhập bằng Profile riêng (không proxy)…",
                "info",
            )
        else:
            profile_key = account_id
            try:
                proxy = self._load_proxy(account_id)
            except ValueError as exc:
                self._set_account_log(account_id, f"Proxy không hợp lệ: {exc}", "error")
                return

        self._launch_login_worker(
            creds, profile_key, proxy, account_id=account_id, clear_input_on_finish=True
        )

    def _login_selected_account(self) -> None:
        """Sign in using stored credentials and proxy of the selected row in the table."""
        if self._login_worker is not None and self._login_worker.isRunning():
            return
        selected_ids = self._get_selected_ids()
        if not selected_ids:
            self._set_account_log(None, "Vui lòng chọn 1 tài khoản trong bảng để đăng nhập.", "warning")
            return

        account_id = selected_ids[0]
        acct = next((a for a in self._account_cache if a["id"] == account_id), None)
        if not acct:
            self._set_account_log(account_id, "Không tìm thấy thông tin tài khoản đã chọn.", "error")
            return

        secret_ref = str(acct.get("secret_ref") or "")
        password = get_secret(self._owner, "account_secret", f"{secret_ref}:password") or ""
        two_fa = get_secret(self._owner, "account_secret", f"{secret_ref}:2fa") or ""
        login_user = str(
            acct.get("username") or acct.get("email") or acct.get("external_id") or ""
        ).strip().lstrip("@")

        if not login_user or not password:
            self._set_account_log(
                account_id,
                "Thiếu mật khẩu lưu trong Credential Manager. Hãy dùng thanh Đăng nhập nhanh hoặc Mở Profile.",
                "warning",
            )
            return

        try:
            proxy = self._load_proxy(account_id)
        except ValueError as exc:
            self._set_account_log(account_id, f"Proxy không hợp lệ: {exc}", "error")
            return

        creds = LoginCredentials(username=login_user, password=password, two_fa=two_fa)
        self._launch_login_worker(
            creds, account_id, proxy, account_id=account_id, clear_input_on_finish=False
        )

    def _launch_login_worker(
        self,
        creds: LoginCredentials,
        profile_key: str,
        proxy: ProxySettings | None,
        *,
        account_id: str | None,
        clear_input_on_finish: bool,
    ) -> None:
        self._login_button.setEnabled(False)
        self._login_selected_button.setEnabled(False)
        self._login_input.setEnabled(False)
        via = f" qua proxy {proxy.server_arg}" if proxy else ""
        self._set_account_log(account_id, f"@{creds.username}: đang bắt đầu{via}…", "info")

        worker = _LoginWorker(creds, profile_key, proxy)
        worker.status.connect(
            lambda msg, aid=account_id, u=creds.username: self._set_account_log(
                aid, msg if aid else f"@{u}: {msg}", "info"
            )
        )
        worker.finished_with_result.connect(
            lambda outcome, msg, aid=account_id, u=creds.username, clr=clear_input_on_finish: self._finish_login(
                aid, u, outcome, msg, clear_input=clr
            )
        )
        self._login_worker = worker
        worker.start()

    def _find_account_id(self, username: str) -> str | None:
        needle = username.strip().lstrip("@").lower()
        conn = self._db.connect()
        try:
            row = conn.execute(
                """SELECT id FROM managed_accounts
                   WHERE owner_user_id = ?
                     AND (lower(external_id) = ? OR lower(ltrim(COALESCE(username, ''), '@')) = ?
                          OR lower(COALESCE(email, '')) = ?)
                   ORDER BY created_at LIMIT 1""",
                (self._owner, needle, needle, needle),
            ).fetchone()
        finally:
            conn.close()
        return str(row["id"]) if row else None

    def _load_proxy(self, account_id: str) -> ProxySettings | None:
        conn = self._db.connect()
        try:
            row = conn.execute(
                """SELECT p.scheme, p.host, p.port, p.secret_ref
                   FROM managed_accounts a
                   JOIN proxies p ON a.proxy_id = p.id AND a.owner_user_id = p.owner_user_id
                   WHERE a.id = ? AND a.owner_user_id = ?""",
                (account_id, self._owner),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            return None
        username = password = ""
        if row["secret_ref"]:
            cred = get_secret(self._owner, "proxy_secret", row["secret_ref"]) or ""
            username, _, password = cred.partition(":")
        return ProxySettings(
            scheme=str(row["scheme"]).lower(),
            host=str(row["host"]),
            port=int(row["port"]),
            username=username,
            password=password,
        )

    def _finish_login(
        self,
        account_id: str | None,
        username: str,
        outcome: str,
        message: str,
        *,
        clear_input: bool = True,
    ) -> None:
        self._login_button.setEnabled(True)
        self._login_selected_button.setEnabled(True)
        self._login_input.setEnabled(True)

        display_msg = message if account_id else f"@{username}: {message}"
        if outcome == LoginOutcome.SUCCESS.value:
            if clear_input:
                self._login_input.clear()
            self._set_account_log(account_id, display_msg, "success")
        elif outcome == LoginOutcome.NEEDS_USER.value:
            if clear_input:
                self._login_input.clear()
            self._set_account_log(account_id, display_msg, "warning")
        else:
            self._set_account_log(account_id, display_msg, "error")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_selected_ids(self) -> list[str]:
        selected_rows = sorted(set(idx.row() for idx in self._table.selectedIndexes()))
        ids: list[str] = []
        for row_idx in selected_rows:
            id_item = self._table.item(row_idx, 7)
            if id_item:
                ids.append(id_item.text())
        return ids

    def _open_tiktok_login(self) -> None:
        if not QDesktopServices.openUrl(QUrl("https://www.tiktok.com/login")):
            self._set_account_log(
                None, "Không mở được https://www.tiktok.com/login trong trình duyệt mặc định.", "warning"
            )

    def _open_browser_for_selected(self) -> None:
        selected_ids = self._get_selected_ids()
        if not selected_ids:
            self._set_account_log(None, "Vui lòng chọn 1 tài khoản trong bảng để mở trình duyệt.", "warning")
            return

        account_id = selected_ids[0]
        manager = BrowserManager.get_instance()
        login_session = manager.get_session(_login_job_id(account_id))
        if login_session is not None and login_session.is_alive:
            login_session.set_visible(True)
            self._set_account_log(
                account_id, "Đã hiện lại cửa sổ Chrome đang mở sẵn cho nick này.", "info"
            )
            return

        try:
            proxy = self._load_proxy(account_id)
            manager.open_manual_profile(account_id, proxy_url=proxy.server_arg if proxy else None)
            extra = " (Chrome sẽ tự hỏi mật khẩu proxy nếu cần)" if proxy and proxy.has_auth else ""
            self._set_account_log(
                account_id,
                f"Đã mở Profile Chrome — đăng nhập xong phiên sẽ tự lưu vĩnh viễn{extra}.",
                "success",
            )
        except Exception as e:
            self._set_account_log(account_id, f"Lỗi mở trình duyệt: {e}", "error")
