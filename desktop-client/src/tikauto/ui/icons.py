"""Pure PyQt6 QPainter monochrome vector icons & status indicators (zero emojis)."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QStandardPaths, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from tikauto.ui.theme import COLORS

_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}
_DOT_CACHE: dict[tuple[str, int], QIcon] = {}


def ensure_qss_arrow_assets() -> tuple[str, str]:
    """Render tiny anti-aliased chevron PNGs for QSS QComboBox/QSpinBox arrows."""
    base_dir = Path(
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation)
        or "."
    ) / "aio_tikauto_ui_assets"
    base_dir.mkdir(parents=True, exist_ok=True)
    down_path = base_dir / "chevron_down.png"
    up_path = base_dir / "chevron_up.png"

    for path, is_up in ((down_path, False), (up_path, True)):
        pm = QPixmap(12, 12)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(COLORS["text_secondary"]), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if is_up:
            p.drawLine(QPointF(3.0, 7.5), QPointF(6.0, 4.5))
            p.drawLine(QPointF(6.0, 4.5), QPointF(9.0, 7.5))
        else:
            p.drawLine(QPointF(3.0, 4.5), QPointF(6.0, 7.5))
            p.drawLine(QPointF(6.0, 7.5), QPointF(9.0, 4.5))
        p.end()
        pm.save(str(path), "PNG")

    return down_path.as_posix(), up_path.as_posix()


def make_brand_pixmap(size: int = 28) -> QPixmap:
    """Render minimalist Linear-style square indigo brand mark with inner diamond."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
    radius = max(5.0, size * 0.22)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(COLORS["accent"]))
    painter.drawRoundedRect(rect, radius, radius)

    cx = size / 2.0
    cy = size / 2.0
    d = size * 0.26
    diamond = QPainterPath()
    diamond.moveTo(cx, cy - d)
    diamond.lineTo(cx + d, cy)
    diamond.lineTo(cx, cy + d)
    diamond.lineTo(cx - d, cy)
    diamond.closeSubpath()
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawPath(diamond)
    painter.end()
    return pm


def status_dot_icon(color_hex: str, size: int = 10) -> QIcon:
    """Render a crisp anti-aliased status dot icon for tables and badges."""
    key = (color_hex, size)
    cached = _DOT_CACHE.get(key)
    if cached is not None:
        return cached

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    margin = max(1.5, size * 0.16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color_hex))
    painter.drawEllipse(QRectF(margin, margin, size - 2 * margin, size - 2 * margin))
    painter.end()

    qicon = QIcon(pm)
    _DOT_CACHE[key] = qicon
    return qicon


