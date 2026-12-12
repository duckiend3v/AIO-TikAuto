"""Collected Targets Tab — filterable table, deduplicated browse, CSV & XLSX export, bulk delete."""
from __future__ import annotations

import csv
import json
import re
import zipfile
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from PyQt6.QtCore import QDate, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tikauto.infrastructure.database import LocalDatabase, get_database

_INVALID_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_EXPORT_HEADERS = [
    "Username / UID",
    "Tên hiển thị",
    "Nguồn quét",
    "Link hồ sơ",
    "Thời gian thu thập",
    "Metadata",
]


def _sanitize_xml_text(value: Any) -> str:
    """Strip characters disallowed in XML 1.0 before writing spreadsheet strings."""
    return _INVALID_XML_CHARS_RE.sub("", str(value or ""))


def _col_index_to_letter(idx: int) -> str:
    """Convert 1-based column index to Excel column letters (e.g., 1 -> A, 27 -> AA)."""
    letters: list[str] = []
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def write_xlsx_file(path: str | Path, headers: list[str], rows: list[list[str]]) -> None:
    """
    Export tabular data to a standard .xlsx (OOXML) workbook.
    Uses openpyxl when installed; otherwise generates a valid OOXML ZIP archive natively.
    """
    out_path = Path(path)
    try:
        import openpyxl  # type: ignore[import-not-found]
        from openpyxl.styles import Font  # type: ignore[import-not-found]

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "CollectedTargets"
        ws.append(headers)
        bold_font = Font(bold=True)
        for col_i in range(1, len(headers) + 1):
            ws.cell(row=1, column=col_i).font = bold_font
        for row in rows:
            ws.append([_sanitize_xml_text(cell) for cell in row])
        for col_i, header in enumerate(headers, start=1):
            col_letter = _col_index_to_letter(col_i)
            max_len = max([len(header), *(len(str(r[col_i - 1])) for r in rows[:200])])
            ws.column_dimensions[col_letter].width = min(60, max(16, max_len + 4))
        wb.save(out_path)
        return
    except ImportError:
        pass

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="CollectedTargets" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font>'
        "</fonts>"
        '<fills count="2">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        "</fills>"
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        "</cellXfs>"
        "</styleSheet>"
    )

    all_rows = [headers, *rows]
    sheet_rows_xml: list[str] = []
    for row_idx, row_values in enumerate(all_rows, start=1):
        style_attr = ' s="1"' if row_idx == 1 else ""
        cells_xml: list[str] = []
        for col_idx, raw_val in enumerate(row_values, start=1):
            ref = f"{_col_index_to_letter(col_idx)}{row_idx}"
            clean = xml_escape(_sanitize_xml_text(raw_val))
            cells_xml.append(
                f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{clean}</t></is></c>'
            )
        sheet_rows_xml.append(f'<row r="{row_idx}">{"".join(cells_xml)}</row>')

    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate((22, 24, 26, 36, 22, 42), start=1)
    )
    sheet1_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<cols>{cols_xml}</cols>"
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        "</worksheet>"
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml.encode("utf-8"))
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml.encode("utf-8"))


