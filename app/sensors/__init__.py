"""Orbit permission-controlled sensor modules."""

from app.sensors.screen import CapturedScreenshot, ScreenCaptureError, ScreenCaptureService

__all__ = [
    "CapturedScreenshot",
    "ScreenCaptureError",
    "ScreenCaptureService",
]
