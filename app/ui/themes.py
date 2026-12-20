"""Orbit desktop palettes and native Qt component styles."""

from __future__ import annotations

from dataclasses import dataclass

from app.settings.models import ThemeMode


@dataclass(frozen=True, slots=True)
class ThemePalette:
    """Color tokens for a single Orbit UI theme."""

    bg_window: str
    bg_surface: str
    bg_elevated: str
    bg_input: str
    border: str
    border_focus: str
    text_primary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_text: str
    safe: str
    warn: str
    danger: str
    danger_bg: str


DARK_PALETTE = ThemePalette(
    bg_window="#101018",
    bg_surface="#191923",
    bg_elevated="#242432",
    bg_input="#14141E",
    border="#373746",
    border_focus="#B8ABFF",
    text_primary="#F6F5FF",
    text_muted="#B6B5CA",
    accent="#BDAFFF",
    accent_hover="#D3C9FF",
    accent_text="#1B1535",
    safe="#6CE3BA",
    warn="#FFC576",
    danger="#FF909C",
    danger_bg="#391C29",
)

LIGHT_PALETTE = ThemePalette(
    bg_window="#F4F4FA",
    bg_surface="#FFFFFF",
    bg_elevated="#EBEAF6",
    bg_input="#FFFFFF",
    border="#D8D7E7",
    border_focus="#6046D0",
    text_primary="#1B1931",
    text_muted="#545268",
    accent="#5A40CB",
    accent_hover="#4932B3",
    accent_text="#FFFFFF",
    safe="#096749",
    warn="#885100",
    danger="#B11739",
    danger_bg="#FFE9EF",
)


def get_palette(mode: ThemeMode) -> ThemePalette:
    return LIGHT_PALETTE if mode == ThemeMode.LIGHT else DARK_PALETTE


