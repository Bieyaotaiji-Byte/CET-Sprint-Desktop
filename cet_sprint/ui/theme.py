"""Visual language for the desktop application."""
from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

INK = "#22352E"
MUTED = "#5D7167"
BG = "#F4F0E6"
CARD = "#FFFCF5"
BORDER = "#CBD6C9"
ACCENT = "#1D5B49"
ACCENT_SOFT = "#E4EEE7"
WARN = "#9A5B24"
DANGER = "#A33B32"
HIGHLIGHT = "#FFE7A3"


def apply_theme(app: QApplication, font_scale: float = 1.0) -> None:
    scale = max(0.8, min(1.35, font_scale))
    base = 15 * scale
    family = {
        "darwin": "PingFang SC",
        "win32": "Microsoft YaHei UI",
    }.get(sys.platform, "Noto Sans CJK SC")
    font = QFont(family)
    font.setPointSizeF(base)
    app.setFont(font)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.Base, QColor(CARD))
    palette.setColor(QPalette.ColorRole.Text, QColor(INK))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(INK))
    palette.setColor(QPalette.ColorRole.Button, QColor(CARD))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(INK))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT_SOFT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(INK))
    app.setPalette(palette)
    app.setStyleSheet(
        f"""
        QWidget {{ background: {BG}; color: {INK}; }}
        QLabel {{ background: transparent; }}
        QLabel#brand {{ font-size: {int(base * 1.9)}px; font-weight: 700; color: #143E32; }}
        QLabel#pageTitle {{ font-size: {int(base * 1.55)}px; font-weight: 700; }}
        QLabel#exerciseTitle {{ font-size: {int(17 * scale)}px; font-weight: 700; }}
        QLabel#subtitle {{ color: {MUTED}; }}
        QLabel#muted {{ color: {MUTED}; }}
        QLabel#metric {{ font-size: {int(base * 1.75)}px; font-weight: 700; color: {ACCENT}; }}
        QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
        QFrame#sidebar {{ background: #E9EFE4; border: none; }}
        QFrame#sidebar QLabel {{ background: transparent; }}
        QPushButton#nav {{
            text-align: left; padding: 9px 14px; border: 1px solid transparent;
            border-radius: 9px; background: transparent; color: {INK};
        }}
        QPushButton#nav:hover {{ background: #DEE9DC; }}
        QPushButton#nav:checked {{ background: {ACCENT}; color: #FFFFFF; font-weight: 600; }}
        QPushButton#primary {{
            background: {ACCENT}; color: #FFFFFF; border: 1px solid {ACCENT};
            padding: 8px 16px; border-radius: 8px; font-weight: 600;
        }}
        QPushButton#primary:hover {{ background: #174A3C; }}
        QPushButton#secondary {{
            background: {CARD}; border: 1px solid #A9BBAA; padding: 7px 13px;
            border-radius: 8px;
        }}
        QPushButton#secondary:hover {{ background: #F1F5EE; }}
        QPushButton#ghost {{ background: transparent; border: none; color: {ACCENT}; padding: 4px 6px; }}
        QPushButton#danger {{ background: #FBEFEC; border: 1px solid #D8A79F; color: {DANGER}; border-radius: 8px; padding: 7px 13px; }}
        QPushButton:disabled {{ color: #8A968C; background: #ECEFE8; border-color: #D7DED3; }}
        QPushButton:focus, QComboBox:focus, QCheckBox:focus, QRadioButton:focus {{
            border: 2px solid {ACCENT};
        }}
        QComboBox, QLineEdit, QSpinBox, QDateEdit {{
            background: {CARD}; border: 1px solid #AEBFAD; border-radius: 7px;
            padding: 6px 9px; min-height: 20px;
        }}
        QTextEdit, QTextBrowser, QPlainTextEdit {{
            background: #FFFDF8; border: 1px solid {BORDER}; border-radius: 10px;
            padding: 10px; selection-background-color: #CFE2D5;
        }}
        QCheckBox, QRadioButton {{ spacing: 7px; }}
        QScrollArea {{ border: none; background: transparent; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; background: {CARD}; }}
        QTabBar::tab {{ padding: 7px 14px; background: transparent; color: {MUTED}; }}
        QTabBar::tab:selected {{ color: {ACCENT}; font-weight: 600; border-bottom: 2px solid {ACCENT}; }}
        QSlider::groove:horizontal {{ height: 5px; background: #D6DFD3; border-radius: 2px; }}
        QSlider::handle:horizontal {{ width: 15px; margin: -5px 0; border-radius: 7px; background: {ACCENT}; }}
        QProgressBar {{ border: 1px solid {BORDER}; border-radius: 6px; background: #EEF2EA; text-align: center; }}
        QProgressBar::chunk {{ background: {ACCENT_SOFT}; border-radius: 5px; }}
        QListWidget {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}
        QListWidget::item {{ padding: 8px; border-radius: 7px; }}
        QListWidget::item:selected {{ background: {ACCENT_SOFT}; color: {INK}; }}
        QSplitter::handle {{ background: #DCE5D9; width: 5px; }}
        QToolTip {{ background: #173B31; color: #FFFFFF; border: none; padding: 5px; }}
        """
    )
