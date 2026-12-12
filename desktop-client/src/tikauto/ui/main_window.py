from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from PyQt6.QtCore import QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtGui import QCloseEvent

from tikauto.core.licensing.manager import LicensingManager
from tikauto.core.workers.engine import WorkerEngine
from tikauto.infrastructure.api_client import ApiClient, ApiClientError
from tikauto.ui.tabs.accounts_tab import AccountsTab
from tikauto.ui.tabs.collected_tab import CollectedTab
from tikauto.ui.tabs.proxies_tab import ProxiesTab
from tikauto.ui.tabs.tasks_tab import TasksTab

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
        except ApiClientError as exc:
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
        self.setWindowTitle("AIO-TikAuto · Desktop")
        self.setMinimumSize(920, 640)
        self.resize(1120, 760)
        self._accounts_tab: AccountsTab | None = None
        self._proxies_tab: ProxiesTab | None = None
        self._tasks_tab: TasksTab | None = None
        self._collected_tab: CollectedTab | None = None
        self._tabs: QTabWidget | None = None
        self._worker_engine: WorkerEngine | None = None
        self._build_ui()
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
        self.setStyleSheet("""
            QMainWindow { background: #f3f5fb; }
            QLabel { color: #1d2640; font-size: 14px; }
            QLabel#brand { color: #5145ce; font-size: 15px; font-weight: 700; }
            QLabel#account { color: #59657d; }
            QLabel#title { font-size: 21px; font-weight: 700; color: #1d2640; }
            QLabel#metric-value { font-size: 15px; font-weight: 650; color: #1d2640; }
            QLabel#metric-caption, QLabel#muted { color: #66718a; }
            QFrame#header, QFrame#license-card, QFrame#content-card {
                background: white; border: 1px solid #e2e6ef; border-radius: 12px;
            }
            QPushButton { min-height: 36px; padding: 0 14px; border-radius: 7px;
                          border: 1px solid #d8deea; background: white; color: #33405a; font-size: 13px; }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#logout { color: #a52a43; border-color: #f0d2d9; background: white; }
            QPushButton#logout:hover { background: #fdf0f3; }
            QTabWidget::pane { border: 0; background: transparent; }
            QTabWidget > QTabBar { background: #e2e6f0; }
            QTabBar { background: #e2e6f0; border-radius: 8px; }
            QTabBar::tab { min-height: 38px; padding: 0 20px; color: #495057; background: #e2e6f0;
                           font-size: 13px; font-weight: 600; border: none; margin: 2px 2px 0 2px;
                           border-top-left-radius: 6px; border-top-right-radius: 6px; }
            QTabBar::tab:hover:!selected { background: #d3d9e8; color: #1d2640; }
            QTabBar::tab:selected { color: #5145ce; background: white; font-weight: 700;
                                    border-bottom: 3px solid #5145ce; }
            QStatusBar { color: #58647a; background: white; border-top: 1px solid #e2e6ef; }
        """)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 18, 22, 12)
        layout.setSpacing(15)

        header = QFrame()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(18, 12, 15, 12)
        brand_layout = QVBoxLayout()
        brand = QLabel("AIO-TIKAUTO")
        brand.setObjectName("brand")
        account = QLabel(f"{self._user.get('username', 'Tài khoản')}  ·  {self._user.get('email', '')}")
        account.setObjectName("account")
        brand_layout.addWidget(brand)
        brand_layout.addWidget(account)
        header_layout.addLayout(brand_layout)
        header_layout.addStretch(1)
        self.logout_button = QPushButton("Đăng xuất")
        self.logout_button.setObjectName("logout")
        self.logout_button.clicked.connect(self._logout)
        header_layout.addWidget(self.logout_button)
        layout.addWidget(header)

        license_card = QFrame()
        license_card.setObjectName("license-card")
        metrics = QHBoxLayout(license_card)
        metrics.setContentsMargins(18, 14, 18, 14)
        metrics.setSpacing(16)
        self.plan_label = self._metric(metrics, "GÓI CƯỚC", "—")
        self.expiry_label = self._metric(metrics, "NGÀY HẾT HẠN", "—")
        self.quota_label = self._metric(metrics, "QUOTA", "—")
        self.lease_label = self._metric(metrics, "THỜI GIAN PHIÊN", "Đang xác nhận")
        layout.addWidget(license_card)

        tabs = QTabWidget()
        tabs.setDocumentMode(False)
        self._tabs = tabs

        # --- Real tabs ---
        owner = self._client.owner_user_id or ""
        max_workers = int(self._entitlements.get("max_workers", 1))
        self._worker_engine = WorkerEngine(owner_user_id=owner, max_workers=max_workers)

        self._proxies_tab = ProxiesTab(owner)
        self._accounts_tab = AccountsTab(owner, self._entitlements, proxies_tab=self._proxies_tab)
        self._tasks_tab = TasksTab(self._worker_engine, owner, entitlements=self._entitlements, parent=self)
        self._collected_tab = CollectedTab(owner, parent=self)

        tabs.addTab(self._accounts_tab, "Quản lý Tài khoản")
        tabs.addTab(self._proxies_tab, "Quản lý Proxy")
        tabs.addTab(self._tasks_tab, "Tác vụ & Chiến dịch")
        tabs.addTab(self._collected_tab, "Dữ liệu Thu thập")
        tabs.currentChanged.connect(self._on_tab_changed)

        layout.addWidget(tabs, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Đang kết nối kiểm tra bản quyền…")

    @staticmethod
    def _metric(layout: QHBoxLayout, caption: str, value: str) -> QLabel:
        column = QVBoxLayout()
        label = QLabel(value)
        label.setObjectName("metric-value")
        sublabel = QLabel(caption)
        sublabel.setObjectName("metric-caption")
        column.addWidget(sublabel)
        column.addWidget(label)
        layout.addLayout(column, 1)
        return label

    def _on_tab_changed(self, index: int) -> None:
        if self._tabs is not None and self._collected_tab is not None:
            if self._tabs.widget(index) is self._collected_tab:
                self._collected_tab.refresh()

    def _update_license(self, entitlements: dict[str, Any]) -> None:
        self._entitlements = entitlements
        expiry = _parse_datetime(entitlements.get("subscription_expires_at"))
        self.plan_label.setText(str(entitlements.get("plan_code", "—")))
        self.expiry_label.setText(expiry.astimezone().strftime("%d/%m/%Y %H:%M") if expiry else "—")
        self.quota_label.setText(
            f"{entitlements.get('max_accounts', 0)} tài khoản · {entitlements.get('max_workers', 0)} luồng"
        )
        self.statusBar().showMessage("Bản quyền đang hoạt động")
        # Notify accounts tab of potential quota change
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