def build_stylesheet(mode: ThemeMode) -> str:
    """Return modular QSS styling shared across Orbit Chat, Pop, and Settings."""
    p = get_palette(mode)
    return f"""
    QWidget {{
        font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
        color: {p.text_primary};
        font-size: 13px;
    }}

    QFrame#FloatingCard {{
        background-color: {p.bg_window};
        border: 1px solid {p.border};
        border-radius: 18px;
    }}

    QFrame#FloatingCard {{
        background: qlineargradient(x1:0,y1:0,x2:0.6,y2:1,
            stop:0 {p.bg_elevated}, stop:0.48 {p.bg_window}, stop:1 {p.bg_window});
    }}
    QDialog, QMessageBox {{
        background-color: {p.bg_window};
        color: {p.text_primary};
    }}

    QMessageBox QLabel {{
        color: {p.text_primary};
        background-color: transparent;
        font-size: 13px;
    }}

    QDialog#SettingsDialog, QDialog#OnboardingDialog {{
        background-color: {p.bg_window};
        color: {p.text_primary};
    }}

    QLabel#TitleLabel {{
        font-size: 16px;
        font-weight: 600;
        color: {p.text_primary};
    }}

    QLabel#SubtitleLabel, QLabel#HintLabel {{
        font-size: 12px;
        color: {p.text_muted};
    }}

    QLabel#StatusBadgeSafe {{
        font-size: 12px;
        font-weight: 600;
        color: {p.safe};
        background-color: {p.bg_elevated};
        border: 1px solid {p.border};
        border-radius: 9px;
        padding: 2px 6px;
    }}

    QLabel#StatusBadgeWarn {{
        font-size: 12px;
        font-weight: 600;
        color: {p.warn};
        background-color: {p.bg_elevated};
        border: 1px solid {p.border};
        border-radius: 9px;
        padding: 2px 6px;
    }}

    QLabel#StatusBadgeDanger {{
        font-size: 12px;
        font-weight: 600;
        color: {p.danger};
        background-color: {p.danger_bg};
        border: 1px solid {p.danger};
        border-radius: 9px;
        padding: 2px 6px;
    }}

    QFrame#ComposerBox, QFrame#PanelBox {{
        background-color: {p.bg_surface};
        border: 1px solid {p.border};
        border-radius: 14px;
    }}

    QPlainTextEdit, QTextEdit, QLineEdit {{
        background-color: {p.bg_input};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 7px 10px;
        selection-background-color: {p.accent};
        selection-color: {p.accent_text};
    }}

    QPlainTextEdit:focus, QTextEdit:focus, QLineEdit:focus {{
        border: 1px solid {p.border_focus};
    }}

    QPlainTextEdit#SeamlessInput {{
        background-color: transparent;
        border: none;
        padding: 4px 2px;
    }}

    QComboBox, QSpinBox, QDoubleSpinBox {{
        background-color: {p.bg_elevated};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 9px;
        padding: 4px 10px;
        min-height: 22px;
    }}

    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}

    QPushButton {{
        background-color: {p.bg_elevated};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 5px 12px;
        min-height: 22px;
        font-weight: 500;
    }}

    QPushButton:hover {{
        border-color: {p.border_focus};
    }}

    QPushButton:disabled {{
        color: {p.text_muted};
        border-color: transparent;
    }}

    QPushButton#PrimaryButton {{
        background-color: {p.accent};
        color: {p.accent_text};
        border: none;
        font-weight: 600;
    }}

    QPushButton#PrimaryButton:hover {{
        background-color: {p.accent_hover};
    }}

    QPushButton#DangerButton {{
        background-color: {p.danger_bg};
        color: {p.danger};
        border: 1px solid {p.danger};
        font-weight: 600;
    }}

    QPushButton#ToolIconButton {{
        background-color: transparent;
        color: {p.text_muted};
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 4px 6px;
        min-height: 20px;
        font-size: 12px;
    }}

    QPushButton#ToolIconButton:hover, QPushButton#ToolIconButton:checked {{
        background-color: {p.bg_elevated};
        color: {p.accent};
    }}
    QPushButton#ToolIconButton:checked {{ border-color: {p.border_focus}; }}
    QPushButton#ToolIconButton:disabled {{ color: {p.text_muted}; }}
    QPushButton#PrimaryButton:disabled {{
        background-color: {p.bg_elevated};
        color: {p.text_muted};
        border: 1px solid {p.border};
    }}
    QPushButton#ToolIconButton:focus, QPushButton:focus, QComboBox:focus {{
        border: 1px solid {p.border_focus};
    }}

        QListWidget {{
        background-color: {p.bg_surface};
        border: 1px solid {p.border};
        border-radius: 12px;
        padding: 4px;
    }}

    QListWidget::item {{
        padding: 6px 8px;
        border-radius: 8px;
    }}

    QListWidget::item:selected {{
        background-color: {p.bg_elevated};
        color: {p.text_primary};
    }}

    QTabWidget::pane {{
        border: 1px solid {p.border};
        border-radius: 12px;
        background-color: {p.bg_surface};
        padding: 8px;
    }}

    QTabBar::tab {{
        background-color: transparent;
        color: {p.text_muted};
        padding: 7px 12px;
        border-radius: 8px;
        margin-right: 4px;
    }}

    QTabBar::tab:selected {{
        background-color: {p.bg_elevated};
        color: {p.text_primary};
        font-weight: 600;
    }}

    QProgressBar {{
        background-color: {p.bg_elevated};
        border: 1px solid {p.border};
        border-radius: 6px;
        height: 10px;
        text-align: center;
        font-size: 10px;
    }}

    QProgressBar::chunk {{
        background-color: {p.accent};
        border-radius: 5px;
    }}

    QTableWidget, QTextBrowser {{
        background-color: {p.bg_surface};
        border: 1px solid {p.border};
        border-radius: 12px;
        gridline-color: {p.border};
    }}

    QHeaderView::section {{
        background-color: {p.bg_elevated};
        color: {p.text_muted};
        border: none;
        padding: 5px 8px;
        font-weight: 600;
    }}

    QMenu {{
        background-color: {p.bg_surface};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 4px;
    }}

    QMenu::item {{
        padding: 6px 14px;
        border-radius: 6px;
    }}

    QMenu::item:selected {{
        background-color: {p.bg_elevated};
    }}

    QDialog#SettingsDialog QLabel#TitleLabel {{ font-size: 21px; }}
    QTabBar::tab:selected {{ color: {p.accent}; }}
    QTabBar::tab:hover:!selected {{ color: {p.text_primary}; }}
    QToolTip {{
        background-color: {p.bg_elevated};
        color: {p.text_primary};
        border: 1px solid {p.border};
        padding: 5px;
    }}
    QPlainTextEdit#SeamlessInput, QLineEdit#TaskEntry {{
        font-size: 15px;
        background: transparent;
        border: none;
        padding: 4px;
    }}
    QPlainTextEdit#SeamlessInput:focus, QLineEdit#TaskEntry:focus {{ border-bottom: 1px solid {p.border_focus}; }}
    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    """
