"""Permission-controlled Windows microphone capture with level metering and indicator state."""

from __future__ import annotations

import array
import io
import math
import os
import sys
import wave
from dataclasses import dataclass
from threading import Lock
from typing import Callable, Protocol


def is_packaged_sensor_disabled() -> bool:
    """Disable unverified physical audio/video hardware capture in packaged beta builds."""
    return bool(getattr(sys, "frozen", False)) and (
        os.environ.get("ORBIT_ENABLE_EXPERIMENTAL_SENSORS") != "1"
    )

from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.core.lifecycle import EmergencyStopController
from app.permissions.manager import PermissionManager
from app.permissions.models import PermissionRequest
from app.security.classification import classify_action


@dataclass(frozen=True, slots=True)
class AudioDeviceInfo:
    """Detected microphone input device."""

    device_id: str
    description: str
    is_default: bool = False


class MicrophoneError(RuntimeError):
    """Raised when microphone access is denied or hardware capture fails."""


class MicrophoneBackend(Protocol):
    """Pluggable low-level microphone device and PCM capture backend."""

    def list_devices(self) -> list[AudioDeviceInfo]:
        """Return available audio input devices."""

    def start_capture(
        self,
        device_id: str | None,
        *,
        sample_rate: int = 16000,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        """Start capturing 16-bit mono PCM audio."""

    def stop_capture(self) -> bytes:
        """Stop capture, release hardware device, and return WAV bytes."""

    def is_capturing(self) -> bool:
        """Return True while microphone hardware is actively open."""


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute normalized RMS audio level (0.0 to 1.0) from 16-bit signed PCM."""
    if len(pcm_bytes) < 2:
        return 0.0
    usable = pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)]
    samples = array.array("h")
    samples.frombytes(usable)
    if not samples:
        return 0.0
    mean_sq = sum(s * s for s in samples) / len(samples)
    rms = math.sqrt(mean_sq) / 32768.0
    return min(1.0, max(0.0, rms))


def pcm16_to_wav_bytes(pcm_bytes: bytes, *, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes into an in-memory WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class QtMicrophoneBackend:
    """Windows WASAPI microphone backend using PySide6.QtMultimedia."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._source = None
        self._io_device = None
        self._buffer = bytearray()
        self._sample_rate = 16000
        self._on_level: Callable[[float], None] | None = None

    def list_devices(self) -> list[AudioDeviceInfo]:
        if is_packaged_sensor_disabled():
            return []
        os.environ.setdefault("QT_MEDIA_BACKEND", "windows")
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtMultimedia import QMediaDevices

        if QCoreApplication.instance() is None:
            return []
        default_dev = QMediaDevices.defaultAudioInput()
        default_id = bytes(default_dev.id()).decode("utf-8", errors="ignore")
        devices: list[AudioDeviceInfo] = []
        for dev in QMediaDevices.audioInputs():
            did = bytes(dev.id()).decode("utf-8", errors="ignore")
            devices.append(
                AudioDeviceInfo(
                    device_id=did,
                    description=dev.description(),
                    is_default=(did == default_id and bool(did)),
                )
            )
        return devices

    def is_capturing(self) -> bool:
        with self._lock:
            return self._source is not None

    def start_capture(
        self,
        device_id: str | None,
        *,
        sample_rate: int = 16000,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        if is_packaged_sensor_disabled():
            raise MicrophoneError(
                "Physical microphone capture is disabled in Orbit v0.1.0-beta pending hardware verification."
            )
        os.environ.setdefault("QT_MEDIA_BACKEND", "windows")
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

        if QCoreApplication.instance() is None:
            raise MicrophoneError("Microphone capture requires an active Qt application session.")

        with self._lock:
            if self._source is not None:
                return
            inputs = QMediaDevices.audioInputs()
            if not inputs:
                raise MicrophoneError("No microphone devices detected.")
            selected = QMediaDevices.defaultAudioInput()
            if device_id:
                for dev in inputs:
                    if bytes(dev.id()).decode("utf-8", errors="ignore") == device_id:
                        selected = dev
                        break

            fmt = QAudioFormat()
            fmt.setSampleRate(sample_rate)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)

            source = QAudioSource(selected, fmt)
            io_dev = source.start()
            if io_dev is None:
                raise MicrophoneError("Could not open microphone input stream.")
            self._sample_rate = sample_rate
            self._buffer = bytearray()
            self._on_level = on_level
            self._source = source
            self._io_device = io_dev
            io_dev.readyRead.connect(self._on_ready_read)

    def _on_ready_read(self) -> None:
        with self._lock:
            if self._io_device is None:
                return
            chunk = bytes(self._io_device.readAll())
            if not chunk:
                return
            self._buffer.extend(chunk)
            cb = self._on_level
        if cb is not None:
            cb(compute_pcm16_rms(chunk))

    def stop_capture(self) -> bytes:
        with self._lock:
            source = self._source
            io_dev = self._io_device
            self._source = None
            self._io_device = None
            self._on_level = None
            if io_dev is not None:
                try:
                    remaining = bytes(io_dev.readAll())
                    if remaining:
                        self._buffer.extend(remaining)
                except Exception:
                    pass
            pcm = bytes(self._buffer)
            self._buffer.clear()
            rate = self._sample_rate
        if source is not None:
            try:
                source.stop()
                source.deleteLater()
            except Exception:
                pass
        return pcm16_to_wav_bytes(pcm, sample_rate=rate)


class MicrophoneService:
    """Enforces Microphone permissions, visible recording state, and Emergency Stop cleanup."""

    def __init__(
        self,
        *,
        permission_manager: PermissionManager,
        emergency_stop: EmergencyStopController,
        backend: MicrophoneBackend | None = None,
    ) -> None:
        self._permissions = permission_manager
        self._emergency_stop = emergency_stop
        self._backend: MicrophoneBackend = backend or QtMicrophoneBackend()
        self._selected_device_id: str | None = None
        self._active_task_id: str | None = None
        self._last_level: float = 0.0
        self._indicator_callbacks: list[Callable[[bool, float], None]] = []
        self._emergency_stop.register_cleanup_hook(self.force_stop)

    @property
    def is_recording(self) -> bool:
        return self._backend.is_capturing()

    @property
    def selected_device_id(self) -> str | None:
        return self._selected_device_id

    @property
    def last_level(self) -> float:
        return self._last_level

    def register_indicator_listener(self, callback: Callable[[bool, float], None]) -> None:
        self._indicator_callbacks.append(callback)

    def _notify_indicators(self, active: bool, level: float) -> None:
        self._last_level = level
        for cb in self._indicator_callbacks:
            try:
                cb(active, level)
            except Exception:
                pass

    def list_devices(self) -> list[AudioDeviceInfo]:
        return self._backend.list_devices()

    def select_device(self, device_id: str | None) -> None:
        self._selected_device_id = device_id.strip() if device_id else None

    def _authorize_mic(
        self,
        *,
        operation: str,
        session_id: str,
        task_id: str,
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        if self._emergency_stop.is_engaged:
            raise MicrophoneError("Microphone blocked: Emergency Stop is engaged.")
        target = self._selected_device_id or "default_microphone"
        preview = classify_action(
            capability=Capability.MICROPHONE,
            operation=operation,
            target=target,
            destination="local_memory_only",
            consequences="Opens microphone stream with visible recording indicator; audio is not saved automatically.",
        )
        req = PermissionRequest(
            task_id=task_id,
            mode=AssistantMode.POP,
            capability=Capability.MICROPHONE,
            action_preview=preview,
            session_id=session_id,
        )
        decision = self._permissions.authorize(req, cancellation_token=cancellation_token)
        if not decision.allowed:
            raise MicrophoneError(f"Microphone access denied: {decision.reason}")
        recheck = self._permissions.verify_before_execution(
            grant_id=decision.grant_id,
            task_id=task_id,
            capability=Capability.MICROPHONE,
            target=target,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if not recheck.allowed:
            raise MicrophoneError(f"Microphone access blocked: {recheck.reason}")

    def start_recording(
        self,
        *,
        session_id: str = "voice_session",
        task_id: str = "voice_capture",
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        """Start push-to-talk / explicit recording after permission verification."""
        self._authorize_mic(
            operation="start_microphone_recording",
            session_id=session_id,
            task_id=task_id,
            cancellation_token=cancellation_token,
        )
        self._active_task_id = task_id
        self._notify_indicators(True, 0.0)
        try:
            self._backend.start_capture(
                self._selected_device_id,
                on_level=lambda lvl: self._notify_indicators(True, lvl),
            )
        except Exception:
            self._notify_indicators(False, 0.0)
            raise

    def stop_recording(self) -> bytes:
        """Stop recording, release hardware, hide indicator, and return WAV bytes."""
        try:
            wav_bytes = self._backend.stop_capture()
            return wav_bytes
        finally:
            self._active_task_id = None
            self._notify_indicators(False, 0.0)

    def force_stop(self) -> None:
        """Emergency-stop cleanup hook: stops any active microphone capture immediately."""
        if self._backend.is_capturing():
            try:
                self._backend.stop_capture()
            except Exception:
                pass
        self._active_task_id = None
        self._notify_indicators(False, 0.0)
