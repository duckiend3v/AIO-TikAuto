"""Proxy management tab — bulk add, label, delete proxies."""
from __future__ import annotations

import re
import uuid
from typing import Any

from PyQt6.QtCore import Qt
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.infrastructure.secret_store import delete_secret, store_secret

# Pattern: host:port or host:port:user:pass
_PROXY_RE = re.compile(
    r"^(?P<host>[^:\s]+):(?P<port>\d+)(?::(?P<user>[^:]+):(?P<pass>.+))?$"
)


class ProxiesTab(QWidget):
    """Tab for managing proxy connections."""

    def __init__(self, owner_user_id: str, db: LocalDatabase | None = None) -> None:
        super().__init__()
        self._owner = owner_user_id
        self._db = db or get_database()
        self._proxy_cache: list[dict[str, Any]] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 18px; font-weight: 700; color: #1d2640; }
            QLabel#muted { color: #66718a; }
            QTextEdit { font-family: 'Consolas', monospace; font-size: 13px;
                        border: 1px solid #d8deea; border-radius: 6px; background-color: #ffffff;
                        color: #1d2640; padding: 8px; }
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
            QPushButton { min-height: 34px; padding: 0 14px; border-radius: 6px;
                          border: 1px solid #d8deea; background: white; color: #33405a; font-size: 13px; }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
            QPushButton#danger { color: #a52a43; border-color: #f0d2d9; background: white; }
            QPushButton#danger:hover { background: #fdf0f3; }
            QFrame#card { background: white; border: 1px solid #e2e6ef; border-radius: 12px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(22, 20, 22, 20)
        inner.setSpacing(14)

        title = QLabel("Quản lý Proxy")
        title.setObjectName("title")
        inner.addWidget(title)

        # Input area
        input_label = QLabel(
            "Thêm proxy hàng loạt — mỗi dòng: host:port hoặc host:port:user:pass"
        )
        inner.addWidget(input_label)

        input_row = QHBoxLayout()
        self._proxy_input = QTextEdit()
        self._proxy_input.setPlaceholderText(
            "1.2.3.4:8080\n5.6.7.8:1080:myuser:mypass"
        )
        self._proxy_input.setMaximumHeight(100)
        input_row.addWidget(self._proxy_input, 1)

        ctrl_col = QVBoxLayout()
        self._scheme_combo = QComboBox()
        self._scheme_combo.addItems(["HTTP", "SOCKS5"])
        ctrl_col.addWidget(self._scheme_combo)
        self._add_button = QPushButton("Thêm Proxy")
        self._add_button.setObjectName("primary")
        self._add_button.clicked.connect(self._add_proxies)
        ctrl_col.addWidget(self._add_button)
        ctrl_col.addStretch()
        input_row.addLayout(ctrl_col)
        inner.addLayout(input_row)

        # Table
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels([
            "Nhãn", "Giao thức", "Host", "Port", "Xác thực", "ID"
        ])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setColumnHidden(5, True)  # Hide ID column

        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)  # Nhãn
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)  # Giao thức
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)      # Host
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)  # Port
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)  # Xác thực

        self._table.setColumnWidth(0, 160)  # Nhãn
        self._table.setColumnWidth(1, 100)  # Giao thức
        self._table.setColumnWidth(3, 85)   # Port
        self._table.setColumnWidth(4, 100)  # Xác thực
        inner.addWidget(self._table, 1)

        # Actions
        actions = QHBoxLayout()
        self._count_label = QLabel("0 proxy")
        self._count_label.setObjectName("muted")
        actions.addWidget(self._count_label)
        actions.addStretch()
        self._delete_button = QPushButton("Xóa đã chọn")
        self._delete_button.setObjectName("danger")
        self._delete_button.clicked.connect(self._delete_selected)
        actions.addWidget(self._delete_button)
        inner.addLayout(actions)

        layout.addWidget(card)

    def refresh(self) -> None:
        """Reload proxies from SQLite."""
        conn = self._db.connect()
        try:
            rows = conn.execute(
                """SELECT id, label, scheme, host, port, secret_ref
                   FROM proxies WHERE owner_user_id = ?
                   ORDER BY created_at""",
                (self._owner,),
            ).fetchall()
        finally:
            conn.close()

        self._proxy_cache = [dict(r) for r in rows]
        self._table.setRowCount(len(rows))
        for idx, r in enumerate(rows):
            has_auth = "Có" if r["secret_ref"] else "Không"
            items = [
                r["label"],
                r["scheme"].upper(),
                r["host"],
                str(r["port"]),
                has_auth,
                r["id"],
            ]
            for col_idx, text in enumerate(items):
                item = QTableWidgetItem(text)
                item.setForeground(QColor("#1d2640"))
                self._table.setItem(idx, col_idx, item)

        self._count_label.setText(f"{len(rows)} proxy")

    def get_proxy_list(self) -> list[dict[str, Any]]:
        """Return cached proxy list for combo boxes in other tabs."""
        return list(self._proxy_cache)

    def _add_proxies(self) -> None:
        text = self._proxy_input.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "Trống", "Vui lòng nhập proxy.")
            return

        scheme = self._scheme_combo.currentText().lower()
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        added = 0
        errors: list[str] = []

        for line in lines:
            match = _PROXY_RE.match(line)
            if not match:
                errors.append(f"Sai định dạng: {line}")
                continue

            host = match.group("host")
            port = int(match.group("port"))
            user = match.group("user")
            pwd = match.group("pass")

            if port < 1 or port > 65535:
                errors.append(f"Port không hợp lệ: {line}")
                continue

            proxy_id = str(uuid.uuid4())
            secret_ref: str | None = None

            # Store proxy credentials in secret_store
            if user and pwd:
                secret_ref = f"proxy:{proxy_id}"
                store_secret(
                    self._owner, "proxy_secret", secret_ref,
                    f"{user}:{pwd}",
                )

            label = f"{scheme.upper()}://{host}:{port}"

            try:
                with self._db.transaction(self._owner) as txn:
                    txn.execute(
                        """INSERT INTO proxies (id, owner_user_id, label, scheme, host, port, secret_ref)
                           VALUES (:id, :owner_user_id, :label, :scheme, :host, :port, :secret_ref)""",
                        {
                            "id": proxy_id,
                            "owner_user_id": self._owner,
                            "label": label,
                            "scheme": scheme,
                            "host": host,
                            "port": port,
                            "secret_ref": secret_ref,
                        },
                    )
                added += 1
            except Exception as e:
                errors.append(f"Lỗi lưu {line}: {e}")

        if errors:
            QMessageBox.warning(
                self, "Có lỗi",
                f"Đã thêm {added} proxy.\n\nLỗi:\n" + "\n".join(errors[:10]),
            )
        elif added > 0:
            QMessageBox.information(self, "Thành công", f"Đã thêm {added} proxy.")

        if added > 0:
            self._proxy_input.clear()
            self.refresh()

    def _delete_selected(self) -> None:
        selected_rows = set(idx.row() for idx in self._table.selectedIndexes())
        if not selected_rows:
            QMessageBox.information(self, "Chưa chọn", "Hãy chọn proxy cần xóa.")
            return

        ids_to_delete: list[str] = []
        refs_to_delete: list[str | None] = []
        for row_idx in selected_rows:
            id_item = self._table.item(row_idx, 5)
            if id_item:
                proxy_id = id_item.text()
                ids_to_delete.append(proxy_id)
                # Find secret_ref
                for p in self._proxy_cache:
                    if p["id"] == proxy_id:
                        refs_to_delete.append(p.get("secret_ref"))
                        break

        confirm = QMessageBox.question(
            self, "Xác nhận xóa",
            f"Bạn có chắc muốn xóa {len(ids_to_delete)} proxy?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        for proxy_id, secret_ref in zip(ids_to_delete, refs_to_delete):
            try:
                with self._db.transaction(self._owner) as txn:
                    # Unlink accounts using this proxy
                    txn.execute(
                        """UPDATE managed_accounts SET proxy_id = NULL
                           WHERE proxy_id = :proxy_id AND owner_user_id = :owner_user_id""",
                        {"proxy_id": proxy_id, "owner_user_id": self._owner},
                    )
                    txn.execute(
                        """DELETE FROM proxies
                           WHERE id = :id AND owner_user_id = :owner_user_id""",
                        {"id": proxy_id, "owner_user_id": self._owner},
                    )
                # Clean up secrets
                if secret_ref:
                    delete_secret(self._owner, "proxy_secret", secret_ref)
            except Exception as e:
                QMessageBox.warning(self, "Lỗi xóa", f"Không thể xóa proxy {proxy_id}:\n{e}")

        self.refresh()
