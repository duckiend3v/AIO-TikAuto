"""Compact Linear-style KPI metric tile widget."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from tikauto.ui.icons import status_dot_icon


class MetricTile(QFrame):
    """Minimal KPI tile displaying a caption (with optional dot) and a crisp numeric value."""

    def __init__(
        self,
        label: str,
        value: str = "0",
        dot_color: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("metric-tile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 11)
        layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        if dot_color:
            dot = QLabel()
            dot.setPixmap(status_dot_icon(dot_color, 9).pixmap(9, 9))
            dot.setFixedSize(10, 10)
            top_row.addWidget(dot)

        self._label = QLabel(label)
        self._label.setObjectName("metric-label")
        top_row.addWidget(self._label)
        top_row.addStretch()
        layout.addLayout(top_row)

        self._value = QLabel(value)
        self._value.setObjectName("metric-value")
        self._value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._value)

    def set_value(self, value: str | int) -> None:
        self._value.setText(str(value))

    def set_label(self, label: str) -> None:
        self._label.setText(label)
