"""Quota enforcement dialog — shown when downgrade reduces max_accounts."""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.ui.icons import icon
from tikauto.ui.theme import COLORS


class QuotaEnforcementDialog(QDialog):
    """
    When a plan downgrade makes current account count > max_accounts,
    this dialog forces the user to pick which accounts to keep active.
    """

    enforcement_completed = pyqtSignal()

    def __init__(
        self,
        owner_user_id: str,
        max_accounts: int,
        parent: QWidget | None = None,
        db: LocalDatabase | None = None,
    ) -> None:
        super().__init__(parent)
        self._owner = owner_user_id
        self._max = max_accounts
        self._db = db or get_database()
        self._checkboxes: list[tuple[QCheckBox, str]] = []
        self.setWindowTitle("Giới hạn gói cước")
        self.setMinimumSize(520, 420)
        self.resize(600, 500)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        alert_ico = QLabel()
        alert_ico.setPixmap(icon("alert", COLORS["danger"], 18).pixmap(18, 18))
        alert_ico.setFixedSize(18, 18)
        title = QLabel("Vượt giới hạn tài khoản")
        title.setStyleSheet(f"font-size: 17px; font-weight: 600; color: {COLORS['danger']};")
        hdr.addWidget(alert_ico)
        hdr.addWidget(title)
        hdr.addStretch()
        layout.addLayout(hdr)

        # Load accounts
        conn = self._db.connect()
        try:
            rows = conn.execute(
                """SELECT id, external_id, username, status
                   FROM managed_accounts WHERE owner_user_id = ?
                   ORDER BY created_at""",
                (self._owner,),
            ).fetchall()
        finally:
            conn.close()

        total = len(rows)
        info = QLabel(
            f"Gói cước mới cho phép tối đa {self._max} tài khoản, "
            f"nhưng bạn đang có {total} tài khoản.\n"
            f"Hãy chọn đúng {self._max} tài khoản để giữ kích hoạt."
        )
        info.setObjectName("muted")
        info.setWordWrap(True)
        layout.addWidget(info)

        self._count_label = QLabel(f"Đã chọn: 0 / {self._max}")
        self._count_label.setObjectName("section-title")
        layout.addWidget(self._count_label)

        # Scrollable checkbox list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        checkbox_layout = QVBoxLayout(container)
        checkbox_layout.setContentsMargins(12, 10, 12, 10)

        for row in rows:
            label = f"{row['external_id']}"
            if row["username"]:
                label += f"  ({row['username']})"
            label += f"  [{row['status']}]"
            cb = QCheckBox(label)
            cb.toggled.connect(self._update_count)
            checkbox_layout.addWidget(cb)
            self._checkboxes.append((cb, row["id"]))

        checkbox_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        # Buttons
        actions = QHBoxLayout()
        actions.addStretch()
        self._apply_button = QPushButton("Áp dụng")
        self._apply_button.setObjectName("primary")
        self._apply_button.setEnabled(False)
        self._apply_button.clicked.connect(self._apply)
        actions.addWidget(self._apply_button)
        layout.addLayout(actions)

    def _update_count(self) -> None:
        selected = sum(1 for cb, _ in self._checkboxes if cb.isChecked())
        self._count_label.setText(f"Đã chọn: {selected} / {self._max}")
        self._apply_button.setEnabled(selected == self._max)

    def _apply(self) -> None:
        active_ids = {aid for cb, aid in self._checkboxes if cb.isChecked()}
        inactive_ids = {aid for cb, aid in self._checkboxes if not cb.isChecked()}

        if len(active_ids) != self._max:
            return

        try:
            with self._db.transaction(self._owner) as txn:
                for aid in active_ids:
                    txn.execute(
                        """UPDATE managed_accounts SET status = 'imported'
                           WHERE id = :id AND owner_user_id = :owner_user_id""",
                        {"id": aid, "owner_user_id": self._owner},
                    )
                for aid in inactive_ids:
                    txn.execute(
                        """UPDATE managed_accounts SET status = 'quota_suspended'
                           WHERE id = :id AND owner_user_id = :owner_user_id""",
                        {"id": aid, "owner_user_id": self._owner},
                    )
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Không thể cập nhật trạng thái:\n{e}")
            return

        self.enforcement_completed.emit()
        self.accept()

    def closeEvent(self, event) -> None:
        # Prevent closing without selecting
        event.ignore()
