"""System tray integration for Orbit Chat, Pop Agent, Dot, Settings, and Quit."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class SystemTrayManager(QObject):
    """Manages the Windows system tray icon and context menu."""

    open_chat_requested = Signal()
    open_pop_requested = Signal()
    open_settings_requested = Signal()
    toggle_dot_requested = Signal()
    emergency_stop_requested = Signal()
    quit_requested = Signal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._available = QSystemTrayIcon.isSystemTrayAvailable()
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("Orbit — Think with Orbit. Act with Pop.")

        self._menu = QMenu()
        self.act_chat = QAction("Open Orbit Chat", self._menu)
        self.act_chat.triggered.connect(self.open_chat_requested.emit)

        self.act_pop = QAction("Open Pop Agent", self._menu)
        self.act_pop.triggered.connect(self.open_pop_requested.emit)

        self.act_dot = QAction("Show Floating Dot", self._menu)
        self.act_dot.setCheckable(True)
        self.act_dot.triggered.connect(self.toggle_dot_requested.emit)

        self.act_settings = QAction("Settings...", self._menu)
        self.act_settings.triggered.connect(self.open_settings_requested.emit)

        self.act_stop = QAction("Emergency Stop", self._menu)
        self.act_stop.triggered.connect(self.emergency_stop_requested.emit)

        self.act_quit = QAction("Quit Orbit", self._menu)
        self.act_quit.triggered.connect(self.quit_requested.emit)

        self._menu.addAction(self.act_chat)
        self._menu.addAction(self.act_pop)
        self._menu.addAction(self.act_dot)
        self._menu.addSeparator()
        self._menu.addAction(self.act_settings)
        self._menu.addAction(self.act_stop)
        self._menu.addSeparator()
        self._menu.addAction(self.act_quit)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def is_visible(self) -> bool:
        return self._tray.isVisible()

    def show(self) -> None:
        if self._available:
            self._tray.show()

    def show_message(self, title: str, message: str) -> None:
        if self._available:
            self._tray.showMessage(title, message)

    def hide(self) -> None:
        self._tray.hide()

    def set_dot_checked(self, visible: bool) -> None:
        self.act_dot.blockSignals(True)
        self.act_dot.setChecked(visible)
        self.act_dot.blockSignals(False)

    def update_shortcut_labels(self, chat_shortcut: str, pop_shortcut: str, stop_shortcut: str = "Ctrl+Alt+Esc") -> None:
        self.act_chat.setText(f"Open Orbit Chat ({chat_shortcut})")
        self.act_pop.setText(f"Open Pop Agent ({pop_shortcut})")
        self.act_stop.setText(f"Emergency Stop ({stop_shortcut})")

    def notify(self, title: str, message: str) -> None:
        if self._available and self._tray.isVisible():
            self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3000)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.open_chat_requested.emit()
