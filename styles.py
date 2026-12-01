"""Theme palettes and dynamic QSS stylesheet builder for YT Downloader."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_primary": "#0D0F14",
        "bg_card": "#151821",
        "bg_input": "#10131B",
        "bg_hover": "#272E40",
        "bg_button": "#1F2433",
        "bg_disabled": "#141720",
        "border": "#2A3040",
        "border_card": "#242938",
        "border_hover": "#3B445B",
        "text_primary": "#F1F5F9",
        "text_title": "#F8FAFC",
        "text_label": "#CBD5E1",
        "text_secondary": "#94A3B8",
        "text_muted": "#64748B",
        "text_disabled": "#475569",
        "accent": "#FF3B5C",
        "accent_end": "#FF5E3A",
        "accent_hover": "#FF5270",
        "accent_pressed": "#E02848",
        "accent_soft": "rgba(255, 59, 92, 0.15)",
        "accent_border": "rgba(255, 59, 92, 0.32)",
        "accent_text": "#FF6B84",
        "danger_soft": "rgba(239, 68, 68, 0.14)",
        "danger_hover": "rgba(239, 68, 68, 0.25)",
        "danger_border": "rgba(239, 68, 68, 0.35)",
        "danger_text": "#F87171",
    },
    "light": {
        "bg_primary": "#F3F5F9",
        "bg_card": "#FFFFFF",
        "bg_input": "#F8FAFC",
        "bg_hover": "#E2E8F0",
        "bg_button": "#EEF2F7",
        "bg_disabled": "#F1F5F9",
        "border": "#CBD5E1",
        "border_card": "#E2E8F0",
        "border_hover": "#94A3B8",
        "text_primary": "#0F172A",
        "text_title": "#0F172A",
        "text_label": "#334155",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "text_disabled": "#94A3B8",
        "accent": "#E11D48",
        "accent_end": "#F43F5E",
        "accent_hover": "#BE123C",
        "accent_pressed": "#9F1239",
        "accent_soft": "rgba(225, 29, 72, 0.10)",
        "accent_border": "rgba(225, 29, 72, 0.28)",
        "accent_text": "#BE123C",
        "danger_soft": "rgba(239, 68, 68, 0.10)",
        "danger_hover": "rgba(239, 68, 68, 0.20)",
        "danger_border": "rgba(239, 68, 68, 0.30)",
        "danger_text": "#DC2626",
    },
    "dracula": {
        "bg_primary": "#1E1F29",
        "bg_card": "#282A36",
        "bg_input": "#21222C",
        "bg_hover": "#44475A",
        "bg_button": "#343746",
        "bg_disabled": "#242632",
        "border": "#44475A",
        "border_card": "#383A4A",
        "border_hover": "#6272A4",
        "text_primary": "#F8F8F2",
        "text_title": "#F8F8F2",
        "text_label": "#E2E4F0",
        "text_secondary": "#BD93F9",
        "text_muted": "#6272A4",
        "text_disabled": "#6272A4",
        "accent": "#FF79C6",
        "accent_end": "#BD93F9",
        "accent_hover": "#FF92D0",
        "accent_pressed": "#E061AC",
        "accent_soft": "rgba(255, 121, 198, 0.15)",
        "accent_border": "rgba(255, 121, 198, 0.35)",
        "accent_text": "#FF79C6",
        "danger_soft": "rgba(255, 85, 85, 0.15)",
        "danger_hover": "rgba(255, 85, 85, 0.28)",
        "danger_border": "rgba(255, 85, 85, 0.40)",
        "danger_text": "#FF5555",
    },
    "catppuccin": {
        "bg_primary": "#181825",
        "bg_card": "#1E1E2E",
        "bg_input": "#11111B",
        "bg_hover": "#313244",
        "bg_button": "#262637",
        "bg_disabled": "#1A1A28",
        "border": "#313244",
        "border_card": "#2B2B3C",
        "border_hover": "#45475A",
        "text_primary": "#CDD6F4",
        "text_title": "#CDD6F4",
        "text_label": "#BAC2DE",
        "text_secondary": "#A6ADC8",
        "text_muted": "#6C7086",
        "text_disabled": "#585B70",
        "accent": "#CBA6F7",
        "accent_end": "#F38BA8",
        "accent_hover": "#D8B9FA",
        "accent_pressed": "#B48BE8",
        "accent_soft": "rgba(203, 166, 247, 0.15)",
        "accent_border": "rgba(203, 166, 247, 0.35)",
        "accent_text": "#CBA6F7",
        "danger_soft": "rgba(243, 139, 168, 0.15)",
        "danger_hover": "rgba(243, 139, 168, 0.25)",
        "danger_border": "rgba(243, 139, 168, 0.35)",
        "danger_text": "#F38BA8",
    },
}


def resolve_theme_name(theme_key: str) -> str:
    """Resolve 'system' to 'light' or 'dark' based on OS color scheme."""
    if theme_key == "system":
        app = QApplication.instance()
        if app is not None:
            scheme = app.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
        return "dark"
    return theme_key if theme_key in THEMES else "dark"


def get_stylesheet(theme_key: str = "system") -> str:
    """Build the QSS stylesheet for the given theme key."""
    resolved = resolve_theme_name(theme_key)
    p = THEMES[resolved]

    return f"""
