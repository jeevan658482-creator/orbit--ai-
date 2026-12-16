"""Original programmatic Orbit icon generator for windows and system tray."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


def create_orbit_icon(size: int = 64, *, accent_hex: str = "#38BDF8") -> QIcon:
    """Render a crisp original Orbit mark at multiple sizes."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    margin = max(2, size // 12)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0F172A"))
    painter.drawRoundedRect(0, 0, size, size, size * 0.28, size * 0.28)

    ring_pen = QPen(QColor(accent_hex), max(2.0, size * 0.08))
    painter.setPen(ring_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    ring_rect = pixmap.rect().adjusted(margin * 2, margin * 2, -margin * 2, -margin * 2)
    painter.drawEllipse(ring_rect)

    painter.save()
    painter.translate(size / 2.0, size / 2.0)
    painter.rotate(-24.0)
    orbit_pen = QPen(QColor("#E2E8F0"), max(1.5, size * 0.045))
    orbit_pen.setColor(QColor(226, 232, 240, 190))
    painter.setPen(orbit_pen)
    painter.drawEllipse(
        int(-size * 0.36),
        int(-size * 0.16),
        int(size * 0.72),
        int(size * 0.32),
    )
    painter.restore()

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(accent_hex))
    dot_r = max(2.0, size * 0.085)
    painter.drawEllipse(int(size * 0.72 - dot_r), int(size * 0.33 - dot_r), int(dot_r * 2), int(dot_r * 2))

    painter.end()
    return QIcon(pixmap)
