"""Windows native offline text-to-speech service using PySide6.QtTextToSpeech."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class TTSVoiceInfo:
    """Available offline speech synthesis voice."""

    voice_id: str
    name: str
    locale: str = ""


class TTSBackend(Protocol):
    """Pluggable text-to-speech engine interface."""

    def list_voices(self) -> list[TTSVoiceInfo]:
        """Return available voices."""

    def set_voice(self, voice_name: str) -> None:
        """Select a voice by name."""

    def set_rate(self, rate: float) -> None:
        """Set speech rate in [-1.0, 1.0]."""

    def set_volume(self, volume: float) -> None:
        """Set volume in [0.0, 1.0]."""

    def speak(self, text: str) -> None:
        """Speak text aloud."""

    def stop(self) -> None:
        """Stop speaking immediately."""

    def is_speaking(self) -> bool:
        """Return True while speech output is active."""


class QtTTSBackend:
    """Offline Windows SAPI speech synthesizer via PySide6.QtTextToSpeech."""

    def __init__(self) -> None:
        self._engine = None

    def _ensure_engine(self):
        if self._engine is None:
            from PySide6.QtTextToSpeech import QTextToSpeech

            self._engine = QTextToSpeech()
        return self._engine

    def list_voices(self) -> list[TTSVoiceInfo]:
        eng = self._ensure_engine()
        return [
            TTSVoiceInfo(
                voice_id=v.name(),
                name=v.name(),
                locale=v.locale().name(),
            )
            for v in eng.availableVoices()
        ]

    def set_voice(self, voice_name: str) -> None:
        eng = self._ensure_engine()
        clean = voice_name.strip().lower()
        for v in eng.availableVoices():
            if v.name().lower() == clean:
                eng.setVoice(v)
                return

    def set_rate(self, rate: float) -> None:
        eng = self._ensure_engine()
        eng.setRate(max(-1.0, min(1.0, float(rate))))

    def set_volume(self, volume: float) -> None:
        eng = self._ensure_engine()
        eng.setVolume(max(0.0, min(1.0, float(volume))))

    def speak(self, text: str) -> None:
        eng = self._ensure_engine()
        eng.say(text)

    def stop(self) -> None:
        if self._engine is not None:
            self._engine.stop()

    def is_speaking(self) -> bool:
        if self._engine is None:
            return False
        from PySide6.QtTextToSpeech import QTextToSpeech

        return self._engine.state() == QTextToSpeech.State.Speaking


class TextToSpeechService:
    """High-level optional voice output service (text remains default)."""

    def __init__(self, backend: TTSBackend | None = None) -> None:
        self._backend: TTSBackend = backend or QtTTSBackend()
        self._auto_speak: bool = False
        self._rate: float = 0.0
        self._volume: float = 0.85
        self._voice_name: str = ""

    @property
    def auto_speak(self) -> bool:
        return self._auto_speak

    @auto_speak.setter
    def auto_speak(self, enabled: bool) -> None:
        self._auto_speak = bool(enabled)

    @property
    def rate(self) -> float:
        return self._rate

    @property
    def volume(self) -> float:
        return self._volume

    @property
    def voice_name(self) -> str:
        return self._voice_name

    def list_voices(self) -> list[TTSVoiceInfo]:
        return self._backend.list_voices()

    def configure(
        self,
        *,
        voice_name: str | None = None,
        rate: float | None = None,
        volume: float | None = None,
    ) -> None:
        if voice_name is not None and voice_name.strip():
            self._voice_name = voice_name.strip()
            self._backend.set_voice(self._voice_name)
        if rate is not None:
            self._rate = max(-1.0, min(1.0, float(rate)))
            self._backend.set_rate(self._rate)
        if volume is not None:
            self._volume = max(0.0, min(1.0, float(volume)))
            self._backend.set_volume(self._volume)

    def speak(self, text: str) -> bool:
        clean = text.strip()
        if not clean:
            return False
        self._backend.speak(clean[:4000])
        return True

    def stop(self) -> None:
        self._backend.stop()

    def is_speaking(self) -> bool:
        return self._backend.is_speaking()
