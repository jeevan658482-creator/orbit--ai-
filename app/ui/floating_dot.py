"""Optional lightweight floating desktop dot for quick Orbit access."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget


class FloatingDotWidget(QWidget):
    """Minimal circular floating dot that opens Orbit Chat or Pop Agent."""

    chat_requested = Signal()
    pop_requested = Signal()
    settings_requested = Signal()
    hide_dot_requested = Signal()

    def __init__(self, *, always_on_top: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drag_origin: QPoint | None = None
        self._moved = False
        self._accent = QColor("#38BDF8")

        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(46, 46)
        self.setToolTip("Orbit — Click for Orbit Chat, right-click for Pop & Settings")
        self._position_default()

    def _position_default(self) -> None:
        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        self.move(avail.right() - 74, avail.bottom() - 96)

    def set_accent(self, hex_color: str) -> None:
        self._accent = QColor(hex_color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        painter.setPen(QPen(self._accent, 2.2))
        painter.setBrush(QColor("#121622"))
        painter.drawEllipse(4, 4, 38, 38)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._accent)
        painter.drawEllipse(18, 18, 10, 10)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._moved = False
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._open_context_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_origin is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self._moved = True
            self.move(event.globalPosition().toPoint() - self._drag_origin)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            was_click = not self._moved
            self._drag_origin = None
            self._moved = False
            if was_click:
                self.chat_requested.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _open_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_chat = QAction("Open Orbit Chat", menu)
        act_chat.triggered.connect(self.chat_requested.emit)
        act_pop = QAction("Open Pop Agent", menu)
        act_pop.triggered.connect(self.pop_requested.emit)
        act_settings = QAction("Settings...", menu)
        act_settings.triggered.connect(self.settings_requested.emit)
        act_hide = QAction("Hide Floating Dot", menu)
        act_hide.triggered.connect(self.hide_dot_requested.emit)
        menu.addAction(act_chat)
        menu.addAction(act_pop)
        menu.addSeparator()
        menu.addAction(act_settings)
        menu.addAction(act_hide)
        menu.exec(global_pos)
