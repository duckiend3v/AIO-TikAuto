"""Export dialog — metadata-only CSV or password-encrypted file with secrets."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tikauto.core.accounts.exporter import export_csv, export_encrypted


class _ExportWorker(QThread):
    finished = pyqtSignal(int, str)  # count, error

    def __init__(
        self, owner: str, path: str, with_secrets: bool, password: str,
        account_ids: list[str] | None,
    ) -> None:
        super().__init__()
        self._owner = owner
        self._path = path
        self._with_secrets = with_secrets
        self._password = password
        self._ids = account_ids

    def run(self) -> None:
        try:
            if self._with_secrets:
                count = export_encrypted(
                    self._owner, self._path, self._password, self._ids,
                )
            else:
                count = export_csv(self._owner, self._path, self._ids)
            self.finished.emit(count, "")
        except Exception as e:
            self.finished.emit(0, str(e))


class ExportDialog(QDialog):
    """Modal dialog to export accounts to CSV or encrypted file."""

    def __init__(
        self,
        owner_user_id: str,
        account_ids: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._owner = owner_user_id
        self._account_ids = account_ids
        self._worker: _ExportWorker | None = None
        self.setWindowTitle("Xuất dữ liệu tài khoản")
        self.setMinimumSize(480, 280)
        self.resize(520, 300)
        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QDialog { background: #f3f5fb; }
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 17px; font-weight: 700; }
            QCheckBox { spacing: 8px; color: #1d2640; font-size: 13px; }
            QLineEdit { min-height: 36px; padding: 0 10px; border: 1px solid #d8deea;
                        border-radius: 6px; background-color: #ffffff; color: #1d2640; font-size: 13px; }
            QLineEdit:focus { border-color: #6555df; }
            QPushButton { min-height: 34px; padding: 0 14px; border-radius: 6px;
                          border: 1px solid #d8deea; background: white; color: #33405a; }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
            QPushButton#primary:disabled { background: #aaa5dc; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        title = QLabel("Xuất dữ liệu tài khoản")
        title.setObjectName("title")
        layout.addWidget(title)

        count_text = (
            f"Xuất {len(self._account_ids)} tài khoản đã chọn"
            if self._account_ids
            else "Xuất tất cả tài khoản"
        )
        layout.addWidget(QLabel(count_text))

        self._secrets_check = QCheckBox("Xuất kèm bí mật (mật khẩu, 2FA, cookie…)")
        self._secrets_check.toggled.connect(self._toggle_password)
        layout.addWidget(self._secrets_check)

        self._password_label = QLabel("Mật khẩu mã hóa file:")
        self._password_input = QLineEdit()
        self._password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._password_input.setPlaceholderText("Nhập mật khẩu để mã hóa file xuất")
        self._password_confirm = QLineEdit()
        self._password_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self._password_confirm.setPlaceholderText("Xác nhận mật khẩu")
        self._password_label.setVisible(False)
        self._password_input.setVisible(False)
        self._password_confirm.setVisible(False)
        layout.addWidget(self._password_label)
        layout.addWidget(self._password_input)
        layout.addWidget(self._password_confirm)

        layout.addStretch()

        actions = QHBoxLayout()
        actions.addStretch()
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        self._export_button = QPushButton("Xuất file")
        self._export_button.setObjectName("primary")
        self._export_button.clicked.connect(self._do_export)
        actions.addWidget(cancel_btn)
        actions.addWidget(self._export_button)
        layout.addLayout(actions)

    def _toggle_password(self, checked: bool) -> None:
        self._password_label.setVisible(checked)
        self._password_input.setVisible(checked)
        self._password_confirm.setVisible(checked)
        if not checked:
            self._password_input.clear()
            self._password_confirm.clear()

    def _do_export(self) -> None:
        with_secrets = self._secrets_check.isChecked()
        password = ""

        if with_secrets:
            password = self._password_input.text()
            confirm = self._password_confirm.text()
            if len(password) < 6:
                QMessageBox.warning(self, "Mật khẩu yếu", "Mật khẩu mã hóa cần ít nhất 6 ký tự.")
                return
            if password != confirm:
                QMessageBox.warning(self, "Không khớp", "Mật khẩu xác nhận không khớp.")
                return

        # Choose output path
        if with_secrets:
            path, _ = QFileDialog.getSaveFileName(
                self, "Lưu file mã hóa", "tikauto_accounts.enc",
                "Encrypted files (*.enc);;All files (*.*)",
            )
        else:
            path, _ = QFileDialog.getSaveFileName(
                self, "Lưu file CSV", "tikauto_accounts.csv",
                "CSV files (*.csv);;All files (*.*)",
            )
        if not path:
            return

        self._export_button.setEnabled(False)
        self._worker = _ExportWorker(
            self._owner, path, with_secrets, password, self._account_ids,
        )
        self._worker.finished.connect(self._on_done)
        self._worker.start()

    def _on_done(self, count: int, error: str) -> None:
        self._export_button.setEnabled(True)
        if error:
            QMessageBox.critical(self, "Lỗi xuất", f"Không thể xuất:\n{error}")
        else:
            QMessageBox.information(
                self, "Thành công",
                f"Đã xuất {count} tài khoản thành công.",
            )
            self.accept()
