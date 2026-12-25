from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from PyQt6.QtCore import QSize, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from tikauto.core.licensing.manager import LicensingManager
from tikauto.core.workers.engine import WorkerEngine
from tikauto.infrastructure.api_client import ApiClient, ApiClientError
from tikauto.ui.icons import icon, make_brand_pixmap, status_dot_icon
from tikauto.ui.tabs.accounts_tab import AccountsTab
from tikauto.ui.tabs.collected_tab import CollectedTab
from tikauto.ui.tabs.proxies_tab import ProxiesTab
from tikauto.ui.tabs.tasks_tab import TasksTab
from tikauto.ui.theme import COLORS
from tikauto.ui.widgets import CommandItem, CommandPaletteDialog, ToastBanner

_REVOCATION_MESSAGES = {
    "ACCOUNT_LOCKED": "Tài khoản đã bị khóa từ xa.",
    "SUBSCRIPTION_EXPIRED": "Gói thuê bao đã hết hạn.",
    "SUBSCRIPTION_INACTIVE": "Tài khoản không còn gói thuê bao hoạt động.",
    "DEVICE_REVOKED": "Thiết bị này đã bị quản trị viên thu hồi.",
    "SESSION_REVOKED": "Phiên đăng nhập đã bị thu hồi.",
    "LICENSE_LEASE_EXPIRED": "Không thể xác nhận quyền sử dụng. Thời hạn phiên đã hết.",
    "INVALID_LICENSE_RESPONSE": "Máy chủ trả về thông tin bản quyền không hợp lệ.",
}


class _LogoutWorker(QThread):
    finished_with_result = pyqtSignal(str)

    def __init__(self, client: ApiClient) -> None:
        super().__init__()
        self.client = client

    def run(self) -> None:
        message = ""
        try:
            self.client.logout()
        except ApiClientError:
            message = "Đã xóa phiên cục bộ. Máy chủ hiện chưa xác nhận đăng xuất."
        except Exception:
            self.client.clear_local_session()
            message = "Đã xóa phiên cục bộ. Máy chủ hiện chưa xác nhận đăng xuất."
        self.finished_with_result.emit(message)


