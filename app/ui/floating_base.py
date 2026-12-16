"""Reusable Lemon AI-inspired floating frameless window base."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QMouseEvent, QScreen, QShortcut
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QSizeGrip, QVBoxLayout, QWidget


class FloatingPopupBase(QWidget):
    """Frameless rounded floating surface with Escape-to-hide, drag, and lightweight fade."""

    def __init__(
        self,
        *,
        always_on_top: bool = True,
        animations_enabled: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._always_on_top = always_on_top
        self._animations_enabled = animations_enabled
        self._drag_offset: QPoint | None = None
        self._has_positioned = False

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._apply_window_flags()

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(12, 12, 12, 12)

        self.card = QFrame(self)
        self.card.setObjectName("FloatingCard")
        outer_layout.addWidget(self.card)

        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 95))
        self.card.setGraphicsEffect(shadow)

        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(14, 12, 14, 12)
        self.card_layout.setSpacing(8)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(120)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.finished.connect(self._on_fade_finished)
        self._hiding_via_anim = False

        self._escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._escape_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._escape_shortcut.activated.connect(self.hide_floating)

    def _apply_window_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        was_visible = self.isVisible()
        self.setWindowFlags(flags)
        if was_visible:
            self.show()

    def set_always_on_top(self, enabled: bool) -> None:
        if self._always_on_top == enabled:
            return
        self._always_on_top = enabled
        self._apply_window_flags()

    def set_animations_enabled(self, enabled: bool) -> None:
        self._animations_enabled = enabled

    def center_on_active_screen(self) -> None:
        screen: QScreen | None = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        x = avail.x() + (avail.width() - self.width()) // 2
        y = avail.y() + max(48, (avail.height() - self.height()) // 4)
        self.move(x, y)
        self._has_positioned = True

    def _clamp_to_screen(self, pt: QPoint) -> QPoint:
        screen = self.screen()
        if screen is None:
            return pt
        avail = screen.availableGeometry()
        max_x = max(avail.x(), avail.right() - self.width() + 1)
        max_y = max(avail.y(), avail.bottom() - self.height() + 1)
        return QPoint(max(avail.x(), min(pt.x(), max_x)), max(avail.y(), min(pt.y(), max_y)))

    def show_floating(self) -> None:
        self._fade_anim.stop()
        self._hiding_via_anim = False
        if not self._has_positioned:
            self.center_on_active_screen()
        else:
            self.move(self._clamp_to_screen(self.pos()))
        if self._animations_enabled:
            self.setWindowOpacity(0.0)
            self.show()
            self.raise_()
            self.activateWindow()
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        else:
            self.setWindowOpacity(1.0)
            self.show()
            self.raise_()
            self.activateWindow()

    def hide_floating(self) -> None:
        if not self.isVisible():
            return
        self._fade_anim.stop()
        if self._animations_enabled:
            self._hiding_via_anim = True
            self._fade_anim.setStartValue(self.windowOpacity())
            self._fade_anim.setEndValue(0.0)
            self._fade_anim.start()
        else:
            self.hide()

    def toggle_floating(self) -> None:
        if self.isVisible() and not self._hiding_via_anim:
            self.hide_floating()
        else:
            self.show_floating()

    def _on_fade_finished(self) -> None:
        if self._hiding_via_anim:
            self._hiding_via_anim = False
            self.hide()
            self.setWindowOpacity(1.0)

    def add_resize_grip(self) -> QSizeGrip:
        return QSizeGrip(self.card)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide_floating()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 58:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(self._clamp_to_screen(event.globalPosition().toPoint() - self._drag_offset))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
