"""Non-blocking bottom-right toast banner for subtle feedback."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from tikauto.ui.icons import status_dot_icon
from tikauto.ui.theme import COLORS

_LEVEL_COLOR = {
    "info": COLORS["info"],
    "success": COLORS["success"],
    "warning": COLORS["warning"],
    "error": COLORS["danger"],
}


class ToastBanner(QFrame):
    """Lightweight non-blocking toast anchored to bottom-right of parent window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast-banner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.hide()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 14, 8)
        layout.setSpacing(8)

        self._dot = QLabel()
        self._dot.setFixedSize(10, 10)
        layout.addWidget(self._dot)

        self._text = QLabel("")
        self._text.setWordWrap(False)
        layout.addWidget(self._text)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, level: str = "info", duration_ms: int = 3200) -> None:
        color = _LEVEL_COLOR.get(level, COLORS["info"])
        self._dot.setPixmap(status_dot_icon(color, 9).pixmap(9, 9))
        self._text.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            margin_x = 18
            margin_y = 18
            x = max(12, parent.width() - self.width() - margin_x)
            y = max(12, parent.height() - self.height() - margin_y)
            self.move(x, y)
        self.show()
        self.raise_()
        self._timer.start(duration_ms)