class MainWindow(QMainWindow):
    return_to_login = pyqtSignal(str)

    def __init__(
        self,
        client: ApiClient,
        license_manager: LicensingManager,
        user: dict[str, Any],
        entitlements: dict[str, Any],
    ) -> None:
        super().__init__()
        self._client = client
        self._license_manager = license_manager
        self._user = user
        self._entitlements = entitlements
        self._logout_worker: _LogoutWorker | None = None
        self._revoked = False

        self.setWindowTitle("AIO-TikAuto")
        self.setMinimumSize(940, 640)
        self.resize(1240, 790)

        self._accounts_tab: AccountsTab | None = None
        self._proxies_tab: ProxiesTab | None = None
        self._tasks_tab: TasksTab | None = None
        self._collected_tab: CollectedTab | None = None
        self._stack: QStackedWidget | None = None
        self._nav_group: QButtonGroup | None = None
        self._nav_buttons: list[QPushButton] = []
        self._nav_titles: list[str] = [
            "Tài khoản",
            "Proxy",
            "Tác vụ & Chiến dịch",
            "Dữ liệu Thu thập",
        ]
        self._worker_engine: WorkerEngine | None = None
        self._toast: ToastBanner | None = None

        self._build_ui()
        self._register_shortcuts()

        self._license_manager.license_updated.connect(self._update_license)
        self._license_manager.license_revoked.connect(self._on_license_revoked)
        self._license_manager.heartbeat_failed.connect(self._on_heartbeat_failed)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._update_lease)
        self._timer.start()

        self._update_license(entitlements)
        self._update_lease()

    def _build_ui(self) -> None:
        root = QWidget()
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ------------------------------------------------------------------
        # LEFT SIDEBAR (Linear + Raycast shell)
        # ------------------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(228)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(12, 14, 12, 12)
        sb_layout.setSpacing(10)

        # Brand Header
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 4, 2)
        brand_row.setSpacing(10)

        brand_icon = QLabel()
        brand_icon.setPixmap(make_brand_pixmap(28))
        brand_icon.setFixedSize(28, 28)
        brand_row.addWidget(brand_icon)

        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(0)
        app_lbl = QLabel("AIO-TikAuto")
        app_lbl.setObjectName("brand-title")
        self.plan_label = QLabel("—")
        self.plan_label.setObjectName("plan-badge")
        brand_text.addWidget(app_lbl)
        brand_text.addWidget(self.plan_label)
        brand_row.addLayout(brand_text, 1)
        sb_layout.addLayout(brand_row)

        # Command Palette Trigger (Raycast Ctrl+K)
        cmd_btn = QPushButton()
        cmd_btn.setObjectName("cmd-trigger")
        cmd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cmd_btn.setToolTip("Mở bảng lệnh nhanh (Ctrl+K)")
        cmd_btn.clicked.connect(self._open_command_palette)
        cmd_inner = QHBoxLayout(cmd_btn)
        cmd_inner.setContentsMargins(9, 0, 7, 0)
        cmd_inner.setSpacing(7)

        cmd_search_ico = QLabel()
        cmd_search_ico.setPixmap(icon("search", COLORS["text_muted"], 13).pixmap(13, 13))
        cmd_search_ico.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        cmd_lbl = QLabel("Tìm kiếm…")
        cmd_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px;")
        cmd_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        cmd_kbd = QLabel("Ctrl+K")
        cmd_kbd.setObjectName("kbd-hint")
        cmd_kbd.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        cmd_inner.addWidget(cmd_search_ico)
        cmd_inner.addWidget(cmd_lbl, 1)
        cmd_inner.addWidget(cmd_kbd)
        sb_layout.addWidget(cmd_btn)

        sb_layout.addSpacing(4)

        # Navigation Group: WORKSPACE
        ws_hdr = QLabel("WORKSPACE")
        ws_hdr.setObjectName("section-label")
        ws_hdr.setContentsMargins(6, 2, 0, 2)
        sb_layout.addWidget(ws_hdr)

        nav_specs = [
            ("Tài khoản", "users", "Ctrl+1"),
            ("Proxy", "globe", "Ctrl+2"),
            ("Tác vụ && Chiến dịch", "zap", "Ctrl+3"),
            ("Dữ liệu Thu thập", "database", "Ctrl+4"),
        ]
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons.clear()

        for idx, (label_text, icon_name, shortcut_hint) in enumerate(nav_specs):
            btn = QPushButton(f"  {label_text}")
            btn.setObjectName("nav-item")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIcon(icon(icon_name, COLORS["text_secondary"], 15))
            btn.setIconSize(QSize(15, 15))
            btn.setToolTip(f"{label_text} ({shortcut_hint})")
            self._nav_group.addButton(btn, idx)
            self._nav_buttons.append(btn)
            sb_layout.addWidget(btn)

        self._nav_buttons[0].setChecked(True)
        self._nav_group.idClicked.connect(self._switch_page)

        sb_layout.addStretch(1)

        # Compact License & Quota section in sidebar
        div1 = QFrame()
        div1.setObjectName("sidebar-divider")
        sb_layout.addWidget(div1)

        lic_hdr = QLabel("BẢN QUYỀN")
        lic_hdr.setObjectName("section-label")
        lic_hdr.setContentsMargins(4, 4, 0, 2)
        sb_layout.addWidget(lic_hdr)

        lic_box = QWidget()
        lic_layout = QVBoxLayout(lic_box)
        lic_layout.setContentsMargins(4, 0, 4, 4)
        lic_layout.setSpacing(6)

        self.quota_label = self._sidebar_meta_row(lic_layout, "Quota", "—", mono=False)
        self.expiry_label = self._sidebar_meta_row(lic_layout, "Hết hạn", "—", mono=False)
        self.lease_label = self._sidebar_meta_row(lic_layout, "Phiên", "Đang xác nhận", mono=True)
        sb_layout.addWidget(lic_box)

        div2 = QFrame()
        div2.setObjectName("sidebar-divider")
        sb_layout.addWidget(div2)

        # Bottom Account Footer + Logout
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(2, 4, 2, 0)
        footer_row.setSpacing(8)

        username = str(self._user.get("username") or "User")
        email = str(self._user.get("email") or "")
        initial = username[0].upper() if username else "U"

        avatar = QLabel(initial)
        avatar.setObjectName("avatar-circle")
        avatar.setFixedSize(28, 28)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer_row.addWidget(avatar)

        user_col = QVBoxLayout()
        user_col.setContentsMargins(0, 0, 0, 0)
        user_col.setSpacing(0)
        u_lbl = QLabel(username)
        u_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {COLORS['text_primary']};")
        display_email = email or "Desktop Session"
        e_lbl = QLabel()
        e_lbl.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")
        e_lbl.setText(
            e_lbl.fontMetrics().elidedText(display_email, Qt.TextElideMode.ElideRight, 134)
        )
        e_lbl.setToolTip(email)
        user_col.addWidget(u_lbl)
        user_col.addWidget(e_lbl)
        footer_row.addLayout(user_col, 1)

        self.logout_button = QPushButton()
        self.logout_button.setObjectName("icon-btn")
        self.logout_button.setIcon(icon("logout", COLORS["text_secondary"], 15))
        self.logout_button.setIconSize(QSize(15, 15))
        self.logout_button.setToolTip("Đăng xuất tài khoản")
        self.logout_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.logout_button.clicked.connect(self._logout)
        footer_row.addWidget(self.logout_button)

        sb_layout.addLayout(footer_row)
        shell.addWidget(sidebar)

        # ------------------------------------------------------------------
        # RIGHT WORKSPACE PANE
        # ------------------------------------------------------------------
        workspace = QWidget()
        workspace.setObjectName("workspace")
        ws_layout = QVBoxLayout(workspace)
        ws_layout.setContentsMargins(0, 0, 0, 0)
        ws_layout.setSpacing(0)

        # Slim Top Breadcrumb Bar
        topbar = QFrame()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(42)
        tb_layout = QHBoxLayout(topbar)
        tb_layout.setContentsMargins(24, 0, 24, 0)
        tb_layout.setSpacing(6)

        bc_root = QLabel("Workspace")
        bc_root.setObjectName("breadcrumb-root")
        bc_sep = QLabel("/")
        bc_sep.setObjectName("breadcrumb-sep")
        self._breadcrumb_label = QLabel("Tài khoản")
        self._breadcrumb_label.setObjectName("breadcrumb-current")

        tb_layout.addWidget(bc_root)
        tb_layout.addWidget(bc_sep)
        tb_layout.addWidget(self._breadcrumb_label)
        tb_layout.addStretch(1)

        self._license_dot = QLabel()
        self._license_dot.setPixmap(status_dot_icon(COLORS["warning"], 8).pixmap(8, 8))
        self._license_dot.setFixedSize(10, 10)
        tb_layout.addWidget(self._license_dot)

        self._license_status_text = QLabel("Đang kiểm tra bản quyền…")
        self._license_status_text.setObjectName("muted")
        tb_layout.addWidget(self._license_status_text)

        ws_layout.addWidget(topbar)

        # Stacked Content Area
        owner = self._client.owner_user_id or ""
        max_workers = int(self._entitlements.get("max_workers", 1))
        self._worker_engine = WorkerEngine(owner_user_id=owner, max_workers=max_workers)

        self._proxies_tab = ProxiesTab(owner)
        self._accounts_tab = AccountsTab(owner, self._entitlements, proxies_tab=self._proxies_tab)
        self._tasks_tab = TasksTab(self._worker_engine, owner, entitlements=self._entitlements, parent=self)
        self._collected_tab = CollectedTab(owner, parent=self)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._accounts_tab)
        self._stack.addWidget(self._proxies_tab)
        self._stack.addWidget(self._tasks_tab)
        self._stack.addWidget(self._collected_tab)
        self._stack.currentChanged.connect(self._on_tab_changed)

        ws_layout.addWidget(self._stack, 1)
        shell.addWidget(workspace, 1)

        self.setCentralWidget(root)
        self.statusBar().setVisible(False)
        self._toast = ToastBanner(self)

    @staticmethod
    def _sidebar_meta_row(parent_layout: QVBoxLayout, key: str, value: str, *, mono: bool) -> QLabel:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        k_lbl = QLabel(key)
        k_lbl.setObjectName("sidebar-meta-key")
        v_lbl = QLabel(value)
        v_lbl.setObjectName("sidebar-meta-mono" if mono else "sidebar-meta-val")
        v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(k_lbl)
        row.addStretch(1)
        row.addWidget(v_lbl)
        parent_layout.addLayout(row)
        return v_lbl

    def _register_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(self._open_command_palette)
        for idx in range(4):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{idx + 1}"), self)
            shortcut.activated.connect(lambda i=idx: self._switch_page(i))

    def _switch_page(self, index: int) -> None:
        if self._stack is None or index < 0 or index >= self._stack.count():
            return
        self._stack.setCurrentIndex(index)
        if 0 <= index < len(self._nav_buttons):
            self._nav_buttons[index].setChecked(True)
        if 0 <= index < len(self._nav_titles):
            self._breadcrumb_label.setText(self._nav_titles[index])

    def _open_command_palette(self) -> None:
        commands = [
            CommandItem("nav-accounts", "Mở Quản lý Tài khoản", "Điều hướng", "users", lambda: self._switch_page(0), "Ctrl+1", "account nick uid"),
            CommandItem("nav-proxies", "Mở Quản lý Proxy", "Điều hướng", "globe", lambda: self._switch_page(1), "Ctrl+2", "proxy http socks5"),
            CommandItem("nav-tasks", "Mở Tác vụ & Chiến dịch", "Điều hướng", "zap", lambda: self._switch_page(2), "Ctrl+3", "task job worker log"),
            CommandItem("nav-collected", "Mở Dữ liệu Thu thập", "Điều hướng", "database", lambda: self._switch_page(3), "Ctrl+4", "crawl csv excel target"),
            CommandItem("act-import", "Nhập tài khoản hàng loạt", "Tài khoản", "plus", self._cmd_import_accounts, "", "import bulk"),
            CommandItem("act-launch", "Khởi tạo chiến dịch / tác vụ mới", "Tác vụ", "zap", self._cmd_launch_task, "", "run campaign warming crawl"),
            CommandItem("act-refresh", "Làm mới dữ liệu trang hiện tại", "Hệ thống", "refresh", self._cmd_refresh_current, "", "reload"),
            CommandItem("act-logout", "Đăng xuất phiên làm việc", "Hệ thống", "logout", self._logout, "", "signout exit"),
        ]
        dlg = CommandPaletteDialog(commands, parent=self)
        if dlg.exec():
            dlg.execute_selected()

    def _cmd_import_accounts(self) -> None:
        self._switch_page(0)
        if self._accounts_tab is not None:
            self._accounts_tab._open_import()

    def _cmd_launch_task(self) -> None:
        self._switch_page(2)
        if self._tasks_tab is not None:
            self._tasks_tab._open_launch_dialog()

    def _cmd_refresh_current(self) -> None:
        if self._stack is None:
            return
        widget = self._stack.currentWidget()
        if hasattr(widget, "refresh"):
            widget.refresh()
        if self._toast is not None:
            self._toast.show_message("Đã làm mới dữ liệu.", "info")

    def show_toast(self, message: str, level: str = "info") -> None:
        if self._toast is not None:
            self._toast.show_message(message, level)

    def _on_tab_changed(self, index: int) -> None:
        if self._stack is None:
            return
        current = self._stack.widget(index)
        if current is self._collected_tab and self._collected_tab is not None:
            self._collected_tab.refresh()
        elif current is self._accounts_tab and self._accounts_tab is not None:
            self._accounts_tab._refresh_proxy_combo()

    def _update_license(self, entitlements: dict[str, Any]) -> None:
        self._entitlements = entitlements
        expiry = _parse_datetime(entitlements.get("subscription_expires_at"))
        plan_code = str(entitlements.get("plan_code", "—"))
        self.plan_label.setText(f"Gói {plan_code}")
        self.expiry_label.setText(expiry.astimezone().strftime("%d/%m/%Y %H:%M") if expiry else "—")
        self.quota_label.setText(
            f"{entitlements.get('max_accounts', 0)} nick · {entitlements.get('max_workers', 0)} luồng"
        )
        self._license_dot.setPixmap(status_dot_icon(COLORS["success"], 8).pixmap(8, 8))
        self._license_status_text.setText("Bản quyền đang hoạt động")
        self.statusBar().showMessage("Bản quyền đang hoạt động")

        if self._accounts_tab is not None:
            self._accounts_tab.update_entitlements(entitlements)
        if self._tasks_tab is not None:
            self._tasks_tab.update_entitlements(entitlements)

    def _update_lease(self) -> None:
        remaining = self._license_manager.lease_remaining_seconds
        if remaining is None:
            self.lease_label.setText("Đang xác nhận")
            return
        if remaining <= 0:
            self.lease_label.setText("Hết hạn")
            self._license_manager.check_lease()
            return
        seconds = int(remaining + 0.999)
        self.lease_label.setText(f"{seconds // 60:02d}:{seconds % 60:02d}")

    def _on_heartbeat_failed(self, code: str) -> None:
        self._license_dot.setPixmap(status_dot_icon(COLORS["warning"], 8).pixmap(8, 8))
        self._license_status_text.setText("Mất kết nối máy chủ · đang chạy theo lease")
        self.statusBar().showMessage("Mất kết nối máy chủ · quyền chạy còn hiệu lực đến khi lease hết hạn")

    def _on_license_revoked(self, reason: str) -> None:
        if self._revoked:
            return
        self._revoked = True
        self._timer.stop()
        if self._worker_engine is not None:
            self._worker_engine.stop_all()
        self._set_actions_enabled(False)
        self.hide()
        message = _REVOCATION_MESSAGES.get(reason, "Quyền sử dụng đã bị thu hồi.")
        QMessageBox.warning(None, "Quyền sử dụng đã kết thúc", message)
        self._license_manager.stop(wait=False)
        self._client.close()
        self.return_to_login.emit(reason)
        self.close()

    def _set_actions_enabled(self, enabled: bool) -> None:
        self.centralWidget().setEnabled(enabled)

    def _logout(self) -> None:
        if self._logout_worker is not None and self._logout_worker.isRunning():
            return
        if self._worker_engine is not None:
            self._worker_engine.stop_all()
        self._set_actions_enabled(False)
        self._license_status_text.setText("Đang đăng xuất…")
        self.statusBar().showMessage("Đang đăng xuất…")
        self._license_manager.stop(wait=False)
        self._logout_worker = _LogoutWorker(self._client)
        self._logout_worker.finished_with_result.connect(self._finish_logout)
        self._logout_worker.start()

    def _finish_logout(self, warning: str) -> None:
        self._timer.stop()
        self._client.close()
        if warning:
            QMessageBox.information(self, "Đã đăng xuất", warning)
        self.return_to_login.emit("LOGOUT")
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._timer.stop()
        if self._worker_engine is not None:
            self._worker_engine.stop_all()
        self._license_manager.stop(wait=False)
        self._client.close()
        super().closeEvent(event)


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed
