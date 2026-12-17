"""Permission-controlled camera preview and single-image capture using QtMultimedia."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Callable, Protocol

from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.core.lifecycle import EmergencyStopController
from app.models.contracts import ModelDescriptor, ModelGenerationConfig
from app.models.http_transport import is_loopback_url
from app.permissions.manager import PermissionManager
from app.permissions.models import PermissionRequest
from app.security.boundaries import TrustSource, UntrustedContent
from app.security.classification import SensitiveOperationType, classify_action
from app.sensors.audio import is_packaged_sensor_disabled


@dataclass(frozen=True, slots=True)
class CameraDeviceInfo:
    """Detected camera video input device."""

    device_id: str
    description: str
    is_default: bool = False


@dataclass(frozen=True, slots=True)
class CapturedPhoto:
    """Single camera photo held in memory with untrusted metadata."""

    png_bytes: bytes
    width: int
    height: int
    device_name: str
    captured_at: str
    untrusted_source: UntrustedContent


class CameraError(RuntimeError):
    """Raised when camera access is denied, missing, or hardware capture fails."""


class CameraBackend(Protocol):
    """Pluggable camera hardware interface."""

    def list_cameras(self) -> list[CameraDeviceInfo]:
        """Enumerate connected cameras."""

    def start(
        self,
        device_id: str | None,
        *,
        on_frame: Callable[[bytes, int, int], None] | None = None,
    ) -> str:
        """Open camera stream and return active device description."""

    def stop(self) -> None:
        """Stop camera and release hardware resources."""

    def is_active(self) -> bool:
        """Return True while camera hardware is active."""

    def capture_image(self) -> CapturedPhoto:
        """Capture a single PNG image from the active camera."""


class QtCameraBackend:
    """Windows Media Foundation camera backend via PySide6.QtMultimedia."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._camera = None
        self._session = None
        self._sink = None
        self._device_name = ""
        self._latest_png: bytes = b""
        self._latest_size: tuple[int, int] = (0, 0)
        self._on_frame: Callable[[bytes, int, int], None] | None = None

    def list_cameras(self) -> list[CameraDeviceInfo]:
        if is_packaged_sensor_disabled():
            return []
        os.environ.setdefault("QT_MEDIA_BACKEND", "windows")
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtMultimedia import QMediaDevices

        if QCoreApplication.instance() is None:
            return []
        default_cam = QMediaDevices.defaultVideoInput()
        default_id = bytes(default_cam.id()).decode("utf-8", errors="ignore")
        cameras: list[CameraDeviceInfo] = []
        for dev in QMediaDevices.videoInputs():
            did = bytes(dev.id()).decode("utf-8", errors="ignore")
            cameras.append(
                CameraDeviceInfo(
                    device_id=did,
                    description=dev.description(),
                    is_default=(did == default_id and bool(did)),
                )
            )
        return cameras

    def is_active(self) -> bool:
        with self._lock:
            return self._camera is not None

    def start(
        self,
        device_id: str | None,
        *,
        on_frame: Callable[[bytes, int, int], None] | None = None,
    ) -> str:
        if is_packaged_sensor_disabled():
            raise CameraError(
                "Physical camera capture is disabled in Orbit v0.1.0-beta pending hardware verification."
            )
        os.environ.setdefault("QT_MEDIA_BACKEND", "windows")
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink

        if QCoreApplication.instance() is None:
            raise CameraError("Camera capture requires an active Qt application session.")

        with self._lock:
            if self._camera is not None:
                return self._device_name
            cams = QMediaDevices.videoInputs()
            if not cams:
                raise CameraError("No camera devices detected.")
            selected = QMediaDevices.defaultVideoInput()
            if device_id:
                for dev in cams:
                    if bytes(dev.id()).decode("utf-8", errors="ignore") == device_id:
                        selected = dev
                        break

            camera = QCamera(selected)
            session = QMediaCaptureSession()
            sink = QVideoSink()
            session.setCamera(camera)
            session.setVideoSink(sink)
            self._on_frame = on_frame
            sink.videoFrameChanged.connect(self._handle_frame)
            camera.start()
            self._camera = camera
            self._session = session
            self._sink = sink
            self._device_name = selected.description()
            return self._device_name

    def _handle_frame(self, frame) -> None:  # noqa: ANN001
        from PySide6.QtCore import QBuffer, QIODevice

        if not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        png = bytes(buf.data())
        w, h = img.width(), img.height()
        with self._lock:
            self._latest_png = png
            self._latest_size = (w, h)
            cb = self._on_frame
        if cb is not None:
            cb(png, w, h)

    def capture_image(self) -> CapturedPhoto:
        with self._lock:
            if self._camera is None:
                raise CameraError("Camera is not active. Start the camera before capturing an image.")
            if not self._latest_png:
                raise CameraError("No camera frame received yet.")
            png = self._latest_png
            w, h = self._latest_size
            dev_name = self._device_name
        return CapturedPhoto(
            png_bytes=png,
            width=w,
            height=h,
            device_name=dev_name,
            captured_at=datetime.now(timezone.utc).isoformat(),
            untrusted_source=UntrustedContent(
                source=TrustSource.DOCUMENT,
                content=f"camera:{dev_name}:{w}x{h}",
                origin="local_camera",
            ),
        )

    def stop(self) -> None:
        with self._lock:
            cam = self._camera
            session = self._session
            sink = self._sink
            self._camera = None
            self._session = None
            self._sink = None
            self._on_frame = None
            self._latest_png = b""
            self._latest_size = (0, 0)
            self._device_name = ""
        if cam is not None:
            try:
                cam.stop()
                cam.deleteLater()
            except Exception:
                pass
        if session is not None:
            try:
                session.deleteLater()
            except Exception:
                pass
        if sink is not None:
            try:
                sink.deleteLater()
            except Exception:
                pass


