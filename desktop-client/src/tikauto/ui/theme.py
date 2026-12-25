"""Centralized Raycast + Linear inspired dark Design System for AIO-TikAuto Desktop."""
from __future__ import annotations

from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication

COLORS: dict[str, str] = {
    # Neutral layered dark surfaces (avoid pure #000000)
    "bg_canvas": "#0E1015",
    "bg_sidebar": "#12141B",
    "bg_surface": "#161922",
    "bg_elevated": "#1B1F2B",
    "bg_hover": "#202534",
    "bg_active": "#252B3D",
    "bg_row_alt": "#13161F",
    # Hairline borders
    "border_subtle": "#222633",
    "border_default": "#2B3040",
    "border_focus": "#5E6AD2",
    # Text hierarchy
    "text_primary": "#ECEEF4",
    "text_secondary": "#9BA3B8",
    "text_muted": "#687086",
    # Single primary accent (Linear Indigo-Slate, no gradients)
    "accent": "#5E6AD2",
    "accent_hover": "#6E7AE2",
    "accent_pressed": "#4F5BC0",
    "accent_disabled": "#2F355C",
    "accent_subtle": "#1E2238",
    # Semantic status colors
    "success": "#3DD68C",
    "success_bg": "#132920",
    "success_border": "#245940",
    "warning": "#F5B942",
    "warning_bg": "#2B2212",
    "warning_border": "#5E481A",
    "danger": "#FF6369",
    "danger_bg": "#2C1518",
    "danger_border": "#63282D",
    "info": "#60A5FA",
    "info_bg": "#132136",
    "info_border": "#24456E",
}

UI_FONT_FAMILY = '"Segoe UI", "Inter", sans-serif'
MONO_FONT_FAMILY = '"Consolas", "Cascadia Mono", "JetBrains Mono", monospace'


def ui_font(size_pt: int = 9, bold: bool = False) -> QFont:
    """Return a clean UI font matching the application typography."""
    font = QFont("Segoe UI", size_pt)
    if not font.exactMatch():
        font = QFont("Inter", size_pt)
    font.setBold(bold)
    return font


def mono_font(size_pt: int = 9, bold: bool = False) -> QFont:
    """Return a monospace font for UIDs, Job IDs, IPs, and real-time logs."""
    for family in ("Consolas", "Cascadia Mono", "JetBrains Mono"):
        font = QFont(family, size_pt)
        if font.exactMatch():
            font.setBold(bold)
            return font
    font = QFont("Consolas", size_pt)
    font.setBold(bold)
    return font


def build_dark_palette() -> QPalette:
    """Construct a consistent dark QPalette for Qt Fusion widgets and popups."""
    p = QPalette()
    c = COLORS
    p.setColor(QPalette.ColorRole.Window, QColor(c["bg_canvas"]))
    p.setColor(QPalette.ColorRole.WindowText, QColor(c["text_primary"]))
    p.setColor(QPalette.ColorRole.Base, QColor(c["bg_surface"]))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(c["bg_row_alt"]))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["bg_elevated"]))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text_primary"]))
    p.setColor(QPalette.ColorRole.Text, QColor(c["text_primary"]))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["text_muted"]))
    p.setColor(QPalette.ColorRole.Button, QColor(c["bg_surface"]))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(c["text_primary"]))
    p.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
    p.setColor(QPalette.ColorRole.Link, QColor(c["accent"]))
    p.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))

    # Disabled state readability
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(c["text_muted"]))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(c["text_muted"]))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(c["text_muted"]))
    return p


