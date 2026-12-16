"""Orbit PySide6 desktop UI modules."""

from app.ui.chat_window import OrbitChatWindow
from app.ui.controller import OrbitDesktopApp
from app.ui.floating_base import FloatingPopupBase
from app.ui.floating_dot import FloatingDotWidget
from app.ui.icons import create_orbit_icon
from app.ui.markdown_render import render_conversation_html, render_markdown_fragment
from app.ui.pop_window import PopAgentWindow, QtApprovalPrompt, TrustedPermissionDialog
from app.ui.settings_window import SettingsWindow
from app.ui.themes import ThemePalette, build_stylesheet, get_palette
from app.ui.tray import SystemTrayManager
from app.ui.workers import ChatStreamWorker, ProviderProbeWorker

__all__ = [
    "ChatStreamWorker",
    "FloatingDotWidget",
    "FloatingPopupBase",
    "OrbitChatWindow",
    "OrbitDesktopApp",
    "PopAgentWindow",
    "ProviderProbeWorker",
    "QtApprovalPrompt",
    "SettingsWindow",
    "SystemTrayManager",
    "ThemePalette",
    "TrustedPermissionDialog",
    "build_stylesheet",
    "create_orbit_icon",
    "get_palette",
    "render_conversation_html",
    "render_markdown_fragment",
]
