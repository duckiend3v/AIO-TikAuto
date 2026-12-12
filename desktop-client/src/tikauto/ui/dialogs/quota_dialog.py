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
        self.setStyleSheet("""
            QDialog { background: #f3f5fb; }
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 17px; font-weight: 700; color: #a52a43; }
            QLabel#info { color: #3d4a63; }
            QCheckBox { spacing: 8px; color: #1d2640; font-size: 13px; padding: 4px 0; }
            QPushButton { min-height: 34px; padding: 0 14px; border-radius: 6px;
                          border: 1px solid #d8deea; background: white; color: #33405a; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
            QPushButton#primary:disabled { background: #aaa5dc; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        title = QLabel("⚠ Vượt giới hạn tài khoản")
        title.setObjectName("title")
        layout.addWidget(title)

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
        info.setObjectName("info")
        info.setWordWrap(True)
        layout.addWidget(info)

        self._count_label = QLabel(f"Đã chọn: 0 / {self._max}")
        self._count_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(self._count_label)

        # Scrollable checkbox list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: 1px solid #d8deea; border-radius: 6px; background: white; }")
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
