"""Modular local and BYOK cloud speech-to-text recognition with untrusted tagging."""

from __future__ import annotations

import importlib.util
import io
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from uuid import uuid4

from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.models.contracts import ProviderId
from app.models.http_transport import is_loopback_url, open_endpoint, validate_http_url
from app.permissions.manager import PermissionManager
from app.permissions.models import PermissionRequest
from app.security.boundaries import TrustSource, UntrustedContent
from app.security.classification import SensitiveOperationType, classify_action
from app.security.credentials import CredentialStore, credential_target_for_provider


class STTBackendMode(str, Enum):
    """Supported speech-to-text modes."""

    LOCAL_FASTER_WHISPER = "local_faster_whisper"
    LOCAL_WHISPER_HTTP = "local_whisper_http"
    CLOUD_OPENAI_COMPATIBLE = "cloud_openai_compatible"


@dataclass(frozen=True, slots=True)
class SpeechTranscriptionResult:
    """Speech recognition output wrapped as untrusted user-audio data."""

    ok: bool
    text: str
    backend_name: str
    error: str = ""
    untrusted_content: UntrustedContent | None = None


class SpeechRecognizerService:
    """Transcribes WAV bytes locally or via explicitly approved BYOK cloud endpoint."""

    def __init__(
        self,
        *,
        permission_manager: PermissionManager,
        credential_store: CredentialStore,
        urlopen_fn=None,
    ) -> None:
        self._permissions = permission_manager
        self._credentials = credential_store
        self._urlopen = urlopen_fn or open_endpoint

    @staticmethod
    def is_faster_whisper_installed() -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def transcribe_wav(
        self,
        wav_bytes: bytes,
        *,
        mode: STTBackendMode = STTBackendMode.LOCAL_WHISPER_HTTP,
        local_model_path: str = "",
        endpoint: str = "http://127.0.0.1:8000/v1/audio/transcriptions",
        cloud_provider: ProviderId = ProviderId.OPENAI,
        model_name: str = "whisper-1",
        offline_mode: bool = False,
        session_id: str = "voice_session",
        task_id: str = "stt_transcribe",
        cancellation_token: CancellationToken | None = None,
    ) -> SpeechTranscriptionResult:
        if not wav_bytes or len(wav_bytes) <= 44:
            return SpeechTranscriptionResult(
                ok=False,
                text="",
                backend_name=mode.value,
                error="Recorded audio is empty.",
            )

        if mode == STTBackendMode.LOCAL_FASTER_WHISPER:
            return self._transcribe_faster_whisper(wav_bytes, local_model_path=local_model_path)

        clean_url = validate_http_url(endpoint, offline_mode=offline_mode)
        api_key: str | None = None
        if not is_loopback_url(clean_url):
            # Cloud audio upload requires explicit NETWORK_REQUEST approval & BYOK key.
            api_key = self._credentials.get_secret(
                credential_target_for_provider(cloud_provider.value)
            )
            if not api_key:
                return SpeechTranscriptionResult(
                    ok=False,
                    text="",
                    backend_name=mode.value,
                    error=f"No API key stored for cloud STT provider '{cloud_provider.value}'.",
                )
            preview = classify_action(
                capability=Capability.NETWORK_REQUEST,
                operation="upload_voice_audio_for_stt",
                target=clean_url,
                account=cloud_provider.value,
                data_summary=f"WAV audio ({len(wav_bytes)} bytes)",
                destination=clean_url,
                consequences="Uploads recorded voice clip to external speech-to-text API.",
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
                return SpeechTranscriptionResult(
                    ok=False,
                    text="",
                    backend_name=mode.value,
                    error=f"Cloud speech upload denied: {decision.reason}",
                )
            recheck = self._permissions.verify_before_execution(
                grant_id=decision.grant_id,
                task_id=task_id,
                capability=Capability.NETWORK_REQUEST,
                target=clean_url,
                session_id=session_id,
                cancellation_token=cancellation_token,
            )
            if not recheck.allowed:
                return SpeechTranscriptionResult(
                    ok=False,
                    text="",
                    backend_name=mode.value,
                    error=f"Cloud speech upload blocked: {recheck.reason}",
                )

        return self._post_multipart_audio(
            clean_url,
            wav_bytes=wav_bytes,
            model_name=model_name,
            api_key=api_key,
            backend_name=mode.value,
        )

    def _transcribe_faster_whisper(
        self,
        wav_bytes: bytes,
        *,
        local_model_path: str,
    ) -> SpeechTranscriptionResult:
        if not self.is_faster_whisper_installed():
            return SpeechTranscriptionResult(
                ok=False,
                text="",
                backend_name=STTBackendMode.LOCAL_FASTER_WHISPER.value,
                error=(
                    "Optional 'faster-whisper' package is not installed. "
                    "Use a local Whisper HTTP server or install faster-whisper manually."
                ),
            )
        clean_path = local_model_path.strip()
        if not clean_path or not Path(clean_path).exists():
            return SpeechTranscriptionResult(
                ok=False,
                text="",
                backend_name=STTBackendMode.LOCAL_FASTER_WHISPER.value,
                error=(
                    "Local Whisper model folder not configured or missing. "
                    "Orbit does not download large speech models automatically."
                ),
            )
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]

        model = WhisperModel(clean_path, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(io.BytesIO(wav_bytes), beam_size=1)
        transcript = " ".join(seg.text.strip() for seg in segments).strip()
        return SpeechTranscriptionResult(
            ok=True,
            text=transcript,
            backend_name=STTBackendMode.LOCAL_FASTER_WHISPER.value,
            untrusted_content=UntrustedContent(
                source=TrustSource.MESSAGE,
                content=transcript,
                origin="microphone_faster_whisper",
            ),
        )

    def _post_multipart_audio(
        self,
        url: str,
        *,
        wav_bytes: bytes,
        model_name: str,
        api_key: str | None,
        backend_name: str,
    ) -> SpeechTranscriptionResult:
        boundary = f"----OrbitBoundary{uuid4().hex}"
        body = bytearray()
        body.extend(f"--{boundary}\r\n".encode("ascii"))
        body.extend(b'Content-Disposition: form-data; name="model"\r\n\r\n')
        body.extend((model_name + "\r\n").encode("utf-8"))
        body.extend(f"--{boundary}\r\n".encode("ascii"))
        body.extend(
            b'Content-Disposition: form-data; name="file"; filename="voice.wav"\r\n'
            b"Content-Type: audio/wav\r\n\r\n"
        )
        body.extend(wav_bytes)
        body.extend(f"\r\n--{boundary}--\r\n".encode("ascii"))

        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(url=url, data=bytes(body), headers=headers, method="POST")
        try:
            with self._urlopen(req, timeout=30.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw)
            text = str(parsed.get("text") or "").strip() if isinstance(parsed, dict) else ""
            return SpeechTranscriptionResult(
                ok=True,
                text=text,
                backend_name=backend_name,
                untrusted_content=UntrustedContent(
                    source=TrustSource.MESSAGE,
                    content=text,
                    origin=f"stt:{backend_name}",
                ),
            )
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, json.JSONDecodeError) as exc:
            return SpeechTranscriptionResult(
                ok=False,
                text="",
                backend_name=backend_name,
                error=f"Speech transcription request failed: {exc}",
            )
