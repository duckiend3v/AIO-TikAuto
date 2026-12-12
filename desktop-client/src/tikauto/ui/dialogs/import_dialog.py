"""Bulk import dialog with preview table and column mapping."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from tikauto.core.accounts.importer import (
    ColumnKind,
    ImportPreview,
    ImportResult,
    RowStatus,
    commit_import,
    parse_file,
    parse_text,
)

_STATUS_COLORS = {
    RowStatus.OK: QColor("#d4edda"),
    RowStatus.DUPLICATE: QColor("#fff3cd"),
    RowStatus.FORMAT_ERROR: QColor("#f8d7da"),
    RowStatus.AMBIGUOUS: QColor("#ffe8cc"),
}
_STATUS_LABELS = {
    RowStatus.OK: "OK",
    RowStatus.DUPLICATE: "Trùng",
    RowStatus.FORMAT_ERROR: "Lỗi",
    RowStatus.AMBIGUOUS: "Mơ hồ",
}

_COLUMN_DISPLAY = {
    ColumnKind.UID: "UID",
    ColumnKind.PASS: "Mật khẩu",
    ColumnKind.TWO_FA: "2FA",
    ColumnKind.COOKIE: "Cookie",
    ColumnKind.EMAIL: "Email",
    ColumnKind.PASSMAIL: "Mật khẩu Email",
    ColumnKind.PROXY: "Proxy",
    ColumnKind.OAUTH2: "OAuth2",
    ColumnKind.USERNAME: "Tên hiển thị",
    ColumnKind.COUNTRY: "Quốc gia",
    ColumnKind.IGNORE: "— Bỏ qua —",
}


class _ImportWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(
        self, preview: ImportPreview, owner_user_id: str, max_accounts: int
    ) -> None:
        super().__init__()
        self._preview = preview
        self._owner = owner_user_id
        self._max = max_accounts

    def run(self) -> None:
        result = commit_import(self._preview, self._owner, self._max)
        self.finished.emit(result)


class ImportDialog(QDialog):
    """Modal dialog for bulk account import with preview and column mapping."""

    import_completed = pyqtSignal(int)  # number of accounts imported

    def __init__(
        self,
        owner_user_id: str,
        max_accounts: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._owner = owner_user_id
        self._max_accounts = max_accounts
        self._preview: ImportPreview | None = None
        self._worker: _ImportWorker | None = None
        self.setWindowTitle("Nhập tài khoản hàng loạt")
        self.setMinimumSize(900, 620)
        self.resize(1050, 700)
        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QDialog { background: #f3f5fb; }
            QLabel { color: #1d2640; font-size: 13px; }
            QLabel#title { font-size: 17px; font-weight: 700; color: #1d2640; }
            QLabel#summary { color: #3d4a63; font-weight: 600; }
            QTextEdit { font-family: 'Consolas', 'Courier New', monospace; font-size: 13px;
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
                padding: 6px 8px;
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
            QComboBox {
                min-height: 30px;
                padding: 0 8px;
                border: 1px solid #d8deea;
                border-radius: 5px;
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
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        title = QLabel("Nhập tài khoản hàng loạt")
        title.setObjectName("title")
        layout.addWidget(title)

        hint = QLabel(
            "Dán nội dung vào khung bên dưới hoặc chọn file .txt / .csv. "
            "Mỗi dòng là một tài khoản. Các cột phân cách bằng | hoặc Tab."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Input area
        input_row = QHBoxLayout()
        self._text_input = QTextEdit()
        self._text_input.setPlaceholderText(
            "UID|Password|2FA|Cookie|Email|PassMail|Proxy\n"
            "12345678|mypass123|JBSWY3DPEHPK3PXP|cookie_data|user@mail.com|mailpass|http://1.2.3.4:8080"
        )
        self._text_input.setMaximumHeight(140)
        input_row.addWidget(self._text_input, 1)

        btn_col = QVBoxLayout()
        self._file_button = QPushButton("📂 Chọn file…")
        self._file_button.clicked.connect(self._open_file)
        self._parse_button = QPushButton("Phân tích")
        self._parse_button.setObjectName("primary")
        self._parse_button.clicked.connect(self._parse)
        btn_col.addWidget(self._file_button)
        btn_col.addWidget(self._parse_button)
        btn_col.addStretch()
        input_row.addLayout(btn_col)
        layout.addLayout(input_row)

        # Column mapping row
        self._mapping_row = QHBoxLayout()
        self._mapping_combos: list[QComboBox] = []
        mapping_label = QLabel("Ánh xạ cột:")
        mapping_label.setStyleSheet("font-weight: 700; color: #1d2640;")
        self._mapping_row.addWidget(mapping_label)
        self._mapping_container = QHBoxLayout()
        self._mapping_hint = QLabel("(Dán dữ liệu và nhấn nút 'Phân tích' ở trên để hệ thống tự động gán các cột)")
        self._mapping_hint.setStyleSheet("color: #66718a; font-style: italic;")
        self._mapping_container.addWidget(self._mapping_hint)
        self._mapping_row.addLayout(self._mapping_container, 1)
        self._remap_button = QPushButton("Áp dụng lại")
        self._remap_button.clicked.connect(self._reparse_with_mapping)
        self._remap_button.setVisible(False)
        self._mapping_row.addWidget(self._remap_button)
        layout.addLayout(self._mapping_row)

        # Summary
        self._summary_label = QLabel("")
        self._summary_label.setObjectName("summary")
        layout.addWidget(self._summary_label)

        # Preview table
        self._table = QTableWidget()
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table, 1)

        # Action buttons
        actions = QHBoxLayout()
        actions.addStretch()
        self._cancel_button = QPushButton("Hủy")
        self._cancel_button.clicked.connect(self.reject)
        self._import_button = QPushButton("Nhập tài khoản")
        self._import_button.setObjectName("primary")
        self._import_button.setEnabled(False)
        self._import_button.clicked.connect(self._do_import)
        actions.addWidget(self._cancel_button)
        actions.addWidget(self._import_button)
        layout.addLayout(actions)

    def _open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn file tài khoản", "",
            "Text files (*.txt);;CSV files (*.csv);;All files (*.*)",
        )
        if path:
            try:
                text = Path(path).read_text(encoding="utf-8-sig")
                self._text_input.setPlainText(text)
                self._parse()
            except Exception as e:
                QMessageBox.warning(self, "Lỗi đọc file", f"Không thể đọc file:\n{e}")

    def _parse(self) -> None:
        text = self._text_input.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "Trống", "Vui lòng nhập hoặc dán dữ liệu tài khoản.")
            return

        # Use current mapping if already set, else auto-detect
        mapping = None
        if self._mapping_combos:
            mapping = [combo.currentData() for combo in self._mapping_combos]

        self._preview = parse_text(text, self._owner, column_mapping=mapping)
        self._show_preview()

    def _reparse_with_mapping(self) -> None:
        if not self._mapping_combos:
            return
        mapping = [combo.currentData() for combo in self._mapping_combos]
        text = self._text_input.toPlainText().strip()
        if not text:
            return
        self._preview = parse_text(text, self._owner, column_mapping=mapping)
        self._show_preview()

    def _show_preview(self) -> None:
        preview = self._preview
        if not preview:
            return

        # Build column mapping dropdowns
        self._clear_mapping_combos()
        self._mapping_hint.setVisible(False)
        for idx, kind in enumerate(preview.column_mapping):
            combo = QComboBox()
            combo.setMinimumWidth(90)
            for ck in ColumnKind:
                combo.addItem(_COLUMN_DISPLAY[ck], ck)
            combo.setCurrentIndex(list(ColumnKind).index(kind))
            self._mapping_combos.append(combo)
            self._mapping_container.addWidget(combo)
        self._remap_button.setVisible(True)

        # Summary text
        self._summary_label.setText(
            f"Tổng: {len(preview.rows)} dòng  ·  "
            f"✅ Hợp lệ: {preview.total_ok}  ·  "
            f"⚠ Trùng: {preview.total_duplicate}  ·  "
            f"❌ Lỗi: {preview.total_error}  ·  "
            f"❓ Mơ hồ: {preview.total_ambiguous}"
        )

        # Table
        col_names = [_COLUMN_DISPLAY.get(k, str(k)) for k in preview.column_mapping]
        headers = ["#", "Trạng thái", "Chi tiết"] + col_names
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        self._table.setRowCount(len(preview.rows))

        for row_idx, row in enumerate(preview.rows):
            bg = _STATUS_COLORS.get(row.status, QColor("white"))
            items = [
                str(row.line_number),
                _STATUS_LABELS.get(row.status, "?"),
                row.status_detail,
            ]
            for kind in preview.column_mapping:
                val = row.values.get(kind, "")
                # Mask secrets in preview
                if kind in {ColumnKind.PASS, ColumnKind.COOKIE, ColumnKind.PASSMAIL,
                            ColumnKind.OAUTH2} and val:
                    val = val[:3] + "•" * max(0, len(val) - 3)
                items.append(val)

            for col_idx, text in enumerate(items):
                item = QTableWidgetItem(text)
                item.setBackground(bg)
                item.setForeground(QColor("#1d2640"))
                if col_idx == 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(row_idx, col_idx, item)

        self._table.resizeColumnsToContents()
        self._table.setColumnWidth(0, 45)
        for c in range(1, self._table.columnCount()):
            if self._table.columnWidth(c) < 100:
                self._table.setColumnWidth(c, 100)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._import_button.setEnabled(preview.total_ok > 0)

    def _clear_mapping_combos(self) -> None:
        for combo in self._mapping_combos:
            self._mapping_container.removeWidget(combo)
            combo.deleteLater()
        self._mapping_combos.clear()

    def _do_import(self) -> None:
        if not self._preview or self._preview.total_ok == 0:
            return
        self._import_button.setEnabled(False)
        self._cancel_button.setEnabled(False)
        self._summary_label.setText("Đang nhập tài khoản…")

        self._worker = _ImportWorker(self._preview, self._owner, self._max_accounts)
        self._worker.finished.connect(self._on_import_done)
        self._worker.start()

    def _on_import_done(self, result: ImportResult) -> None:
        self._import_button.setEnabled(True)
        self._cancel_button.setEnabled(True)

        if result.errors:
            detail = "\n".join(result.errors)
            if result.imported_count > 0:
                QMessageBox.warning(
                    self, "Nhập hoàn tất có cảnh báo",
                    f"Đã nhập {result.imported_count} tài khoản.\n\n{detail}",
                )
            else:
                QMessageBox.critical(self, "Lỗi nhập", detail)
        else:
            QMessageBox.information(
                self, "Thành công",
                f"Đã nhập thành công {result.imported_count} tài khoản.",
            )

        if result.imported_count > 0:
            self.import_completed.emit(result.imported_count)
            self.accept()