class CollectedTab(QWidget):
    """Tab displaying crawled TikTok targets with search, source/date filters, export, and bulk delete."""

    def __init__(
        self,
        owner_user_id: str,
        db: LocalDatabase | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._owner = owner_user_id
        self._db = db or get_database()
        self._rows: list[dict[str, Any]] = []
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
            QLineEdit, QDateEdit {
                min-height: 32px;
                padding: 0 10px;
                border: 1px solid #d8deea;
                border-radius: 6px;
                background-color: #ffffff;
                color: #1d2640;
                font-size: 13px;
            }
            QLineEdit:focus, QDateEdit:focus { border-color: #5145ce; }
            QDateEdit:disabled { background-color: #f4f6fa; color: #8c96ab; }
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
            QCheckBox { color: #1d2640; font-size: 13px; spacing: 6px; }
            QPushButton {
                min-height: 34px;
                padding: 0 14px;
                border-radius: 6px;
                border: 1px solid #d8deea;
                background: white;
                color: #33405a;
                font-size: 13px;
            }
            QPushButton:hover { background: #f2f0ff; }
            QPushButton#primary { background: #5145ce; color: white; border: none; font-weight: 700; }
            QPushButton#primary:hover { background: #4034b3; }
            QPushButton#success { color: #15803d; border-color: #bbf7d0; background: #f0fdf4; font-weight: 600; }
            QPushButton#success:hover { background: #dcfce7; }
            QPushButton#danger { color: #a52a43; border-color: #f0d2d9; background: white; }
            QPushButton#danger:hover { background: #fdf0f3; }
            QFrame#card { background: white; border: 1px solid #e2e6ef; border-radius: 12px; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(20, 18, 20, 18)
        inner.setSpacing(12)

        # Header Row
        header_row = QHBoxLayout()
        title = QLabel("Dữ liệu Thu thập")
        title.setObjectName("title")
        header_row.addWidget(title)
        header_row.addStretch()

        refresh_btn = QPushButton("🔄 Tải lại")
        refresh_btn.clicked.connect(self.refresh)
        header_row.addWidget(refresh_btn)
        inner.addLayout(header_row)

        # Filter Toolbar
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Tìm kiếm Username, Tên hiển thị, Nguồn hoặc Metadata…")
        self._search_input.returnPressed.connect(self.refresh)
        filter_row.addWidget(self._search_input, 2)

        filter_row.addWidget(QLabel("Nguồn:"))
        self._source_combo = QComboBox()
        self._source_combo.setMinimumWidth(190)
        self._source_combo.addItem("Tất cả nguồn", "")
        self._source_combo.currentIndexChanged.connect(self.refresh)
        filter_row.addWidget(self._source_combo, 1)

        self._date_filter_cb = QCheckBox("Ngày quét:")
        self._date_filter_cb.toggled.connect(self._on_date_toggle)
        filter_row.addWidget(self._date_filter_cb)

        self._date_edit = QDateEdit()
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setDisplayFormat("yyyy-MM-dd")
        self._date_edit.setDate(QDate.currentDate())
        self._date_edit.setEnabled(False)
        self._date_edit.dateChanged.connect(lambda _: self.refresh() if self._date_filter_cb.isChecked() else None)
        filter_row.addWidget(self._date_edit)

        filter_btn = QPushButton("🔍 Lọc")
        filter_btn.setObjectName("primary")
        filter_btn.clicked.connect(self.refresh)
        filter_row.addWidget(filter_btn)

        reset_btn = QPushButton("Đặt lại")
        reset_btn.clicked.connect(self._reset_filters)
        filter_row.addWidget(reset_btn)

        inner.addLayout(filter_row)

        # Targets Table
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(_EXPORT_HEADERS)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.verticalHeader().setVisible(False)

        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)  # Username / UID
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)      # Tên hiển thị
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)  # Nguồn quét
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)      # Link hồ sơ
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)  # Thời gian
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)      # Metadata

        self._table.setColumnWidth(0, 155)
        self._table.setColumnWidth(2, 185)
        self._table.setColumnWidth(4, 155)
        inner.addWidget(self._table, 1)

        # Bottom Actions Row
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._count_label = QLabel("Hiển thị 0 mục tiêu")
        self._count_label.setObjectName("muted")
        actions.addWidget(self._count_label)
        actions.addStretch()

        export_csv_btn = QPushButton("📥 Xuất CSV")
        export_csv_btn.clicked.connect(self._export_csv)
        actions.addWidget(export_csv_btn)

        export_xlsx_btn = QPushButton("📊 Xuất Excel (.xlsx)")
        export_xlsx_btn.setObjectName("success")
        export_xlsx_btn.clicked.connect(self._export_excel)
        actions.addWidget(export_xlsx_btn)

        delete_sel_btn = QPushButton("🗑 Xóa mục đã chọn")
        delete_sel_btn.setObjectName("danger")
        delete_sel_btn.clicked.connect(self._delete_selected)
        actions.addWidget(delete_sel_btn)

        delete_filtered_btn = QPushButton("🧹 Xóa toàn bộ dữ liệu lọc")
        delete_filtered_btn.setObjectName("danger")
        delete_filtered_btn.clicked.connect(self._delete_filtered)
        actions.addWidget(delete_filtered_btn)

        inner.addLayout(actions)
        layout.addWidget(card)

    # ------------------------------------------------------------------
    # Query & Filtering
    # ------------------------------------------------------------------

    def _build_filter_query(self) -> tuple[str, dict[str, Any]]:
        """Build parameterized owner-scoped WHERE clause matching UI filter state."""
        clauses = ["owner_user_id = :owner_user_id"]
        params: dict[str, Any] = {"owner_user_id": self._owner}

        keyword = self._search_input.text().strip()
        if keyword:
            clauses.append(
                "("
                "LOWER(external_id) LIKE :kw OR "
                "LOWER(COALESCE(display_name, '')) LIKE :kw OR "
                "LOWER(source) LIKE :kw OR "
                "LOWER(COALESCE(metadata_json, '')) LIKE :kw"
                ")"
            )
            params["kw"] = f"%{keyword.lower()}%"

        selected_source = str(self._source_combo.currentData() or "")
        if selected_source:
            clauses.append("source = :source")
            params["source"] = selected_source

        if self._date_filter_cb.isChecked():
            qdate = self._date_edit.date()
            local_tz = datetime.now().astimezone().tzinfo or UTC
            start_local = datetime.combine(qdate.toPyDate(), time.min, tzinfo=local_tz)
            end_local = start_local + timedelta(days=1)
            params["date_start"] = start_local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
            params["date_end"] = end_local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%fZ")
            clauses.append("collected_at >= :date_start AND collected_at < :date_end")

        return " AND ".join(clauses), params

    def _reload_source_choices(self) -> None:
        """Populate distinct sources dropdown while keeping current selection."""
        current_source = str(self._source_combo.currentData() or "")
        conn = self._db.connect()
        try:
            sources = [
                r[0]
                for r in conn.execute(
                    """
                    SELECT DISTINCT source
                    FROM collected_targets
                    WHERE owner_user_id = ?
                    ORDER BY source ASC
                    """,
                    (self._owner,),
                ).fetchall()
                if r[0]
            ]
        finally:
            conn.close()

        self._source_combo.blockSignals(True)
        self._source_combo.clear()
        self._source_combo.addItem("Tất cả nguồn", "")
        for src in sources:
            self._source_combo.addItem(src, src)
        idx = self._source_combo.findData(current_source)
        self._source_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._source_combo.blockSignals(False)

    def refresh(self) -> None:
        """Reload source list and filtered rows from SQLite."""
        self._reload_source_choices()
        where_sql, params = self._build_filter_query()

        conn = self._db.connect()
        try:
            total_row = conn.execute(
                "SELECT COUNT(*) FROM collected_targets WHERE owner_user_id = ?",
                (self._owner,),
            ).fetchone()
            total_count = int(total_row[0]) if total_row else 0

            rows = conn.execute(
                f"""
                SELECT id, external_id, source, display_name, profile_url, metadata_json, collected_at
                FROM collected_targets
                WHERE {where_sql}
                ORDER BY collected_at DESC
                LIMIT 2000
                """,
                params,
            ).fetchall()
        finally:
            conn.close()

        self._rows = [dict(r) for r in rows]
        self._render_table()
        self._count_label.setText(
            f"Hiển thị {len(self._rows)} mục tiêu (Tổng kho: {total_count})"
        )

    def _render_table(self) -> None:
        self._table.setRowCount(len(self._rows))
        for row_idx, record in enumerate(self._rows):
            ext_id = str(record.get("external_id") or "")
            display_name = str(record.get("display_name") or "")
            source = str(record.get("source") or "")
            profile_url = str(record.get("profile_url") or "")
            collected_str = self._format_timestamp(record.get("collected_at"))
            meta_pretty, meta_raw = self._format_metadata(record.get("metadata_json"))

            values = [ext_id, display_name, source, profile_url, collected_str, meta_pretty]
            for col_idx, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setForeground(QColor("#1d2640"))
                if col_idx == 0:
                    item.setData(Qt.ItemDataRole.UserRole, record["id"])
                if col_idx == 4:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setToolTip(meta_raw if col_idx == 5 else text)
                self._table.setItem(row_idx, col_idx, item)

    # ------------------------------------------------------------------
    # Actions & Handlers
    # ------------------------------------------------------------------

    def _on_date_toggle(self, checked: bool) -> None:
        self._date_edit.setEnabled(checked)
        self.refresh()

    def _reset_filters(self) -> None:
        self._search_input.blockSignals(True)
        self._source_combo.blockSignals(True)
        self._date_filter_cb.blockSignals(True)
        self._search_input.clear()
        self._source_combo.setCurrentIndex(0)
        self._date_filter_cb.setChecked(False)
        self._date_edit.setEnabled(False)
        self._search_input.blockSignals(False)
        self._source_combo.blockSignals(False)
        self._date_filter_cb.blockSignals(False)
        self.refresh()

    def _rows_for_export(self) -> list[list[str]]:
        exported: list[list[str]] = []
        for record in self._rows:
            meta_pretty, _ = self._format_metadata(record.get("metadata_json"))
            exported.append([
                str(record.get("external_id") or ""),
                str(record.get("display_name") or ""),
                str(record.get("source") or ""),
                str(record.get("profile_url") or ""),
                self._format_timestamp(record.get("collected_at")),
                meta_pretty,
            ])
        return exported

    def _export_csv(self) -> None:
        if not self._rows:
            QMessageBox.information(self, "Không có dữ liệu", "Không có mục tiêu nào để xuất CSV.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Xuất dữ liệu ra CSV",
            "tikauto_collected_targets.csv",
            "CSV files (*.csv);;All files (*.*)",
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(_EXPORT_HEADERS)
                writer.writerows(self._rows_for_export())
            QMessageBox.information(
                self, "Xuất CSV thành công", f"Đã xuất {len(self._rows)} mục tiêu ra file:\n{path}"
            )
        except OSError as exc:
            QMessageBox.critical(self, "Lỗi xuất CSV", f"Không thể ghi file:\n{exc}")

    def _export_excel(self) -> None:
        if not self._rows:
            QMessageBox.information(self, "Không có dữ liệu", "Không có mục tiêu nào để xuất Excel.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Xuất dữ liệu ra Excel",
            "tikauto_collected_targets.xlsx",
            "Excel files (*.xlsx);;All files (*.*)",
        )
        if not path:
            return
        try:
            write_xlsx_file(path, _EXPORT_HEADERS, self._rows_for_export())
            QMessageBox.information(
                self, "Xuất Excel thành công", f"Đã xuất {len(self._rows)} mục tiêu ra file:\n{path}"
            )
        except OSError as exc:
            QMessageBox.critical(self, "Lỗi xuất Excel", f"Không thể ghi file Excel:\n{exc}")

    def _delete_selected(self) -> None:
        row_indices = sorted({item.row() for item in self._table.selectedItems()})
        if not row_indices:
            QMessageBox.information(self, "Chưa chọn", "Vui lòng chọn ít nhất một dòng cần xóa.")
            return

        target_ids: list[str] = []
        for r in row_indices:
            first_item = self._table.item(r, 0)
            if first_item is not None:
                rec_id = first_item.data(Qt.ItemDataRole.UserRole)
                if rec_id:
                    target_ids.append(str(rec_id))

        if not target_ids:
            return

        confirm = QMessageBox.question(
            self,
            "Xác nhận xóa",
            f"Bạn có chắc muốn xóa {len(target_ids)} mục tiêu đã chọn?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        with self._db.transaction(self._owner) as txn:
            for tid in target_ids:
                txn.execute(
                    "DELETE FROM collected_targets WHERE id = :id AND owner_user_id = :owner_user_id",
                    {"id": tid, "owner_user_id": self._owner},
                )
        self.refresh()

    def _delete_filtered(self) -> None:
        if not self._rows:
            QMessageBox.information(self, "Trống", "Không có dữ liệu khớp bộ lọc để xóa.")
            return

        where_sql, params = self._build_filter_query()
        conn = self._db.connect()
        try:
            cnt_row = conn.execute(
                f"SELECT COUNT(*) FROM collected_targets WHERE {where_sql}",
                params,
            ).fetchone()
            match_count = int(cnt_row[0]) if cnt_row else 0
        finally:
            conn.close()

        confirm = QMessageBox.question(
            self,
            "Xác nhận xóa dữ liệu lọc",
            f"Bạn có chắc muốn xóa toàn bộ {match_count} mục tiêu đang khớp bộ lọc hiện tại?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        with self._db.transaction(self._owner) as txn:
            txn.execute(f"DELETE FROM collected_targets WHERE {where_sql}", params)
        self.refresh()

    # ------------------------------------------------------------------
    # Formatting Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_timestamp(raw: object) -> str:
        if not isinstance(raw, str) or not raw:
            return "—"
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            return raw[:19].replace("T", " ")

    @staticmethod
    def _format_metadata(raw: object) -> tuple[str, str]:
        if not isinstance(raw, str) or not raw.strip():
            return "", "{}"
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            return raw, raw
        if not isinstance(parsed, dict) or not parsed:
            return "", "{}"
        summary_parts: list[str] = []
        for k, v in parsed.items():
            if v in (None, ""):
                continue
            summary_parts.append(f"{k}: {v}")
        pretty = " | ".join(summary_parts)
        return pretty, json.dumps(parsed, ensure_ascii=False, indent=2)
