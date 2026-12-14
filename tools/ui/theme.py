"""Design tokens and the Qt stylesheet for light/dark themes."""

from __future__ import annotations

SPACING = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}
RADIUS = 8

DARK_TOKENS = {
    "bg": "#17181d",
    "surface": "#21232b",
    "surface2": "#2a2d38",
    "sidebar": "#1b1c22",
    "border": "#353947",
    "text": "#e9ebf0",
    "muted": "#9aa1b1",
    "accent": "#1877f2",
    "accent_hover": "#2f88ff",
    "accent_text": "#ffffff",
    "success": "#3fb950",
    "warn": "#d29922",
    "danger": "#f85149",
    "selection": "#26497a",
}

LIGHT_TOKENS = {
    "bg": "#eef0f3",
    "surface": "#ffffff",
    "surface2": "#f2f4f7",
    "sidebar": "#e6e9ee",
    "border": "#d3d8e0",
    "text": "#1c1e21",
    "muted": "#606770",
    "accent": "#1877f2",
    "accent_hover": "#166fe5",
    "accent_text": "#ffffff",
    "success": "#1a7f37",
    "warn": "#9a6700",
    "danger": "#b42318",
    "selection": "#cfe3ff",
}

TOKENS = {"dark": DARK_TOKENS, "light": LIGHT_TOKENS}

STATUS_COLORS = {
    "connected": DARK_TOKENS["success"],
    "disconnected": DARK_TOKENS["danger"],
    "busy": DARK_TOKENS["warn"],
}


def tokens_for(mode: str) -> dict[str, str]:
    return TOKENS.get(mode, DARK_TOKENS)


def stylesheet(t: dict[str, str]) -> str:
    return f"""
QMainWindow {{
    background-color: {t['bg']};
    color: {t['text']};
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}}
QWidget {{ background-color: transparent; color: {t['text']}; }}
QWidget#appRoot {{ background-color: {t['bg']}; }}
QLabel {{ background-color: transparent; color: {t['text']}; }}
QLabel#muted {{ color: {t['muted']}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background-color: transparent; }}
QFrame#sidebar {{
    background-color: {t['sidebar']};
    border-right: 1px solid {t['border']};
}}
QFrame#topbar {{
    background-color: {t['surface']};
    border-bottom: 1px solid {t['border']};
}}
QFrame#footer {{
    background-color: {t['surface']};
    border-top: 1px solid {t['border']};
}}
QFrame#card {{
    background-color: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: {RADIUS}px;
}}
QLabel#pageTitle {{ font-size: 20px; font-weight: 700; color: {t['text']}; }}
QLabel#cardTitle {{ font-size: 14px; font-weight: 700; color: {t['text']}; }}
QLabel#muted {{ color: {t['muted']}; }}
QLabel#statusPill {{
    border-radius: 9px; padding: 3px 10px; font-weight: 700; font-size: 12px;
    color: {t['accent_text']};
}}
QListWidget#navList {{
    background-color: transparent; border: none; outline: none;
}}
QListWidget#navList::item {{
    padding: 9px 12px; border-radius: {RADIUS}px; color: {t['muted']};
}}
QListWidget#navList::item:selected {{
    background-color: {t['accent']}; color: {t['accent_text']}; font-weight: 700;
}}
QPushButton {{
    background-color: {t['surface2']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 6px 12px;
}}
QPushButton:hover {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
QPushButton:pressed {{ background-color: {t['accent_hover']}; color: {t['accent_text']}; }}
QPushButton:disabled {{ color: {t['muted']}; background-color: {t['surface2']}; }}
QPushButton#primaryButton {{
    background-color: {t['accent']}; color: {t['accent_text']}; font-weight: 700;
    border: 1px solid {t['accent']};
}}
QPushButton#primaryButton:hover {{ background-color: {t['accent_hover']}; }}
QPushButton#dangerButton:hover {{ background-color: {t['danger']}; color: #ffffff; }}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 8px;
    selection-background-color: {t['selection']};
}}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{
    background-color: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; outline: none;
    selection-background-color: {t['selection']};
}}
QToolButton {{
    background-color: {t['surface2']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 10px;
}}
QToolButton:hover {{ background-color: {t['accent']}; color: {t['accent_text']}; }}
QCheckBox {{ color: {t['text']}; spacing: 6px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px; border: 1px solid {t['border']};
    border-radius: 4px; background-color: {t['surface']};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {t['accent']}; border-color: {t['accent']};
}}
QRadioButton::indicator {{ border-radius: 8px; }}
QTreeWidget, QListWidget {{
    background-color: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: {RADIUS}px;
    selection-background-color: {t['selection']}; outline: none;
}}
QTreeWidget::item {{ padding: 4px 6px; }}
QHeaderView::section {{
    background-color: {t['surface2']}; color: {t['text']}; font-weight: 700;
    border: none; border-bottom: 1px solid {t['border']}; padding: 5px 8px;
}}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {t['border']}; min-height: 32px; border-radius: 6px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{
    background: {t['border']}; min-width: 32px; border-radius: 6px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QToolTip {{
    background-color: {t['surface2']}; color: {t['text']};
    border: 1px solid {t['border']}; padding: 4px 8px;
}}
QSplitter::handle {{ background-color: {t['border']}; }}
QSplitter::handle:vertical {{ height: 4px; }}
QSplitter::handle:horizontal {{ width: 4px; }}
"""


def apply_theme(app, mode: str) -> dict[str, str]:
    """Apply the stylesheet for ``mode`` ("dark"/"light"); returns tokens."""
    tokens = tokens_for(mode)
    try:
        app.setStyle("Fusion")
    except Exception:
        pass
    app.setStyleSheet(stylesheet(tokens))
    return tokens
