"""Accounts management tab — table, bulk import, export, proxy assign, delete."""
from __future__ import annotations

import uuid
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tikauto.core.accounts.importer import _delete_account_secrets
from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.ui.dialogs.export_dialog import ExportDialog
from tikauto.ui.dialogs.import_dialog import ImportDialog
from tikauto.ui.dialogs.quota_dialog import QuotaEnforcementDialog

_STATUS_COLORS = {
    "imported": QColor("#d4edda"),
    "live": QColor("#c3e6cb"),
    "die": QColor("#f5c6cb"),
    "unchecked": QColor("#e2e3e5"),
    "quota_suspended": QColor("#fff3cd"),
}
_STATUS_LABELS = {
    "imported": "Imported",
    "live": "Live",
    "die": "Die",
    "unchecked": "Unchecked",
    "quota_suspended": "Suspended",
}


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
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 18px; font-weight: 700; color: #1d2640; }
            QLabel#muted { color: #66718a; }
            QTableWidget {
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
                gridline-color: #eaedf4;
                selection-background-color: #ede9fe;
                selection-color: #3b28cc;
            }
            QTableWidget::viewport {
                background-color: #ffffff;
            }
            QTableCornerButton::section {
                background-color: #f0f2f8;
                border: 1px solid #d8deea;
            }
            QHeaderView {
                background-color: #f0f2f8;
                background: #f0f2f8;
                border: none;
            }
            QHeaderView::section {
                background-color: #f0f2f8;
                color: #1d2640;
                padding: 8px 6px;
                border: none;
                border-bottom: 2px solid #d8deea;
                border-right: 1px solid #e2e6ef;
                font-weight: 700;
                font-size: 13px;
            }
            QPushButton { min-height: 34px; padding: 0 14px; border-radius: 6px;
                          border: 1px solid #d8deea; background: white; color: #33405a; font-size: 13px; }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
            QPushButton#primary:disabled { background: #aaa5dc; }
            QPushButton#danger { color: #a52a43; border-color: #f0d2d9; background: white; }
            QPushButton#danger:hover { background: #fdf0f3; }
            QComboBox {
                min-height: 32px;
                padding: 0 10px;
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
            }
            QComboBox QAbstractItemView {
                background-color: #ffffff;
                color: #1d2640;
                border: 1px solid #d8deea;
                selection-background-color: #ede9fe;
                selection-color: #3b28cc;
            }
            QFrame#card { background: white; border: 1px solid #e2e6ef; border-radius: 12px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(22, 20, 22, 20)
        inner.setSpacing(12)

        # Header row
        header_row = QHBoxLayout()
        title = QLabel("Quản lý Tài khoản")
        title.setObjectName("title")
        header_row.addWidget(title)
        header_row.addStretch()

        self._import_button = QPushButton("📥 Nhập hàng loạt")
        self._import_button.setObjectName("primary")
        self._import_button.clicked.connect(self._open_import)
        header_row.addWidget(self._import_button)

        self._export_button = QPushButton("📤 Xuất dữ liệu")
        self._export_button.clicked.connect(self._open_export)
        header_row.addWidget(self._export_button)

        inner.addLayout(header_row)

        # Table
        self._table = QTableWidget()
        self._table.setColumnCount(7)
        self._table.setHorizontalHeaderLabels([
            "UID", "Tên hiển thị", "Email", "Trạng thái", "Proxy", "Kích hoạt", "ID"
        ])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setColumnHidden(6, True)  # Hide internal ID

        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)  # UID
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)      # Tên hiển thị
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)      # Email
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)  # Trạng thái
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)  # Proxy
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)  # Kích hoạt

        self._table.setColumnWidth(0, 140)  # UID
        self._table.setColumnWidth(3, 125)  # Trạng thái
        self._table.setColumnWidth(4, 180)  # Proxy
        self._table.setColumnWidth(5, 95)   # Kích hoạt
        inner.addWidget(self._table, 1)

        # Bottom actions
        actions = QHBoxLayout()
        self._count_label = QLabel("0 / 0 tài khoản")
        self._count_label.setObjectName("muted")
        actions.addWidget(self._count_label)
        actions.addStretch()

        # Proxy assign combo
        actions.addWidget(QLabel("Gắn proxy:"))
        self._proxy_combo = QComboBox()
        self._proxy_combo.setMinimumWidth(180)
        actions.addWidget(self._proxy_combo)
        self._assign_proxy_button = QPushButton("Gắn cho đã chọn")
        self._assign_proxy_button.clicked.connect(self._assign_proxy)
        actions.addWidget(self._assign_proxy_button)

        self._delete_button = QPushButton("Xóa đã chọn")
        self._delete_button.setObjectName("danger")
        self._delete_button.clicked.connect(self._delete_selected)
        actions.addWidget(self._delete_button)

        self._open_browser_button = QPushButton("🌐 Mở Profile đăng nhập")
        self._open_browser_button.setToolTip("Mở trình duyệt Chrome của nick này để đăng nhập thủ công 1 lần và lưu phiên vĩnh viễn")
        self._open_browser_button.clicked.connect(self._open_browser_for_selected)
        actions.addWidget(self._open_browser_button)
        inner.addLayout(actions)

        layout.addWidget(card)

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Reload accounts from SQLite and update the table."""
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
        max_accts = self._entitlements.get("max_accounts", 0)

        self._table.setRowCount(len(rows))
        for idx, r in enumerate(rows):
            status = r["status"]
            bg = _STATUS_COLORS.get(status, QColor("white"))
            is_active = status not in ("quota_suspended", "die")

            items = [
                r["external_id"],
                r["username"] or "",
                r["email"] or "",
                _STATUS_LABELS.get(status, status),
                r["proxy_label"],
                "✅" if is_active else "⏸",
            ]
            for col_idx, text in enumerate(items):
                item = QTableWidgetItem(text)
                item.setBackground(bg)
                item.setForeground(QColor("#1d2640"))
                if col_idx in (3, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(idx, col_idx, item)

            # Hidden ID column
            id_item = QTableWidgetItem(r["id"])
            id_item.setForeground(QColor("#1d2640"))
            self._table.setItem(idx, 6, id_item)

        active_count = sum(
            1 for r in rows if r["status"] not in ("quota_suspended", "die")
        )
        self._count_label.setText(f"{active_count} / {max_accts} tài khoản")

        # Update import button state
        over_quota = len(rows) >= max_accts
        self._import_button.setEnabled(not over_quota)
        if over_quota:
            self._import_button.setToolTip(
                f"Đã đạt giới hạn {max_accts} tài khoản của gói cước"
            )
        else:
            self._import_button.setToolTip("")

        # Refresh proxy combo
        self._refresh_proxy_combo()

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

        # Check if downgrade enforcement is needed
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
    # Import
    # ------------------------------------------------------------------

    def _open_import(self) -> None:
        max_accts = self._entitlements.get("max_accounts", 0)
        dialog = ImportDialog(self._owner, max_accts, parent=self)
        dialog.import_completed.connect(lambda _: self.refresh())
        dialog.exec()

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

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
            QMessageBox.information(self, "Chưa chọn", "Hãy chọn tài khoản cần gắn proxy.")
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
            QMessageBox.warning(self, "Lỗi", f"Không thể gắn proxy:\n{e}")
            return

        action = f"bỏ gắn proxy" if proxy_id is None else f"gắn proxy {proxy_label}"
        QMessageBox.information(
            self, "Thành công",
            f"Đã {action} cho {len(selected_ids)} tài khoản.",
        )
        self.refresh()

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def _delete_selected(self) -> None:
        selected_ids = self._get_selected_ids()
        if not selected_ids:
            QMessageBox.information(self, "Chưa chọn", "Hãy chọn tài khoản cần xóa.")
            return

        confirm = QMessageBox.question(
            self, "Xác nhận xóa",
            f"Bạn có chắc muốn xóa {len(selected_ids)} tài khoản?\n"
            f"Tất cả bí mật (mật khẩu, 2FA, cookie…) sẽ bị xóa vĩnh viễn.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        # Gather secret_refs before deletion
        refs: dict[str, str] = {}
        for acct in self._account_cache:
            if acct["id"] in selected_ids:
                refs[acct["id"]] = acct["secret_ref"]

        try:
            with self._db.transaction(self._owner) as txn:
                for account_id in selected_ids:
                    txn.execute(
                        """DELETE FROM managed_accounts
                           WHERE id = :id AND owner_user_id = :owner_user_id""",
                        {"id": account_id, "owner_user_id": self._owner},
                    )
        except Exception as e:
            QMessageBox.warning(self, "Lỗi", f"Không thể xóa tài khoản:\n{e}")
            return

        # Clean up secrets from Windows Credential Manager
        for account_id, secret_ref in refs.items():
            try:
                _delete_account_secrets(self._owner, secret_ref)
            except Exception:
                pass

        QMessageBox.information(
            self, "Đã xóa", f"Đã xóa {len(selected_ids)} tài khoản.",
        )
        self.refresh()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_selected_ids(self) -> list[str]:
        """Return internal IDs of selected rows."""
        selected_rows = sorted(set(idx.row() for idx in self._table.selectedIndexes()))
        ids: list[str] = []
        for row_idx in selected_rows:
            id_item = self._table.item(row_idx, 6)
            if id_item:
                ids.append(id_item.text())
        return ids

    def _open_browser_for_selected(self) -> None:
        """Launch Chrome profile for selected account to log in manually or inspect session."""
        selected_ids = self._get_selected_ids()
        if not selected_ids:
            QMessageBox.information(self, "Chưa chọn tài khoản", "Vui lòng click chọn 1 tài khoản trong bảng để mở trình duyệt.")
            return

        account_id = selected_ids[0]
        proxy_url = None
        conn = self._db.connect()
        try:
            row = conn.execute(
                """SELECT p.scheme, p.host, p.port, p.secret_ref
                   FROM managed_accounts a
                   JOIN proxies p ON a.proxy_id = p.id AND a.owner_user_id = p.owner_user_id
                   WHERE a.id = ? AND a.owner_user_id = ?""",
                (account_id, self._owner),
            ).fetchone()
            if row:
                auth = ""
                if row["secret_ref"]:
                    from tikauto.infrastructure.secret_store import get_secret
                    cred = get_secret(self._owner, "proxy_secret", row["secret_ref"])
                    if cred:
                        auth = f"{cred}@"
                proxy_url = f"{row['scheme']}://{auth}{row['host']}:{row['port']}"
        finally:
            conn.close()

        try:
            from tikauto.core.browser.manager import BrowserManager
            BrowserManager.get_instance().open_manual_profile(account_id, proxy_url=proxy_url)
            QMessageBox.information(
                self,
                "Đang mở trình duyệt Profile",
                "Đã mở cửa sổ Chrome với Profile riêng của nick này.\n\n"
                "👉 Bạn có thể đăng nhập tài khoản TikTok vào trình duyệt.\n"
                "Sau khi đăng nhập xong, Chrome sẽ LƯU VĨNH VIỄN phiên đăng nhập cho nick này.\n"
                "Các lần chạy nuôi nick sau sẽ tự động giữ nguyên đăng nhập mà không cần nhập lại!",
            )
        except Exception as e:
            QMessageBox.warning(self, "Lỗi mở trình duyệt", f"Không thể mở trình duyệt:\n{e}")