QMainWindow, QWidget#CentralWidget, QScrollArea, QWidget#ScrollContent {{
    background-color: {p['bg_primary']};
    color: {p['text_primary']};
    font-family: "Inter", "Segoe UI", "Noto Sans", sans-serif;
    font-size: 13px;
}}

QScrollArea {{
    border: none;
}}

QFrame#Card, QFrame#PreviewCard {{
    background-color: {p['bg_card']};
    border: 1px solid {p['border_card']};
    border-radius: 14px;
}}

QLabel#AppTitle {{
    font-size: 20px;
    font-weight: 700;
    color: {p['text_title']};
    letter-spacing: -0.3px;
}}

QLabel#AppSubtitle {{
    font-size: 12px;
    color: {p['text_secondary']};
}}

QLabel#SectionTitle {{
    font-size: 12px;
    font-weight: 700;
    color: {p['text_secondary']};
    text-transform: uppercase;
    letter-spacing: 0.8px;
}}

QLabel#FieldLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {p['text_label']};
}}

QLabel#VideoTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {p['text_title']};
}}

QLabel#VideoMeta {{
    font-size: 12px;
    color: {p['text_secondary']};
}}

QLabel#BadgeLabel {{
    background-color: {p['accent_soft']};
    color: {p['accent_text']};
    border: 1px solid {p['accent_border']};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}

QLabel#ThumbnailLabel {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border_card']};
    border-radius: 10px;
    color: {p['text_muted']};
    font-size: 12px;
}}

QLineEdit {{
    background-color: {p['bg_input']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 8px 14px;
    font-size: 13px;
    selection-background-color: {p['accent']};
}}

QLineEdit:focus {{
    border: 1px solid {p['accent']};
}}

QLineEdit:disabled {{
    background-color: {p['bg_disabled']};
    color: {p['text_disabled']};
}}

QComboBox {{
    background-color: {p['bg_input']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 6px 12px;
    font-size: 13px;
    min-height: 26px;
}}

QComboBox:hover {{
    border: 1px solid {p['border_hover']};
}}

QComboBox:focus {{
    border: 1px solid {p['accent']};
}}

QComboBox:disabled {{
    background-color: {p['bg_disabled']};
    color: {p['text_disabled']};
    border-color: {p['border_card']};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 30px;
    border-left: none;
}}

QComboBox::down-arrow {{
    width: 0px;
    height: 0px;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid {p['text_secondary']};
    margin-right: 12px;
}}

QComboBox QAbstractItemView {{
    background-color: {p['bg_card']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {p['accent']};
    selection-color: #FFFFFF;
    outline: 0px;
}}

QPushButton {{
    background-color: {p['bg_button']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 10px;
    padding: 9px 16px;
    font-size: 13px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {p['bg_hover']};
    border-color: {p['border_hover']};
}}

QPushButton:disabled {{
    background-color: {p['bg_disabled']};
    color: {p['text_disabled']};
    border-color: {p['border_card']};
}}

QPushButton#PrimaryButton {{
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 {p['accent']},
        stop: 1 {p['accent_end']}
    );
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 11px 22px;
    font-size: 14px;
    font-weight: 700;
}}

QPushButton#PrimaryButton:hover {{
    background: {p['accent_hover']};
}}

QPushButton#PrimaryButton:pressed {{
    background: {p['accent_pressed']};
}}

QPushButton#PrimaryButton:disabled {{
    background: {p['bg_disabled']};
    color: {p['text_disabled']};
}}

QPushButton#DangerButton {{
    background-color: {p['danger_soft']};
    color: {p['danger_text']};
    border: 1px solid {p['danger_border']};
    border-radius: 10px;
    padding: 11px 18px;
    font-size: 13px;
    font-weight: 600;
}}

QPushButton#DangerButton:hover {{
    background-color: {p['danger_hover']};
}}

QPushButton#SecondaryAccent {{
    background-color: {p['accent_soft']};
    color: {p['accent_text']};
    border: 1px solid {p['accent_border']};
    border-radius: 10px;
    padding: 9px 16px;
    font-weight: 600;
}}

QPushButton#SecondaryAccent:hover {{
    background-color: {p['bg_hover']};
}}

QProgressBar {{
    background-color: {p['bg_input']};
    border: 1px solid {p['border_card']};
    border-radius: 7px;
    height: 14px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 {p['accent']},
        stop: 1 {p['accent_end']}
    );
    border-radius: 6px;
}}

QPlainTextEdit {{
    background-color: {p['bg_input']};
    color: {p['text_secondary']};
    border: 1px solid {p['border_card']};
    border-radius: 10px;
    padding: 8px 10px;
    font-family: "JetBrains Mono", "Fira Code", "Monospace";
    font-size: 11.5px;
}}

QScrollBar:vertical {{
    background: {p['bg_input']};
    width: 8px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical {{
    background: {p['border']};
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p['border_hover']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QCheckBox {{
    color: {p['text_label']};
    spacing: 8px;
    font-size: 12.5px;
}}

QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid {p['border_hover']};
    background-color: {p['bg_input']};
}}

QCheckBox::indicator:checked {{
    background-color: {p['accent']};
    border-color: {p['accent']};
}}
"""


DARK_STYLESHEET = get_stylesheet("dark")
