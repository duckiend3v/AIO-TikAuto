from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QLockFile, QStandardPaths
from PyQt6.QtWidgets import QApplication, QMessageBox

from tikauto.core.licensing.manager import LicensingManager
from tikauto.infrastructure.api_client import ApiClient, ApiClientError
from tikauto.infrastructure.config import DesktopSettings
from tikauto.infrastructure.secret_store import get_account_identity, get_last_owner, get_tokens
from tikauto.ui.login_window import LoginWindow
from tikauto.ui.main_window import MainWindow

_STARTUP_ERRORS = {
    "ACCOUNT_LOCKED": "Tài khoản đã bị khóa từ xa.",
    "SUBSCRIPTION_EXPIRED": "Gói thuê bao đã hết hạn.",
    "SUBSCRIPTION_INACTIVE": "Tài khoản không còn gói thuê bao hoạt động.",
    "DEVICE_REVOKED": "Thiết bị này đã bị quản trị viên thu hồi.",
    "SESSION_REVOKED": "Phiên đăng nhập đã bị thu hồi.",
    "REFRESH_TOKEN_INVALID": "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.",
    "LICENSE_LEASE_EXPIRED": "Không thể xác nhận quyền sử dụng. Thời hạn phiên đã hết.",
}


class DesktopApplication(QObject):
    def __init__(self, application: QApplication) -> None:
        super().__init__()
        self.application = application
        self.application.setApplicationName("AIO-TikAuto")
        self.application.setOrganizationName("AIO-TikAuto")
        self.application.setQuitOnLastWindowClosed(True)
        data_directory = Path(
            QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.AppLocalDataLocation
            )
        )
        data_directory.mkdir(parents=True, exist_ok=True)
        self._instance_lock = QLockFile(str(data_directory / "application.lock"))
        self.login_window: LoginWindow | None = None
        self.main_window: MainWindow | None = None
        self.api_client: ApiClient | None = None
        self.license_manager: LicensingManager | None = None

    def start(self) -> None:
        owner = get_last_owner()
        if owner:
            access, refresh = get_tokens(owner)
            if access or refresh:
                self._restore_session(owner)
                return
        self.show_login()

    def acquire_single_instance(self) -> bool:
        """Prevent repeated launches from opening another client process."""
        return self._instance_lock.tryLock(0)

    def _restore_session(self, owner_user_id: str) -> None:
        client = ApiClient(owner_user_id)
        try:
            heartbeat = client.heartbeat()
            identity = get_account_identity(owner_user_id)
            self._open_main(client, identity, heartbeat)
        except ApiClientError as error:
            if error.code in {
                "ACCOUNT_LOCKED", "SUBSCRIPTION_EXPIRED", "SUBSCRIPTION_INACTIVE",
                "DEVICE_REVOKED", "SESSION_REVOKED", "REFRESH_TOKEN_INVALID",
            }:
                client.clear_local_session()
            client.close()
            message = _STARTUP_ERRORS.get(error.code)
            self.show_login(message)
        except Exception:
            client.close()
            self.show_login("Không thể xác nhận phiên đăng nhập. Hãy kết nối mạng rồi đăng nhập lại.")

    def show_login(self, message: str | None = None) -> None:
        if self.main_window is not None:
            self.main_window.close()
            self.main_window = None
        if self.login_window is not None:
            if message:
                self.login_window.status_label.setText(message)
            self.login_window.show()
            self.login_window.raise_()
            self.login_window.activateWindow()
            return
        if message:
            QMessageBox.information(None, "Đăng nhập", message)
        self.login_window = LoginWindow()
        self.login_window.login_succeeded.connect(self._on_login_succeeded)
        self.login_window.show()

    def _on_login_succeeded(self, client: ApiClient, response: dict[str, Any]) -> None:
        login_window = self.login_window
        self.login_window = None
        if login_window is not None:
            login_window.hide()
            login_window.deleteLater()
        self.api_client = client
        user = response.get("user", {})
        self._open_main(client, user, response)

    def _open_main(
        self, client: ApiClient, identity: dict[str, Any], initial_license: dict[str, Any]
    ) -> None:
        entitlements = initial_license.get("entitlements")
        if not isinstance(entitlements, dict):
            client.clear_local_session()
            client.close()
            self.show_login("Máy chủ trả về thông tin bản quyền không hợp lệ.")
            return

        settings = client.settings if hasattr(client, "settings") else DesktopSettings()
        manager = LicensingManager(
            client,
            heartbeat_interval_seconds=settings.heartbeat_interval_seconds,
        )
        manager.start(initial_license)
        if not manager.is_authorized:
            client.clear_local_session()
            client.close()
            self.show_login("Không thể xác nhận thời hạn quyền sử dụng.")
            return

        window = MainWindow(client, manager, identity, entitlements)
        window.return_to_login.connect(self._on_return_to_login)
        self.api_client = client
        self.license_manager = manager
        self.main_window = window
        window.show()

    def _on_return_to_login(self, reason: str) -> None:
        self.main_window = None
        self.license_manager = None
        self.api_client = None
        message = _STARTUP_ERRORS.get(reason)
        self.show_login(message)


def main() -> int:
    application = QApplication(sys.argv)
    application.setStyle("Fusion")

    # Enforce clean light palette across Windows Dark/Light modes
    from PyQt6.QtGui import QColor, QPalette
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#f3f5fb"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#1d2640"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#1d2640"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#1d2640"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#1d2640"))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#5145ce"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    application.setPalette(palette)

    controller = DesktopApplication(application)
    if not controller.acquire_single_instance():
        return 0
    controller.start()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
