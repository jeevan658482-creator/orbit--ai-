"""Permission-controlled screen capture and vision boundary service using MSS."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock

import mss
import mss.tools

from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.models.contracts import ModelDescriptor, ModelGenerationConfig
from app.models.http_transport import is_loopback_url
from app.permissions.manager import PermissionManager
from app.permissions.models import PermissionRequest
from app.security.boundaries import TrustSource, UntrustedContent
from app.security.classification import SensitiveOperationType, classify_action


@dataclass(frozen=True, slots=True)
class CapturedScreenshot:
    """In-memory captured PNG screenshot with metadata (never saved automatically)."""

    png_bytes: bytes
    width: int
    height: int
    mode_label: str
    captured_at: str
    untrusted_source: UntrustedContent


class ScreenCaptureError(RuntimeError):
    """Raised when screen capture fails or is interrupted."""


class ScreenCaptureService:
    """On-demand screenshot capture with active session indicator and emergency stop hook."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active = False
        self._last_capture: CapturedScreenshot | None = None

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return self._active

    @property
    def last_capture(self) -> CapturedScreenshot | None:
        with self._lock:
            return self._last_capture

    def stop_capture_session(self) -> None:
        """Release any ongoing capture state (bound to EmergencyStopController)."""
        with self._lock:
            self._active = False

    def clear_last_capture(self) -> None:
        with self._lock:
            self._last_capture = None

    def _capture_bbox(self, bbox: dict[str, int], mode_label: str) -> CapturedScreenshot:
        if bbox["width"] <= 0 or bbox["height"] <= 0:
            raise ScreenCaptureError("Capture region width and height must be positive.")
        if bbox["width"] > 8192 or bbox["height"] > 8192:
            raise ScreenCaptureError("Capture region exceeds maximum supported dimensions.")
        with self._lock:
            self._active = True
        try:
            with mss.MSS() as sct:
                shot = sct.grab(bbox)
                png_bytes = mss.tools.to_png(shot.rgb, shot.size)
                result = CapturedScreenshot(
                    png_bytes=png_bytes,
                    width=shot.width,
                    height=shot.height,
                    mode_label=mode_label,
                    captured_at=datetime.now(timezone.utc).isoformat(),
                    untrusted_source=UntrustedContent(
                        source=TrustSource.DOCUMENT,
                        content=f"screenshot:{mode_label}:{shot.width}x{shot.height}",
                        origin="local_screen_capture",
                    ),
                )
            with self._lock:
                self._last_capture = result
            return result
        except Exception as exc:
            raise ScreenCaptureError(f"Screen capture failed: {exc}") from exc
        finally:
            with self._lock:
                self._active = False

    def capture_full_screen(self, monitor_index: int = 1) -> CapturedScreenshot:
        """Capture primary (or specified) monitor once on demand."""
        with mss.MSS() as sct:
            monitors = sct.monitors
            if monitor_index < 0 or monitor_index >= len(monitors):
                monitor_index = 1 if len(monitors) > 1 else 0
            bbox = dict(monitors[monitor_index])
        return self._capture_bbox(bbox, f"monitor_{monitor_index}")

    def capture_region(self, left: int, top: int, width: int, height: int) -> CapturedScreenshot:
        """Capture a specific screen rectangle once on demand."""
        return self._capture_bbox(
            {"left": int(left), "top": int(top), "width": int(width), "height": int(height)},
            "selected_region",
        )

    def capture_active_window(self) -> CapturedScreenshot:
        """Capture the active foreground window rectangle on Windows."""
        if sys.platform != "win32":
            return self.capture_full_screen()
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            raise ScreenCaptureError("No active foreground window found.")
        rect = ctypes.wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise ScreenCaptureError("Could not read active window rectangle.")
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width <= 0 or height <= 0:
            raise ScreenCaptureError("Active window has zero area (minimized or hidden).")
        return self._capture_bbox(
            {
                "left": int(rect.left),
                "top": int(rect.top),
                "width": int(width),
                "height": int(height),
            },
            "active_window",
        )

    def prepare_vision_transmission(
        self,
        *,
        screenshot: CapturedScreenshot,
        model: ModelDescriptor | None,
        config: ModelGenerationConfig,
        permission_manager: PermissionManager,
        task_id: str,
        session_id: str,
        cancellation_token: CancellationToken | None = None,
    ) -> tuple[bool, str]:
        """Verify model vision support and explicit external upload consent before any transfer."""
        from app.agent.contracts import detect_model_capabilities

        caps = detect_model_capabilities(model)
        if not caps.supports_vision:
            model_name = model.model_id if model is not None else (config.model or "none")
            return (
                False,
                f"Vision model unavailable: '{model_name}' does not support vision. "
                "Select a vision-capable model in Settings -> AI Providers.",
            )

        if is_loopback_url(config.endpoint):
            return (
                True,
                f"Local vision endpoint authorized ({config.endpoint}); screenshot stays on this PC.",
            )

        # External cloud transmission requires explicit one-use confirmation.
        preview = classify_action(
            capability=Capability.NETWORK_REQUEST,
            operation="upload_screenshot_to_vision_provider",
            target=config.endpoint,
            account=config.provider_id.value,
            data_summary=f"{screenshot.mode_label} PNG ({screenshot.width}x{screenshot.height}, {len(screenshot.png_bytes)} bytes)",
            destination=config.endpoint,
            consequences="Transmits captured screenshot image to external cloud AI provider.",
            sensitive_override=SensitiveOperationType.EXTERNAL_PUBLISH,
        )
        req = PermissionRequest(
            task_id=task_id,
            mode=AssistantMode.POP,
            capability=Capability.NETWORK_REQUEST,
            action_preview=preview,
            session_id=session_id,
        )
        decision = permission_manager.authorize(req, cancellation_token=cancellation_token)
        if not decision.allowed:
            return False, f"External screenshot upload blocked: {decision.reason}"

        recheck = permission_manager.verify_before_execution(
            grant_id=decision.grant_id,
            task_id=task_id,
            capability=Capability.NETWORK_REQUEST,
            target=config.endpoint,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if not recheck.allowed:
            return False, f"External screenshot upload blocked before send: {recheck.reason}"
        return True, f"Explicit external vision upload approved for {config.endpoint}."