def icon(name: str, color: str | None = None, size: int = 16) -> QIcon:
    """Return a cached vector QIcon rendered in a consistent 1.5px stroke style."""
    stroke = color or COLORS["text_secondary"]
    key = (name, stroke, size)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    pen = QPen(QColor(stroke), max(1.3, size * 0.095))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Normalized 0..16 coordinate space scaled cleanly to `size`
    s = size / 16.0

    def pt(x: float, y: float) -> QPointF:
        return QPointF(x * s, y * s)

    def rect(x: float, y: float, w: float, h: float) -> QRectF:
        return QRectF(x * s, y * s, w * s, h * s)

    if name == "users":
        p.drawEllipse(rect(3.5, 2.5, 5.0, 5.0))
        arc1 = QPainterPath()
        arc1.moveTo(pt(1.5, 13.5))
        arc1.cubicTo(pt(1.5, 10.2), pt(10.5, 10.2), pt(10.5, 13.5))
        p.drawPath(arc1)
        p.drawEllipse(rect(10.0, 3.2, 3.8, 3.8))
        arc2 = QPainterPath()
        arc2.moveTo(pt(11.5, 10.2))
        arc2.cubicTo(pt(13.5, 10.4), pt(14.5, 11.7), pt(14.5, 13.5))
        p.drawPath(arc2)

    elif name == "globe":
        p.drawEllipse(rect(2.0, 2.0, 12.0, 12.0))
        p.drawEllipse(rect(5.4, 2.0, 5.2, 12.0))
        p.drawLine(pt(2.2, 8.0), pt(13.8, 8.0))

    elif name == "zap":
        bolt = QPainterPath()
        bolt.moveTo(pt(9.0, 1.8))
        bolt.lineTo(pt(3.2, 9.0))
        bolt.lineTo(pt(8.0, 9.0))
        bolt.lineTo(pt(7.0, 14.2))
        bolt.lineTo(pt(12.8, 7.0))
        bolt.lineTo(pt(8.0, 7.0))
        bolt.closeSubpath()
        p.drawPath(bolt)

    elif name == "database":
        p.drawEllipse(rect(3.0, 2.2, 10.0, 3.4))
        p.drawLine(pt(3.0, 3.9), pt(3.0, 12.1))
        p.drawLine(pt(13.0, 3.9), pt(13.0, 12.1))
        mid = QPainterPath()
        mid.arcMoveTo(rect(3.0, 6.4, 10.0, 3.4), 180)
        mid.arcTo(rect(3.0, 6.4, 10.0, 3.4), 180, 180)
        p.drawPath(mid)
        bot = QPainterPath()
        bot.arcMoveTo(rect(3.0, 10.4, 10.0, 3.4), 180)
        bot.arcTo(rect(3.0, 10.4, 10.0, 3.4), 180, 180)
        p.drawPath(bot)

    elif name == "search":
        p.drawEllipse(rect(2.5, 2.5, 8.5, 8.5))
        p.drawLine(pt(10.0, 10.0), pt(13.6, 13.6))

    elif name == "plus":
        p.drawLine(pt(8.0, 3.0), pt(8.0, 13.0))
        p.drawLine(pt(3.0, 8.0), pt(13.0, 8.0))

    elif name == "upload":
        p.drawLine(pt(8.0, 10.5), pt(8.0, 2.8))
        p.drawLine(pt(5.0, 5.8), pt(8.0, 2.8))
        p.drawLine(pt(11.0, 5.8), pt(8.0, 2.8))
        tray = QPainterPath()
        tray.moveTo(pt(2.5, 10.5))
        tray.lineTo(pt(2.5, 13.2))
        tray.lineTo(pt(13.5, 13.2))
        tray.lineTo(pt(13.5, 10.5))
        p.drawPath(tray)

    elif name == "download":
        p.drawLine(pt(8.0, 2.6), pt(8.0, 10.4))
        p.drawLine(pt(5.0, 7.6), pt(8.0, 10.4))
        p.drawLine(pt(11.0, 7.6), pt(8.0, 10.4))
        tray = QPainterPath()
        tray.moveTo(pt(2.5, 10.5))
        tray.lineTo(pt(2.5, 13.2))
        tray.lineTo(pt(13.5, 13.2))
        tray.lineTo(pt(13.5, 10.5))
        p.drawPath(tray)

    elif name == "key":
        p.drawEllipse(rect(2.2, 5.2, 5.4, 5.4))
        p.drawLine(pt(7.6, 8.0), pt(13.8, 8.0))
        p.drawLine(pt(11.5, 8.0), pt(11.5, 10.8))
        p.drawLine(pt(13.8, 8.0), pt(13.8, 10.8))

    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(pt(4.5, 3.0))
        tri.lineTo(pt(12.8, 8.0))
        tri.lineTo(pt(4.5, 13.0))
        tri.closeSubpath()
        p.drawPath(tri)

    elif name == "pause":
        p.drawRoundedRect(rect(4.0, 3.2, 2.6, 9.6), 0.8 * s, 0.8 * s)
        p.drawRoundedRect(rect(9.4, 3.2, 2.6, 9.6), 0.8 * s, 0.8 * s)

    elif name == "square":
        p.drawRoundedRect(rect(3.5, 3.5, 9.0, 9.0), 1.4 * s, 1.4 * s)

    elif name == "refresh":
        arc = QPainterPath()
        arc.arcMoveTo(rect(2.6, 2.6, 10.8, 10.8), 35)
        arc.arcTo(rect(2.6, 2.6, 10.8, 10.8), 35, 290)
        p.drawPath(arc)
        p.drawLine(pt(12.2, 3.0), pt(12.8, 5.8))
        p.drawLine(pt(12.8, 5.8), pt(10.0, 5.6))

    elif name == "trash":
        p.drawLine(pt(2.6, 4.4), pt(13.4, 4.4))
        p.drawLine(pt(6.0, 2.4), pt(10.0, 2.4))
        box = QPainterPath()
        box.moveTo(pt(4.0, 4.4))
        box.lineTo(pt(4.6, 13.4))
        box.lineTo(pt(11.4, 13.4))
        box.lineTo(pt(12.0, 4.4))
        p.drawPath(box)
        p.drawLine(pt(6.6, 6.8), pt(6.6, 11.2))
        p.drawLine(pt(9.4, 6.8), pt(9.4, 11.2))

    elif name == "eye":
        eye_path = QPainterPath()
        eye_path.moveTo(pt(1.8, 8.0))
        eye_path.cubicTo(pt(4.5, 3.6), pt(11.5, 3.6), pt(14.2, 8.0))
        eye_path.cubicTo(pt(11.5, 12.4), pt(4.5, 12.4), pt(1.8, 8.0))
        p.drawPath(eye_path)
        p.drawEllipse(rect(6.2, 6.2, 3.6, 3.6))

    elif name == "eye_off":
        eye_path = QPainterPath()
        eye_path.moveTo(pt(1.8, 8.0))
        eye_path.cubicTo(pt(4.5, 3.8), pt(11.5, 3.8), pt(14.2, 8.0))
        eye_path.cubicTo(pt(11.5, 12.2), pt(4.5, 12.2), pt(1.8, 8.0))
        p.drawPath(eye_path)
        p.drawLine(pt(2.6, 13.2), pt(13.4, 2.8))

    elif name == "filter":
        fl = QPainterPath()
        fl.moveTo(pt(2.2, 3.2))
        fl.lineTo(pt(13.8, 3.2))
        fl.lineTo(pt(9.4, 8.4))
        fl.lineTo(pt(9.4, 12.6))
        fl.lineTo(pt(6.6, 13.6))
        fl.lineTo(pt(6.6, 8.4))
        fl.closeSubpath()
        p.drawPath(fl)

    elif name == "logout":
        door = QPainterPath()
        door.moveTo(pt(6.8, 2.6))
        door.lineTo(pt(3.2, 2.6))
        door.lineTo(pt(3.2, 13.4))
        door.lineTo(pt(6.8, 13.4))
        p.drawPath(door)
        p.drawLine(pt(6.4, 8.0), pt(13.4, 8.0))
        p.drawLine(pt(10.8, 5.4), pt(13.4, 8.0))
        p.drawLine(pt(10.8, 10.6), pt(13.4, 8.0))

    elif name == "external_link":
        box = QPainterPath()
        box.moveTo(pt(9.2, 2.6))
        box.lineTo(pt(13.4, 2.6))
        box.lineTo(pt(13.4, 6.8))
        p.drawPath(box)
        p.drawLine(pt(7.2, 8.8), pt(13.4, 2.6))
        frame = QPainterPath()
        frame.moveTo(pt(7.0, 3.2))
        frame.lineTo(pt(2.8, 3.2))
        frame.lineTo(pt(2.8, 13.2))
        frame.lineTo(pt(12.8, 13.2))
        frame.lineTo(pt(12.8, 9.0))
        p.drawPath(frame)

    elif name == "check":
        p.drawLine(pt(3.0, 8.4), pt(6.4, 11.8))
        p.drawLine(pt(6.4, 11.8), pt(13.0, 4.4))

    elif name == "alert":
        tri = QPainterPath()
        tri.moveTo(pt(8.0, 2.2))
        tri.lineTo(pt(14.0, 13.0))
        tri.lineTo(pt(2.0, 13.0))
        tri.closeSubpath()
        p.drawPath(tri)
        p.drawLine(pt(8.0, 6.0), pt(8.0, 9.2))
        p.drawPoint(pt(8.0, 11.2))

    elif name == "x":
        p.drawLine(pt(3.5, 3.5), pt(12.5, 12.5))
        p.drawLine(pt(12.5, 3.5), pt(3.5, 12.5))

    elif name == "folder_open":
        folder = QPainterPath()
        folder.moveTo(pt(2.2, 4.2))
        folder.lineTo(pt(6.2, 4.2))
        folder.lineTo(pt(7.6, 5.8))
        folder.lineTo(pt(13.8, 5.8))
        folder.lineTo(pt(13.8, 12.8))
        folder.lineTo(pt(2.2, 12.8))
        folder.closeSubpath()
        p.drawPath(folder)

    elif name == "link":
        p.drawRoundedRect(rect(2.2, 5.5, 6.4, 5.0), 2.5 * s, 2.5 * s)
        p.drawRoundedRect(rect(7.4, 5.5, 6.4, 5.0), 2.5 * s, 2.5 * s)

    elif name == "sliders":
        p.drawLine(pt(2.4, 4.4), pt(13.6, 4.4))
        p.drawLine(pt(2.4, 8.0), pt(13.6, 8.0))
        p.drawLine(pt(2.4, 11.6), pt(13.6, 11.6))
        p.drawEllipse(rect(4.2, 3.0, 2.8, 2.8))
        p.drawEllipse(rect(9.0, 6.6, 2.8, 2.8))
        p.drawEllipse(rect(5.4, 10.2, 2.8, 2.8))

    elif name == "terminal":
        p.drawRoundedRect(rect(2.0, 2.8, 12.0, 10.4), 1.6 * s, 1.6 * s)
        p.drawLine(pt(4.4, 6.0), pt(6.8, 8.0))
        p.drawLine(pt(4.4, 10.0), pt(6.8, 8.0))
        p.drawLine(pt(8.2, 10.2), pt(11.6, 10.2))

    elif name == "send":
        plane = QPainterPath()
        plane.moveTo(pt(2.2, 7.6))
        plane.lineTo(pt(13.8, 2.4))
        plane.lineTo(pt(9.8, 13.6))
        plane.lineTo(pt(7.2, 9.0))
        plane.closeSubpath()
        p.drawPath(plane)
        p.drawLine(pt(7.2, 9.0), pt(13.8, 2.4))

    p.end()
    qicon = QIcon(pm)
    _ICON_CACHE[key] = qicon
    return qicon
