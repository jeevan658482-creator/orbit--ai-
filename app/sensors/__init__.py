"""Orbit permission-controlled sensor modules (screen, microphone, TTS, camera)."""

from app.sensors.audio import (
    AudioDeviceInfo,
    MicrophoneBackend,
    MicrophoneError,
    MicrophoneService,
    QtMicrophoneBackend,
    compute_pcm16_rms,
    is_packaged_sensor_disabled,
    pcm16_to_wav_bytes,
)
from app.sensors.camera import (
    CameraBackend,
    CameraDeviceInfo,
    CameraError,
    CameraService,
    CapturedPhoto,
    QtCameraBackend,
)
from app.sensors.screen import CapturedScreenshot, ScreenCaptureError, ScreenCaptureService
from app.sensors.speech import (
    SpeechRecognizerService,
    SpeechTranscriptionResult,
    STTBackendMode,
)
from app.sensors.tts import QtTTSBackend, TextToSpeechService, TTSBackend, TTSVoiceInfo

__all__ = [
    "AudioDeviceInfo",
    "CameraBackend",
    "CameraDeviceInfo",
    "CameraError",
    "CameraService",
    "CapturedPhoto",
    "CapturedScreenshot",
    "MicrophoneBackend",
    "MicrophoneError",
    "MicrophoneService",
    "QtCameraBackend",
    "QtMicrophoneBackend",
    "QtTTSBackend",
    "STTBackendMode",
    "ScreenCaptureError",
    "ScreenCaptureService",
    "SpeechRecognizerService",
    "SpeechTranscriptionResult",
    "TTSBackend",
    "TTSVoiceInfo",
    "TextToSpeechService",
    "compute_pcm16_rms",
    "is_packaged_sensor_disabled",
    "pcm16_to_wav_bytes",
]
