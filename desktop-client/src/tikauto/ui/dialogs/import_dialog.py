"""Bulk import dialog with preview table and column mapping."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import QSize, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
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
    parse_text,
)
from tikauto.ui.icons import icon, status_dot_icon
from tikauto.ui.theme import COLORS, mono_font

_STATUS_COLORS = {
    RowStatus.OK: COLORS["success"],
    RowStatus.DUPLICATE: COLORS["warning"],
    RowStatus.FORMAT_ERROR: COLORS["danger"],
    RowStatus.AMBIGUOUS: "#FB923C",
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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        title = QLabel("Nhập tài khoản hàng loạt")
        title.setObjectName("page-title")
        layout.addWidget(title)

        hint = QLabel(
            "Dán nội dung vào khung bên dưới hoặc chọn file .txt / .csv. "
            "Mỗi dòng là một tài khoản. Các cột phân cách bằng | hoặc Tab."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Input area
        input_row = QHBoxLayout()
        self._text_input = QTextEdit()
        self._text_input.setFont(mono_font(9))
        self._text_input.setPlaceholderText(
            "UID|Password|2FA|Cookie|Email|PassMail|Proxy\n"
            "12345678|mypass123|JBSWY3DPEHPK3PXP|cookie_data|user@mail.com|mailpass|http://1.2.3.4:8080"
        )
        self._text_input.setMaximumHeight(132)
        input_row.addWidget(self._text_input, 1)

        btn_col = QVBoxLayout()
        self._file_button = QPushButton("Chọn file…")
        self._file_button.setIcon(icon("folder_open", COLORS["text_secondary"], 13))
        self._file_button.setIconSize(QSize(13, 13))
        self._file_button.clicked.connect(self._open_file)
        self._parse_button = QPushButton("Phân tích")
        self._parse_button.setObjectName("primary")
        self._parse_button.setIcon(icon("sliders", "#FFFFFF", 13))
        self._parse_button.setIconSize(QSize(13, 13))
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
        mapping_label.setObjectName("section-title")
        self._mapping_row.addWidget(mapping_label)
        self._mapping_container = QHBoxLayout()
        self._mapping_hint = QLabel("(Dán dữ liệu và nhấn 'Phân tích' để hệ thống tự động nhận diện cột)")
        self._mapping_hint.setStyleSheet(f"color: {COLORS['text_muted']}; font-style: italic;")
        self._mapping_container.addWidget(self._mapping_hint)
        self._mapping_row.addLayout(self._mapping_container, 1)
        self._remap_button = QPushButton("Áp dụng lại")
        self._remap_button.clicked.connect(self._reparse_with_mapping)
        self._remap_button.setVisible(False)
        self._mapping_row.addWidget(self._remap_button)
        layout.addLayout(self._mapping_row)

        # Summary
        self._summary_label = QLabel("")
        self._summary_label.setObjectName("section-title")
        layout.addWidget(self._summary_label)

        # Preview table
        self._table = QTableWidget()
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(32)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table, 1)

        # Action buttons
        actions = QHBoxLayout()
        actions.addStretch()
        self._cancel_button = QPushButton("Hủy")
        self._cancel_button.clicked.connect(self.reject)
        self._import_button = QPushButton("Nhập tài khoản")
        self._import_button.setObjectName("primary")
        self._import_button.setIcon(icon("plus", "#FFFFFF", 13))
        self._import_button.setIconSize(QSize(13, 13))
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

        # Summary text (plain text, zero emojis)
        self._summary_label.setText(
            f"Tổng: {len(preview.rows)} dòng  ·  "
            f"Hợp lệ: {preview.total_ok}  ·  "
            f"Trùng: {preview.total_duplicate}  ·  "
            f"Lỗi: {preview.total_error}  ·  "
            f"Mơ hồ: {preview.total_ambiguous}"
        )

        # Table
        col_names = [_COLUMN_DISPLAY.get(k, str(k)) for k in preview.column_mapping]
        headers = ["#", "Trạng thái", "Chi tiết"] + col_names
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        self._table.setRowCount(len(preview.rows))

        m_font = mono_font(9)
        for row_idx, row in enumerate(preview.rows):
            dot_color = _STATUS_COLORS.get(row.status, COLORS["text_muted"])
            items = [
                str(row.line_number),
                _STATUS_LABELS.get(row.status, "?"),
                row.status_detail,
            ]
            for kind in preview.column_mapping:
                val = row.values.get(kind, "")
                if kind in {ColumnKind.PASS, ColumnKind.COOKIE, ColumnKind.PASSMAIL,
                            ColumnKind.OAUTH2} and val:
                    val = val[:3] + "•" * max(0, len(val) - 3)
                items.append(val)

            for col_idx, text in enumerate(items):
                item = QTableWidgetItem(text)
                if col_idx == 1:
                    item.setIcon(status_dot_icon(dot_color, 9))
                    item.setForeground(QColor(dot_color))
                elif col_idx == 0:
                    item.setFont(m_font)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor(COLORS["text_muted"]))
                else:
                    item.setForeground(QColor(COLORS["text_primary"]))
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