def build_global_stylesheet(down_arrow: str = "", up_arrow: str = "") -> str:
    """Return the unified QSS implementing the Raycast + Linear dark design system."""
    c = COLORS
    return f"""
        /* ---- Base Surfaces ---- */
        QWidget {{
            color: {c['text_primary']};
            font-family: {UI_FONT_FAMILY};
            font-size: 13px;
        }}
        QMainWindow, QDialog {{
            background-color: {c['bg_canvas']};
        }}
        QWidget#workspace {{
            background-color: {c['bg_canvas']};
        }}

        /* ---- Typography Helpers ---- */
        QLabel {{
            background: transparent;
            color: {c['text_primary']};
            font-size: 13px;
        }}
        QLabel#page-title {{
            font-size: 18px;
            font-weight: 600;
            color: {c['text_primary']};
        }}
        QLabel#page-subtitle {{
            font-size: 12px;
            color: {c['text_secondary']};
        }}
        QLabel#section-label {{
            font-size: 11px;
            font-weight: 600;
            color: {c['text_muted']};
            letter-spacing: 0.6px;
        }}
        QLabel#section-title {{
            font-size: 13px;
            font-weight: 600;
            color: {c['text_primary']};
        }}
        QLabel#field-label {{
            font-size: 11px;
            font-weight: 600;
            color: {c['text_secondary']};
            letter-spacing: 0.4px;
        }}
        QLabel#muted {{
            font-size: 12px;
            color: {c['text_secondary']};
        }}
        QLabel#mono {{
            font-family: {MONO_FONT_FAMILY};
            font-size: 12px;
            color: {c['text_secondary']};
        }}
        QLabel#status-banner {{
            font-size: 12px;
            color: {c['text_secondary']};
        }}
        QLabel#title {{
            font-size: 17px;
            font-weight: 600;
            color: {c['text_primary']};
        }}

        /* ---- Sidebar & Topbar ---- */
        QFrame#sidebar {{
            background-color: {c['bg_sidebar']};
            border-right: 1px solid {c['border_subtle']};
        }}
        QFrame#sidebar-divider {{
            background-color: {c['border_subtle']};
            max-height: 1px;
            min-height: 1px;
            border: none;
        }}
        QFrame#topbar {{
            background-color: {c['bg_canvas']};
            border-bottom: 1px solid {c['border_subtle']};
        }}
        QLabel#breadcrumb-root {{
            font-size: 12px;
            color: {c['text_muted']};
        }}
        QLabel#breadcrumb-sep {{
            font-size: 12px;
            color: {c['text_muted']};
        }}
        QLabel#breadcrumb-current {{
            font-size: 12px;
            font-weight: 600;
            color: {c['text_primary']};
        }}
        QLabel#brand-title {{
            font-size: 13px;
            font-weight: 600;
            color: {c['text_primary']};
        }}
        QLabel#plan-badge {{
            font-size: 11px;
            font-weight: 600;
            color: {c['text_secondary']};
        }}
        QLabel#sidebar-meta-key {{
            font-size: 11px;
            color: {c['text_muted']};
        }}
        QLabel#sidebar-meta-val {{
            font-size: 12px;
            color: {c['text_secondary']};
            font-weight: 500;
        }}
        QLabel#sidebar-meta-mono {{
            font-family: {MONO_FONT_FAMILY};
            font-size: 12px;
            color: {c['text_primary']};
            font-weight: 600;
        }}
        QLabel#avatar-circle {{
            background-color: {c['bg_active']};
            border: 1px solid {c['border_default']};
            border-radius: 14px;
            color: {c['text_primary']};
            font-size: 12px;
            font-weight: 600;
        }}

        /* ---- Navigation & Command Trigger ---- */
        QPushButton#cmd-trigger {{
            min-height: 32px;
            max-height: 32px;
            padding: 0 10px;
            border-radius: 6px;
            border: 1px solid {c['border_subtle']};
            background-color: {c['bg_surface']};
            color: {c['text_muted']};
            font-size: 12px;
            text-align: left;
        }}
        QPushButton#cmd-trigger:hover {{
            background-color: {c['bg_hover']};
            border-color: {c['border_default']};
            color: {c['text_secondary']};
        }}
        QLabel#kbd-hint {{
            font-family: {MONO_FONT_FAMILY};
            font-size: 11px;
            color: {c['text_muted']};
            background-color: {c['bg_elevated']};
            border: 1px solid {c['border_subtle']};
            border-radius: 4px;
            padding: 1px 5px;
        }}

        QPushButton#nav-item {{
            min-height: 32px;
            max-height: 32px;
            padding: 0 10px;
            border-radius: 6px;
            border: 1px solid transparent;
            background-color: transparent;
            color: {c['text_secondary']};
            font-size: 13px;
            font-weight: 500;
            text-align: left;
        }}
        QPushButton#nav-item:hover {{
            background-color: {c['bg_hover']};
            color: {c['text_primary']};
        }}
        QPushButton#nav-item:checked {{
            background-color: {c['bg_active']};
            border: 1px solid {c['border_default']};
            color: {c['text_primary']};
            font-weight: 600;
        }}

        /* ---- Surfaces & Cards (Hairline 1px borders, no drop-shadow) ---- */
        QFrame#surface, QFrame#card {{
            background-color: {c['bg_surface']};
            border: 1px solid {c['border_subtle']};
            border-radius: 6px;
        }}
        QFrame#login-card {{
            background-color: {c['bg_sidebar']};
            border: 1px solid {c['border_subtle']};
            border-radius: 8px;
        }}
        QFrame#metric-tile {{
            background-color: {c['bg_surface']};
            border: 1px solid {c['border_subtle']};
            border-radius: 6px;
        }}
        QFrame#metric-tile:hover {{
            border-color: {c['border_default']};
        }}
        QLabel#metric-label {{
            font-size: 12px;
            color: {c['text_secondary']};
            font-weight: 500;
        }}
        QLabel#metric-value {{
            font-size: 21px;
            font-weight: 600;
            color: {c['text_primary']};
        }}

        /* ---- Command Palette & Toast ---- */
        QFrame#palette-frame {{
            background-color: {c['bg_sidebar']};
            border: 1px solid {c['border_default']};
            border-radius: 8px;
        }}
        QLineEdit#palette-search {{
            min-height: 38px;
            border: none;
            border-bottom: 1px solid {c['border_subtle']};
            border-radius: 0px;
            background-color: transparent;
            color: {c['text_primary']};
            font-size: 14px;
            padding: 0 12px;
        }}
        QListWidget#palette-list {{
            background-color: transparent;
            border: none;
            outline: none;
            padding: 6px;
        }}
        QListWidget#palette-list::item {{
            padding: 8px 10px;
            border-radius: 5px;
            color: {c['text_secondary']};
        }}
        QListWidget#palette-list::item:hover {{
            background-color: {c['bg_hover']};
            color: {c['text_primary']};
        }}
        QListWidget#palette-list::item:selected {{
            background-color: {c['bg_active']};
            color: {c['text_primary']};
        }}

        QFrame#toast-banner {{
            background-color: {c['bg_elevated']};
            border: 1px solid {c['border_default']};
            border-radius: 6px;
        }}

        /* ---- Buttons ---- */
        QPushButton {{
            min-height: 30px;
            padding: 0 12px;
            border-radius: 6px;
            border: 1px solid {c['border_default']};
            background-color: {c['bg_surface']};
            color: {c['text_primary']};
            font-size: 12px;
            font-weight: 500;
        }}
        QPushButton:hover {{
            background-color: {c['bg_hover']};
            border-color: #384056;
        }}
        QPushButton:pressed {{
            background-color: {c['bg_active']};
        }}
        QPushButton:disabled {{
            background-color: {c['bg_sidebar']};
            border-color: {c['border_subtle']};
            color: {c['text_muted']};
        }}

        QPushButton#primary, QPushButton#submit {{
            background-color: {c['accent']};
            border: 1px solid {c['accent']};
            color: #FFFFFF;
            font-weight: 600;
        }}
        QPushButton#primary:hover, QPushButton#submit:hover {{
            background-color: {c['accent_hover']};
            border-color: {c['accent_hover']};
        }}
        QPushButton#primary:pressed, QPushButton#submit:pressed {{
            background-color: {c['accent_pressed']};
        }}
        QPushButton#primary:disabled, QPushButton#submit:disabled {{
            background-color: {c['accent_disabled']};
            border-color: {c['accent_disabled']};
            color: {c['text_muted']};
        }}

        QPushButton#ghost {{
            background-color: transparent;
            border: 1px solid transparent;
            color: {c['text_secondary']};
        }}
        QPushButton#ghost:hover {{
            background-color: {c['bg_hover']};
            color: {c['text_primary']};
        }}

        QPushButton#icon-btn {{
            min-height: 28px;
            max-height: 28px;
            min-width: 28px;
            max-width: 28px;
            padding: 0;
            border-radius: 5px;
            border: 1px solid transparent;
            background-color: transparent;
        }}
        QPushButton#icon-btn:hover {{
            background-color: {c['bg_hover']};
            border-color: {c['border_subtle']};
        }}

        QPushButton#danger {{
            background-color: {c['danger_bg']};
            border: 1px solid {c['danger_border']};
            color: {c['danger']};
            font-weight: 500;
        }}
        QPushButton#danger:hover {{
            background-color: #3A191E;
            border-color: #7D3238;
        }}

        QPushButton#warning {{
            background-color: {c['warning_bg']};
            border: 1px solid {c['warning_border']};
            color: {c['warning']};
            font-weight: 500;
        }}
        QPushButton#warning:hover {{
            background-color: #382C15;
            border-color: #785D22;
        }}

        QPushButton#success {{
            background-color: {c['success_bg']};
            border: 1px solid {c['success_border']};
            color: {c['success']};
            font-weight: 500;
        }}
        QPushButton#success:hover {{
            background-color: #183629;
            border-color: #2E7051;
        }}

        QPushButton#view {{
            background-color: {c['accent_subtle']};
            border: 1px solid #353D6E;
            color: #A5B0F8;
            font-weight: 500;
        }}
        QPushButton#view:hover {{
            background-color: #282E4F;
        }}
        QPushButton#view_active {{
            background-color: {c['accent']};
            border: 1px solid {c['accent']};
            color: #FFFFFF;
            font-weight: 600;
        }}
        QPushButton#view_active:hover {{
            background-color: {c['accent_hover']};
        }}

        /* Compact inline table action buttons */
        QPushButton[compact="true"] {{
            min-height: 23px;
            max-height: 23px;
            padding: 0 8px;
            border-radius: 4px;
            font-size: 11px;
        }}

        /* ---- Inputs & Selectors ---- */
        QLineEdit, QDateEdit, QSpinBox, QDoubleSpinBox {{
            min-height: 30px;
            padding: 0 10px;
            border: 1px solid {c['border_default']};
            border-radius: 6px;
            background-color: {c['bg_surface']};
            color: {c['text_primary']};
            selection-background-color: {c['accent']};
            selection-color: #FFFFFF;
            font-size: 13px;
        }}
        QLineEdit:focus, QDateEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
            border-color: {c['border_focus']};
            background-color: {c['bg_elevated']};
        }}
        QLineEdit:disabled, QDateEdit:disabled {{
            background-color: {c['bg_sidebar']};
            border-color: {c['border_subtle']};
            color: {c['text_muted']};
        }}

        QTextEdit {{
            border: 1px solid {c['border_default']};
            border-radius: 6px;
            background-color: {c['bg_surface']};
            color: {c['text_primary']};
            selection-background-color: {c['accent']};
            selection-color: #FFFFFF;
            padding: 8px;
            font-size: 12px;
        }}
        QTextEdit:focus {{
            border-color: {c['border_focus']};
        }}

        QComboBox {{
            min-height: 30px;
            padding: 0 10px;
            border: 1px solid {c['border_default']};
            border-radius: 6px;
            background-color: {c['bg_surface']};
            color: {c['text_primary']};
            font-size: 12px;
        }}
        QComboBox:hover {{
            border-color: #384056;
            background-color: {c['bg_hover']};
        }}
        QComboBox:focus {{
            border-color: {c['border_focus']};
        }}
        QComboBox::drop-down {{
            subcontrol-origin: padding;
            subcontrol-position: top right;
            width: 24px;
            border: none;
            background-color: transparent;
        }}
        QComboBox::down-arrow {{
            image: url({down_arrow});
            width: 11px;
            height: 11px;
        }}
        QSpinBox::up-button, QDoubleSpinBox::up-button, QDateEdit::drop-down {{
            subcontrol-origin: border;
            subcontrol-position: top right;
            width: 18px;
            border: none;
            background: transparent;
        }}
        QSpinBox::down-button, QDoubleSpinBox::down-button {{
            subcontrol-origin: border;
            subcontrol-position: bottom right;
            width: 18px;
            border: none;
            background: transparent;
        }}
        QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
            image: url({up_arrow});
            width: 9px;
            height: 9px;
        }}
        QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QDateEdit::down-arrow {{
            image: url({down_arrow});
            width: 9px;
            height: 9px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {c['border_default']};
            selection-background-color: {c['bg_active']};
            selection-color: {c['text_primary']};
            outline: none;
            padding: 4px;
        }}

        QCheckBox {{
            spacing: 8px;
            color: {c['text_secondary']};
            font-size: 12px;
            background: transparent;
        }}
        QCheckBox:hover {{
            color: {c['text_primary']};
        }}

        /* ---- GroupBox & ScrollArea ---- */
        QGroupBox {{
            background-color: {c['bg_sidebar']};
            border: 1px solid {c['border_subtle']};
            border-radius: 6px;
            margin-top: 12px;
            padding: 14px 12px 12px 12px;
            font-size: 12px;
            font-weight: 600;
            color: {c['text_primary']};
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 6px;
            color: {c['text_secondary']};
            background-color: {c['bg_canvas']};
        }}

        QScrollArea {{
            background-color: {c['bg_surface']};
            border: 1px solid {c['border_subtle']};
            border-radius: 6px;
        }}
        QScrollArea > QWidget > QWidget {{
            background-color: transparent;
        }}

        /* ---- Dense Linear-style Tables ---- */
        QTableWidget {{
            background-color: {c['bg_sidebar']};
            alternate-background-color: {c['bg_row_alt']};
            color: {c['text_primary']};
            border: 1px solid {c['border_subtle']};
            border-radius: 6px;
            gridline-color: {c['border_subtle']};
            selection-background-color: {c['bg_active']};
            selection-color: {c['text_primary']};
            font-size: 12px;
            outline: none;
        }}
        QTableWidget::viewport {{
            background-color: {c['bg_sidebar']};
        }}
        QTableWidget::item {{
            padding: 4px 8px;
            border-bottom: 1px solid {c['border_subtle']};
        }}
        QTableWidget::item:hover {{
            background-color: {c['bg_hover']};
        }}
        QTableWidget::item:selected {{
            background-color: {c['bg_active']};
            color: {c['text_primary']};
        }}
        QTableWidget QWidget {{
            background-color: transparent;
        }}
        QTableCornerButton::section {{
            background-color: {c['bg_surface']};
            border: none;
            border-bottom: 1px solid {c['border_subtle']};
        }}
        QHeaderView {{
            background-color: {c['bg_surface']};
            border: none;
        }}
        QHeaderView::section {{
            background-color: {c['bg_surface']};
            color: {c['text_secondary']};
            padding: 7px 8px;
            border: none;
            border-bottom: 1px solid {c['border_subtle']};
            border-right: 1px solid {c['border_subtle']};
            font-size: 11px;
            font-weight: 600;
        }}
        QHeaderView::section:last {{
            border-right: none;
        }}

        /* ---- ProgressBar & Splitter ---- */
        QProgressBar {{
            border: 1px solid {c['border_default']};
            border-radius: 4px;
            background-color: {c['bg_canvas']};
            color: {c['text_primary']};
            text-align: center;
            height: 14px;
            font-family: {MONO_FONT_FAMILY};
            font-size: 10px;
            font-weight: 600;
        }}
        QProgressBar::chunk {{
            background-color: {c['accent']};
            border-radius: 3px;
        }}

        QSplitter::handle {{
            background-color: {c['border_subtle']};
            height: 2px;
            margin: 4px 0;
        }}
        QSplitter::handle:hover {{
            background-color: {c['accent']};
        }}

        /* ---- Slim Dark Scrollbars ---- */
        QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 2px 1px;
        }}
        QScrollBar::handle:vertical {{
            background: {c['border_default']};
            border-radius: 4px;
            min-height: 28px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {c['text_muted']};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            height: 0px;
            background: transparent;
        }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 8px;
            margin: 1px 2px;
        }}
        QScrollBar::handle:horizontal {{
            background: {c['border_default']};
            border-radius: 4px;
            min-width: 28px;
        }}
        QScrollBar::handle:horizontal:hover {{
            background: {c['text_muted']};
        }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
            width: 0px;
            background: transparent;
        }}

        /* ---- Tooltips, Menus & Dialogs ---- */
        QToolTip {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {c['border_default']};
            border-radius: 4px;
            padding: 5px 8px;
            font-size: 12px;
        }}
        QMessageBox {{
            background-color: {c['bg_sidebar']};
        }}
        QMessageBox QLabel {{
            color: {c['text_primary']};
            font-size: 13px;
        }}
        QStatusBar {{
            background-color: {c['bg_sidebar']};
            color: {c['text_secondary']};
            border-top: 1px solid {c['border_subtle']};
            font-size: 12px;
        }}
    """


def apply_app_theme(app: QApplication) -> None:
    """Apply Fusion style, dark QPalette, Segoe/Inter font, and global QSS."""
    from tikauto.ui.icons import ensure_qss_arrow_assets

    app.setStyle("Fusion")
    app.setFont(ui_font(9))
    app.setPalette(build_dark_palette())
    down_arrow, up_arrow = ensure_qss_arrow_assets()
    app.setStyleSheet(build_global_stylesheet(down_arrow=down_arrow, up_arrow=up_arrow))
