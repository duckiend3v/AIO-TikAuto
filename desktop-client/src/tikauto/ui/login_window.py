from __future__ import annotations

import platform
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from tikauto.infrastructure.api_client import ApiClient, ApiClientError
from tikauto.infrastructure.secret_store import (
    clear_remembered_login,
    get_remembered_login,
    save_remembered_login,
)
from tikauto.ui.icons import make_brand_pixmap
from tikauto.ui.theme import COLORS

_ERROR_MESSAGES = {
    "INVALID_CREDENTIALS": "Tên đăng nhập hoặc mật khẩu chưa chính xác.",
    "DEVICE_LIMIT_REACHED": "Tài khoản đã đạt giới hạn thiết bị. Hãy liên hệ quản trị viên để được hỗ trợ.",
    "ACCOUNT_LOCKED": "Tài khoản đã bị khóa. Vui lòng liên hệ quản trị viên.",
    "SUBSCRIPTION_EXPIRED": "Gói thuê bao đã hết hạn. Vui lòng gia hạn để tiếp tục sử dụng.",
    "SUBSCRIPTION_INACTIVE": "Tài khoản hiện chưa có gói thuê bao hoạt động.",
    "SERVICE_UNAVAILABLE": "Không thể kết nối máy chủ. Hãy kiểm tra mạng và thử lại.",
    "SECRET_STORE_UNAVAILABLE": "Windows Credential Manager không lưu được phiên đăng nhập.",
}


def friendly_error(error: ApiClientError) -> str:
    return _ERROR_MESSAGES.get(error.code, "Đăng nhập chưa thành công. Vui lòng thử lại.")


class _LoginWorker(QThread):
    succeeded = pyqtSignal(object, dict)
    failed = pyqtSignal(str)

    def __init__(self, client: ApiClient, identifier: str, password: str) -> None:
        super().__init__()
        self.client = client
        self.identifier = identifier
        self.password = password

    def run(self) -> None:
        try:
            result = self.client.login(self.identifier, self.password, platform.node() or "Windows PC")
        except ApiClientError as exc:
            self.failed.emit(friendly_error(exc))
        except Exception:
            self.failed.emit("Đã xảy ra lỗi khi đăng nhập. Hãy kiểm tra cấu hình ứng dụng rồi thử lại.")
        else:
            self.succeeded.emit(self.client, result)


class LoginWindow(QMainWindow):
    login_succeeded = pyqtSignal(object, dict)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Đăng nhập · AIO-TikAuto")
        self.setMinimumSize(480, 620)
        self.resize(520, 680)
        self._worker: _LoginWorker | None = None
        self._build_ui()
        remembered = get_remembered_login()
        if remembered:
            self.username_input.setText(remembered[0])
            self.password_input.setText(remembered[1])
            self.remember_checkbox.setChecked(True)
            self.password_input.setFocus()
        else:
            self.username_input.setFocus()

    def _build_ui(self) -> None:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 28, 28, 28)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("login-card")
        card.setMaximumWidth(404)
        card.setMinimumWidth(360)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        form = QVBoxLayout(card)
        form.setContentsMargins(28, 28, 28, 26)
        form.setSpacing(12)

        # Minimal brand row
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(make_brand_pixmap(28))
        logo.setFixedSize(28, 28)
        brand_row.addWidget(logo)

        brand_text = QLabel("AIO-TikAuto")
        brand_text.setObjectName("brand-title")
        brand_row.addWidget(brand_text)
        brand_row.addStretch()

        env_tag = QLabel("DESKTOP")
        env_tag.setObjectName("kbd-hint")
        brand_row.addWidget(env_tag)
        form.addLayout(brand_row)

        form.addSpacing(4)

        title = QLabel("Đăng nhập tài khoản")
        title.setObjectName("page-title")
        form.addWidget(title)

        subtitle = QLabel("Xác thực gói cước và kết nối thiết bị làm việc.")
        subtitle.setObjectName("page-subtitle")
        subtitle.setWordWrap(True)
        form.addWidget(subtitle)

        form.addSpacing(4)

        user_lbl = QLabel("USERNAME / EMAIL")
        user_lbl.setObjectName("field-label")
        form.addWidget(user_lbl)

        self.username_input = QLineEdit()
        self.username_input.setMinimumHeight(38)
        self.username_input.setPlaceholderText("Nhập username hoặc email")
        self.username_input.setAccessibleName("Username hoặc email")
        self.username_input.setMaxLength(254)
        self.username_input.returnPressed.connect(self._submit)
        form.addWidget(self.username_input)

        pass_lbl = QLabel("MẬT KHẨU")
        pass_lbl.setObjectName("field-label")
        form.addWidget(pass_lbl)

        self.password_input = QLineEdit()
        self.password_input.setMinimumHeight(38)
        self.password_input.setPlaceholderText("Nhập mật khẩu")
        self.password_input.setAccessibleName("Mật khẩu")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setMaxLength(1024)
        self.password_input.returnPressed.connect(self._submit)
        form.addWidget(self.password_input)

        self.remember_checkbox = QCheckBox("Ghi nhớ đăng nhập trên máy này")
        form.addWidget(self.remember_checkbox)

        form.addSpacing(2)

        self.submit_button = QPushButton("Đăng nhập")
        self.submit_button.setObjectName("submit")
        self.submit_button.setMinimumHeight(38)
        self.submit_button.clicked.connect(self._submit)
        form.addWidget(self.submit_button)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet(f"color: {COLORS['info']}; font-size: 12px; min-height: 18px;")
        self.status_label.setWordWrap(True)
        form.addWidget(self.status_label)

        self.hint_label = QLabel(
            "Thông tin đăng nhập được bảo vệ bằng Windows Credential Manager khi bật ghi nhớ."
        )
        self.hint_label.setObjectName("muted")
        self.hint_label.setWordWrap(True)
        form.addWidget(self.hint_label)

        centered = QHBoxLayout()
        centered.addStretch(1)
        centered.addWidget(card)
        centered.addStretch(1)
        outer.addLayout(centered)
        outer.addStretch(1)
        self.setCentralWidget(page)

    def _submit(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        identifier = self.username_input.text().strip()
        password = self.password_input.text()
        if not identifier or not password:
            self.status_label.setText("Vui lòng nhập username/email và mật khẩu.")
            return
        client = ApiClient()
        self.submit_button.setEnabled(False)
        self.username_input.setEnabled(False)
        self.password_input.setEnabled(False)
        self.status_label.setText("Đang kết nối và xác thực tài khoản…")
        self._worker = _LoginWorker(client, identifier, password)
        self._worker.succeeded.connect(self._on_success)
        self._worker.failed.connect(lambda message: self._on_failure(client, message))
        self._worker.start()

    def _on_success(self, client: ApiClient, response: dict[str, Any]) -> None:
        try:
            if self.remember_checkbox.isChecked():
                save_remembered_login(self.username_input.text().strip(), self.password_input.text())
            else:
                clear_remembered_login()
        except Exception:
            self.status_label.setText("Đăng nhập được nhưng không thể lưu tùy chọn ghi nhớ.")
        self._set_busy(False)
        self.login_succeeded.emit(client, response)

    def _on_failure(self, client: ApiClient, message: str) -> None:
        client.close()
        self._set_busy(False)
        self.status_label.setText(message)

    def _set_busy(self, busy: bool) -> None:
        self.submit_button.setEnabled(not busy)
        self.username_input.setEnabled(not busy)
        self.password_input.setEnabled(not busy)
        if not busy:
            self.password_input.clear()
            self.password_input.setFocus()
