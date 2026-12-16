"""Refined Lemon AI-inspired lightweight floating desktop dot for quick Orbit & Pop access."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget


class FloatingDotWidget(QWidget):
    """Minimal circular floating dot with hover feedback, status color, and screen clamping."""

    chat_requested = Signal()
    pop_requested = Signal()
    emergency_stop_requested = Signal()
    settings_requested = Signal()
    hide_dot_requested = Signal()

    def __init__(self, *, always_on_top: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drag_origin: QPoint | None = None
        self._moved = False
        self._hovered = False
        self._status_mode = "idle"  # "idle" | "active" | "danger"
        self._bg_color = QColor("#121622")
        self._border_color = QColor("#2B344D")
        self._accent = QColor("#38BDF8")

        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(48, 48)
        self.setToolTip("Orbit — Click for Chat · Double-click for Pop · Right-click for menu")
        self._position_default()

    def _position_default(self) -> None:
        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        self.move(avail.right() - 74, avail.bottom() - 96)

    def _clamp_to_screen(self, pt: QPoint) -> QPoint:
        screen = self.screen()
        if screen is None:
            return pt
        avail = screen.availableGeometry()
        return QPoint(
            max(avail.x(), min(pt.x(), avail.right() - self.width() + 1)),
            max(avail.y(), min(pt.y(), avail.bottom() - self.height() + 1)),
        )

    def set_accent(self, hex_color: str) -> None:
        self._accent = QColor(hex_color)
        self.update()

    def set_theme_colors(self, bg_hex: str, border_hex: str, accent_hex: str) -> None:
        self._bg_color = QColor(bg_hex)
        self._border_color = QColor(border_hex)
        self._accent = QColor(accent_hex)
        self.update()

    def set_status_mode(self, mode: str) -> None:
        clean = mode.strip().lower()
        self._status_mode = clean if clean in {"idle", "active", "danger"} else "idle"
        self.update()

    def enterEvent(self, event) -> None:  # noqa: ANN001
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: ANN001
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: ANN001
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        ring_color = self._accent
        if self._status_mode == "danger":
            ring_color = QColor("#EF4444")
        elif self._status_mode == "active":
            ring_color = QColor("#22C55E")

        if self._hovered:
            glow = QColor(ring_color)
            glow.setAlpha(65)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(1, 1, 46, 46)

        painter.setPen(QPen(ring_color if self._hovered else self._border_color, 2.0))
        painter.setBrush(self._bg_color)
        painter.drawEllipse(5, 5, 38, 38)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ring_color)
        dot_size = 12 if self._hovered else 10
        offset = 24 - (dot_size // 2)
        painter.drawEllipse(offset, offset, dot_size, dot_size)
        painter.end()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = None
            self._moved = False
            self.pop_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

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
            self.move(self._clamp_to_screen(event.globalPosition().toPoint() - self._drag_origin))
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
        act_stop = QAction("Emergency Stop", menu)
        act_stop.triggered.connect(self.emergency_stop_requested.emit)
        act_settings = QAction("Settings...", menu)
        act_settings.triggered.connect(self.settings_requested.emit)
        act_hide = QAction("Hide Floating Dot", menu)
        act_hide.triggered.connect(self.hide_dot_requested.emit)
        menu.addAction(act_chat)
        menu.addAction(act_pop)
        menu.addAction(act_stop)
        menu.addSeparator()
        menu.addAction(act_settings)
        menu.addAction(act_hide)
        menu.exec(global_pos)