class CameraService:
    """Enforces Camera permissions, visible activity indicators, and vision upload consent."""

    def __init__(
        self,
        *,
        permission_manager: PermissionManager,
        emergency_stop: EmergencyStopController,
        backend: CameraBackend | None = None,
    ) -> None:
        self._permissions = permission_manager
        self._emergency_stop = emergency_stop
        self._backend: CameraBackend = backend or QtCameraBackend()
        self._selected_device_id: str | None = None
        self._last_photo: CapturedPhoto | None = None
        self._indicator_callbacks: list[Callable[[bool, str], None]] = []
        self._emergency_stop.register_cleanup_hook(self.stop_camera)

    @property
    def is_active(self) -> bool:
        return self._backend.is_active()

    @property
    def selected_device_id(self) -> str | None:
        return self._selected_device_id

    @property
    def last_photo(self) -> CapturedPhoto | None:
        return self._last_photo

    def register_indicator_listener(self, callback: Callable[[bool, str], None]) -> None:
        self._indicator_callbacks.append(callback)

    def _notify(self, active: bool, device_name: str) -> None:
        for cb in self._indicator_callbacks:
            try:
                cb(active, device_name)
            except Exception:
                pass

    def list_cameras(self) -> list[CameraDeviceInfo]:
        return self._backend.list_cameras()

    def select_camera(self, device_id: str | None) -> None:
        self._selected_device_id = device_id.strip() if device_id else None

    def _authorize_camera(
        self,
        *,
        operation: str,
        session_id: str,
        task_id: str,
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        if self._emergency_stop.is_engaged:
            raise CameraError("Camera blocked: Emergency Stop is engaged.")
        target = self._selected_device_id or "default_camera"
        preview = classify_action(
            capability=Capability.CAMERA,
            operation=operation,
            target=target,
            destination="local_memory_only",
            consequences="Activates camera with visible indicator; no silent cloud upload.",
        )
        req = PermissionRequest(
            task_id=task_id,
            mode=AssistantMode.POP,
            capability=Capability.CAMERA,
            action_preview=preview,
            session_id=session_id,
        )
        decision = self._permissions.authorize(req, cancellation_token=cancellation_token)
        if not decision.allowed:
            raise CameraError(f"Camera access denied: {decision.reason}")
        recheck = self._permissions.verify_before_execution(
            grant_id=decision.grant_id,
            task_id=task_id,
            capability=Capability.CAMERA,
            target=target,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if not recheck.allowed:
            raise CameraError(f"Camera access blocked: {recheck.reason}")

    def start_camera(
        self,
        *,
        session_id: str = "camera_session",
        task_id: str = "camera_preview",
        on_frame: Callable[[bytes, int, int], None] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        self._authorize_camera(
            operation="start_camera_preview",
            session_id=session_id,
            task_id=task_id,
            cancellation_token=cancellation_token,
        )
        dev_name = self._backend.start(self._selected_device_id, on_frame=on_frame)
        self._notify(True, dev_name)
        return dev_name

    def capture_image(
        self,
        *,
        session_id: str = "camera_session",
        task_id: str = "camera_capture",
        cancellation_token: CancellationToken | None = None,
    ) -> CapturedPhoto:
        self._authorize_camera(
            operation="capture_camera_image",
            session_id=session_id,
            task_id=task_id,
            cancellation_token=cancellation_token,
        )
        was_active = self._backend.is_active()
        if not was_active:
            dev_name = self._backend.start(self._selected_device_id)
            self._notify(True, dev_name)
        try:
            photo = self._backend.capture_image()
            self._last_photo = photo
            return photo
        finally:
            if not was_active:
                self.stop_camera()

    def stop_camera(self) -> None:
        self._backend.stop()
        self._notify(False, "")

    def prepare_vision_analysis(
        self,
        *,
        photo: CapturedPhoto,
        model: ModelDescriptor | None,
        config: ModelGenerationConfig,
        task_id: str = "camera_vision",
        session_id: str = "camera_session",
        cancellation_token: CancellationToken | None = None,
    ) -> tuple[bool, str]:
        """Verify multimodal vision availability and explicit cloud consent before upload."""
        from app.agent.contracts import detect_model_capabilities

        caps = detect_model_capabilities(model)
        if not caps.supports_vision:
            name = model.model_id if model is not None else (config.model or "none")
            return (
                False,
                f"Vision-capable AI model unavailable: '{name}' does not support vision. "
                "Select a multimodal vision model in Settings -> AI Providers.",
            )
        if is_loopback_url(config.endpoint):
            return True, f"Local vision model ready ({config.endpoint}); photo stays local."

        preview = classify_action(
            capability=Capability.NETWORK_REQUEST,
            operation="upload_camera_image_to_vision_provider",
            target=config.endpoint,
            account=config.provider_id.value,
            data_summary=f"Camera PNG ({photo.width}x{photo.height}, {len(photo.png_bytes)} bytes)",
            destination=config.endpoint,
            consequences="Uploads captured camera image to external cloud AI provider.",
            sensitive_override=SensitiveOperationType.EXTERNAL_PUBLISH,
        )
        req = PermissionRequest(
            task_id=task_id,
            mode=AssistantMode.POP,
            capability=Capability.NETWORK_REQUEST,
            action_preview=preview,
            session_id=session_id,
        )
        decision = self._permissions.authorize(req, cancellation_token=cancellation_token)
        if not decision.allowed:
            return False, f"External camera image upload denied: {decision.reason}"
        recheck = self._permissions.verify_before_execution(
            grant_id=decision.grant_id,
            task_id=task_id,
            capability=Capability.NETWORK_REQUEST,
            target=config.endpoint,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if not recheck.allowed:
            return False, f"External camera image upload blocked: {recheck.reason}"
        return True, f"External vision upload approved for {config.endpoint}."
