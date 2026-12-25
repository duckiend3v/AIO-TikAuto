"""Proxy management tab — bulk add, KPI metrics, monospace list, delete proxies."""
from __future__ import annotations

import re
import uuid
from typing import Any

from PyQt6.QtCore import QSize, Qt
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.infrastructure.secret_store import delete_secret, store_secret
from tikauto.ui.icons import icon, status_dot_icon
from tikauto.ui.theme import COLORS, mono_font
from tikauto.ui.widgets import MetricTile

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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(14)

        # Header
        header_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Quản lý Proxy")
        title.setObjectName("page-title")
        subtitle = QLabel("Thêm hàng loạt HTTP / SOCKS5 proxy và gán riêng cho từng tài khoản.")
        subtitle.setObjectName("page-subtitle")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header_row.addLayout(title_col, 1)

        refresh_btn = QPushButton("Làm mới")
        refresh_btn.setIcon(icon("refresh", COLORS["text_secondary"], 13))
        refresh_btn.setIconSize(QSize(13, 13))
        refresh_btn.clicked.connect(self.refresh)
        header_row.addWidget(refresh_btn)
        layout.addLayout(header_row)

        # KPI Row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._tile_total = MetricTile("Tổng proxy", "0")
        self._tile_http = MetricTile("HTTP", "0", dot_color=COLORS["info"])
        self._tile_socks = MetricTile("SOCKS5", "0", dot_color=COLORS["accent"])
        self._tile_auth = MetricTile("Có xác thực", "0", dot_color=COLORS["success"])
        for tile in (self._tile_total, self._tile_http, self._tile_socks, self._tile_auth):
            kpi_row.addWidget(tile, 1)
        layout.addLayout(kpi_row)

        # Bulk input surface
        input_surface = QFrame()
        input_surface.setObjectName("surface")
        surf_layout = QVBoxLayout(input_surface)
        surf_layout.setContentsMargins(14, 12, 14, 12)
        surf_layout.setSpacing(8)

        input_label = QLabel("Thêm proxy hàng loạt — mỗi dòng một proxy (host:port hoặc host:port:user:pass)")
        input_label.setObjectName("muted")
        surf_layout.addWidget(input_label)

        input_row = QHBoxLayout()
        input_row.setSpacing(10)
        self._proxy_input = QTextEdit()
        self._proxy_input.setFont(mono_font(9))
        self._proxy_input.setPlaceholderText("1.2.3.4:8080\n5.6.7.8:1080:myuser:mypass")
        self._proxy_input.setFixedHeight(76)
        input_row.addWidget(self._proxy_input, 1)

        ctrl_col = QVBoxLayout()
        ctrl_col.setSpacing(8)
        self._scheme_combo = QComboBox()
        self._scheme_combo.setMinimumWidth(130)
        self._scheme_combo.addItems(["HTTP", "SOCKS5"])
        ctrl_col.addWidget(self._scheme_combo)

        self._add_button = QPushButton("Thêm Proxy")
        self._add_button.setObjectName("primary")
        self._add_button.setIcon(icon("plus", "#FFFFFF", 14))
        self._add_button.setIconSize(QSize(14, 14))
        self._add_button.clicked.connect(self._add_proxies)
        ctrl_col.addWidget(self._add_button)
        ctrl_col.addStretch()
        input_row.addLayout(ctrl_col)
        surf_layout.addLayout(input_row)
        layout.addWidget(input_surface)

        # Table (6 cols; col 5 hidden ID)
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels([
            "Nhãn", "Giao thức", "Host", "Port", "Xác thực", "ID"
        ])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.setColumnHidden(5, True)

        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)

        self._table.setColumnWidth(0, 190)
        self._table.setColumnWidth(1, 100)
        self._table.setColumnWidth(3, 90)
        self._table.setColumnWidth(4, 110)
        layout.addWidget(self._table, 1)

        # Bottom Actions
        actions = QHBoxLayout()
        self._count_label = QLabel("0 proxy")
        self._count_label.setObjectName("muted")
        actions.addWidget(self._count_label)
        actions.addStretch()

        self._delete_button = QPushButton("Xóa đã chọn")
        self._delete_button.setObjectName("danger")
        self._delete_button.setIcon(icon("trash", COLORS["danger"], 13))
        self._delete_button.setIconSize(QSize(13, 13))
        self._delete_button.clicked.connect(self._delete_selected)
        actions.addWidget(self._delete_button)
        layout.addLayout(actions)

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
        total = len(self._proxy_cache)
        http_cnt = sum(1 for r in self._proxy_cache if str(r["scheme"]).lower() == "http")
        socks_cnt = sum(1 for r in self._proxy_cache if str(r["scheme"]).lower() == "socks5")
        auth_cnt = sum(1 for r in self._proxy_cache if r["secret_ref"])

        self._tile_total.set_value(total)
        self._tile_http.set_value(http_cnt)
        self._tile_socks.set_value(socks_cnt)
        self._tile_auth.set_value(auth_cnt)

        m_font = mono_font(9)
        self._table.setRowCount(total)
        for idx, r in enumerate(self._proxy_cache):
            has_auth = bool(r["secret_ref"])

            lbl_item = QTableWidgetItem(r["label"])
            lbl_item.setFont(m_font)
            lbl_item.setForeground(QColor(COLORS["text_primary"]))
            self._table.setItem(idx, 0, lbl_item)

            scheme_item = QTableWidgetItem(str(r["scheme"]).upper())
            scheme_item.setForeground(QColor(COLORS["text_secondary"]))
            self._table.setItem(idx, 1, scheme_item)

            host_item = QTableWidgetItem(r["host"])
            host_item.setFont(m_font)
            host_item.setForeground(QColor(COLORS["text_primary"]))
            self._table.setItem(idx, 2, host_item)

            port_item = QTableWidgetItem(str(r["port"]))
            port_item.setFont(m_font)
            port_item.setForeground(QColor(COLORS["text_secondary"]))
            self._table.setItem(idx, 3, port_item)

            auth_item = QTableWidgetItem(
                status_dot_icon(COLORS["success"] if has_auth else COLORS["text_muted"], 9),
                "Có" if has_auth else "Không",
            )
            auth_item.setForeground(
                QColor(COLORS["success"] if has_auth else COLORS["text_muted"])
            )
            self._table.setItem(idx, 4, auth_item)

            id_item = QTableWidgetItem(r["id"])
            self._table.setItem(idx, 5, id_item)

        self._count_label.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        self._count_label.setText(f"{total} proxy")

    def get_proxy_list(self) -> list[dict[str, Any]]:
        """Return cached proxy list for combo boxes in other tabs."""
        return list(self._proxy_cache)

    def _add_proxies(self) -> None:
        text = self._proxy_input.toPlainText().strip()
        if not text:
            self._count_label.setStyleSheet(f"color: {COLORS['warning']}; font-size: 12px;")
            self._count_label.setText("Vui lòng nhập danh sách proxy trước khi thêm.")
            return

        scheme = self._scheme_combo.currentText().lower()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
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

        if added > 0:
            self._proxy_input.clear()
            self.refresh()

        if errors:
            self._count_label.setStyleSheet(f"color: {COLORS['warning']}; font-size: 12px;")
            self._count_label.setText(f"Đã thêm {added} proxy · Lỗi: {errors[0]}")
            self._count_label.setToolTip("\n".join(errors[:15]))
        elif added > 0:
            self._count_label.setStyleSheet(f"color: {COLORS['success']}; font-size: 12px;")
            self._count_label.setText(f"{len(self._proxy_cache)} proxy (vừa thêm {added})")
            self._count_label.setToolTip("")

    def _delete_selected(self) -> None:
        selected_rows = set(idx.row() for idx in self._table.selectedIndexes())
        if not selected_rows:
            self._count_label.setStyleSheet(f"color: {COLORS['warning']}; font-size: 12px;")
            self._count_label.setText("Hãy chọn ít nhất 1 proxy cần xóa.")
            return

        ids_to_delete: list[str] = []
        refs_to_delete: list[str | None] = []
        for row_idx in selected_rows:
            id_item = self._table.item(row_idx, 5)
            if id_item:
                proxy_id = id_item.text()
                ids_to_delete.append(proxy_id)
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

        delete_errors: list[str] = []
        for proxy_id, secret_ref in zip(ids_to_delete, refs_to_delete):
            try:
                with self._db.transaction(self._owner) as txn:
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
                if secret_ref:
                    delete_secret(self._owner, "proxy_secret", secret_ref)
            except Exception as e:
                delete_errors.append(f"{proxy_id}: {e}")

        self.refresh()
        if delete_errors:
            self._count_label.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
            self._count_label.setText(f"Lỗi xóa proxy: {delete_errors[0]}")
