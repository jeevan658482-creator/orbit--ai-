"""Theme tokens and stylesheets inspired by Lemon AI's minimal floating UI."""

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
    bg_window="#121622",
    bg_surface="#181D2C",
    bg_elevated="#20273B",
    bg_input="#151A28",
    border="#2B344D",
    border_focus="#38BDF8",
    text_primary="#F1F5F9",
    text_muted="#94A3B8",
    accent="#38BDF8",
    accent_hover="#0EA5E9",
    accent_text="#071B2B",
    safe="#22C55E",
    warn="#F59E0B",
    danger="#EF4444",
    danger_bg="#3A1820",
)

LIGHT_PALETTE = ThemePalette(
    bg_window="#F8FAFC",
    bg_surface="#FFFFFF",
    bg_elevated="#F1F5F9",
    bg_input="#FFFFFF",
    border="#DCE3EE",
    border_focus="#0284C7",
    text_primary="#0F172A",
    text_muted="#475569",
    accent="#0284C7",
    accent_hover="#0369A1",
    accent_text="#FFFFFF",
    safe="#16A34A",
    warn="#D97706",
    danger="#DC2626",
    danger_bg="#FEE2E2",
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
        font-size: 14px;
        font-weight: 600;
        color: {p.text_primary};
    }}

    QLabel#SubtitleLabel, QLabel#HintLabel {{
        font-size: 11px;
        color: {p.text_muted};
    }}

    QLabel#StatusBadgeSafe {{
        font-size: 11px;
        font-weight: 600;
        color: {p.safe};
        background-color: {p.bg_elevated};
        border: 1px solid {p.border};
        border-radius: 9px;
        padding: 2px 8px;
    }}

    QLabel#StatusBadgeWarn {{
        font-size: 11px;
        font-weight: 600;
        color: {p.warn};
        background-color: {p.bg_elevated};
        border: 1px solid {p.border};
        border-radius: 9px;
        padding: 2px 8px;
    }}

    QLabel#StatusBadgeDanger {{
        font-size: 11px;
        font-weight: 600;
        color: {p.danger};
        background-color: {p.danger_bg};
        border: 1px solid {p.danger};
        border-radius: 9px;
        padding: 2px 8px;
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
        opacity: 0.65;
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
        background-color: {p.bg_elevated};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 4px 8px;
        min-height: 20px;
        font-size: 12px;
    }}

    QPushButton#ToolIconButton:checked {{
        border-color: {p.accent};
        color: {p.accent};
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

    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    """
