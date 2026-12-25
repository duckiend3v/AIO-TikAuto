"""Raycast-style Ctrl+K Command Palette dialog for fast navigation and actions."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tikauto.ui.icons import icon
from tikauto.ui.theme import COLORS


@dataclass(slots=True)
class CommandItem:
    id: str
    title: str
    category: str
    icon_name: str
    callback: Callable[[], None]
    shortcut: str = ""
    keywords: str = ""


class CommandPaletteDialog(QDialog):
    """Keyboard-first command palette inspired by Raycast & Linear Cmd+K."""

    def __init__(
        self,
        commands: list[CommandItem],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._commands = commands
        self._selected_callback: Callable[[], None] | None = None
        self.setWindowTitle("Bảng lệnh nhanh")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(560, 380)
        self._build_ui()
        self._populate("")

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        frame = QFrame()
        frame.setObjectName("palette-frame")
        vbox = QVBoxLayout(frame)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # Search bar
        search_row = QHBoxLayout()
        search_row.setContentsMargins(14, 4, 14, 4)
        search_row.setSpacing(8)
        search_icon = QLabel()
        search_icon.setPixmap(icon("search", COLORS["text_muted"], 15).pixmap(15, 15))
        search_icon.setFixedSize(16, 16)
        search_row.addWidget(search_icon)

        self._search = QLineEdit()
        self._search.setObjectName("palette-search")
        self._search.setPlaceholderText("Tìm màn hình hoặc thao tác nhanh…")
        self._search.textChanged.connect(self._populate)
        self._search.installEventFilter(self)
        search_row.addWidget(self._search, 1)

        esc_hint = QLabel("ESC")
        esc_hint.setObjectName("kbd-hint")
        search_row.addWidget(esc_hint)

        search_wrap = QWidget()
        search_wrap.setLayout(search_row)
        search_wrap.setStyleSheet(f"border-bottom: 1px solid {COLORS['border_subtle']};")
        self._search.setStyleSheet("border: none; background: transparent;")
        vbox.addWidget(search_wrap)

        # Results list
        self._list = QListWidget()
        self._list.setObjectName("palette-list")
        self._list.setIconSize(QSize(15, 15))
        self._list.itemActivated.connect(self._activate_item)
        self._list.itemClicked.connect(self._activate_item)
        vbox.addWidget(self._list, 1)

        # Footer hints
        footer = QFrame()
        footer.setObjectName("palette-footer")
        footer.setStyleSheet(
            f"QFrame#palette-footer {{"
            f"background-color: {COLORS['bg_canvas']}; "
            f"border-top: 1px solid {COLORS['border_subtle']}; "
            "border-bottom-left-radius: 8px; border-bottom-right-radius: 8px;}"
        )
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(14, 6, 14, 6)
        f_layout.setSpacing(12)
        hint = QLabel("↑↓ Di chuyển   ·   Enter Thực thi   ·   Esc Đóng")
        hint.setObjectName("muted")
        f_layout.addWidget(hint)
        f_layout.addStretch()
        vbox.addWidget(footer)

        outer.addWidget(frame)
        self._search.setFocus()

    def _populate(self, query: str) -> None:
        self._list.clear()
        q = query.strip().lower()
        for cmd in self._commands:
            haystack = f"{cmd.title} {cmd.category} {cmd.keywords}".lower()
            if q and q not in haystack:
                continue
            label = f"{cmd.category}  ·  {cmd.title}"
            if cmd.shortcut:
                label += f"    [{cmd.shortcut}]"
            item = QListWidgetItem(icon(cmd.icon_name, COLORS["text_secondary"], 15), label)
            item.setData(Qt.ItemDataRole.UserRole, cmd)
            self._list.addItem(item)

        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _activate_item(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        cmd = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(cmd, CommandItem):
            self._selected_callback = cmd.callback
            self.accept()

    def execute_selected(self) -> None:
        if self._selected_callback is not None:
            self._selected_callback()

    def eventFilter(self, obj: object, event: QEvent) -> bool:
        if obj is self._search and event.type() == QEvent.Type.KeyPress:
            key_event = event  # type: ignore[assignment]
            assert isinstance(key_event, QKeyEvent)
            key = key_event.key()
            if key == Qt.Key.Key_Down:
                row = self._list.currentRow()
                if row + 1 < self._list.count():
                    self._list.setCurrentRow(row + 1)
                return True
            if key == Qt.Key.Key_Up:
                row = self._list.currentRow()
                if row > 0:
                    self._list.setCurrentRow(row - 1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._activate_item(self._list.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)
