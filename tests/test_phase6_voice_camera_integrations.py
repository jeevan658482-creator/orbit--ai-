"""Phase 6 tests: voice, TTS, camera, connectors, app discovery, Pop workflows, and security."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Callable, Iterator, Mapping

os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.agent.planner import PlanningTelemetry
from app.automation.apps_and_windows import InstalledAppInfo, RunningAppInfo
from app.automation.browser import BrowserPageSnapshot
from app.core.bootstrap import create_application_context
from app.core.contracts import AssistantMode, CancellationToken, Capability, TaskState
from app.integrations.base import IntegrationStatus
from app.integrations.browsers import BrowserConnector, DetectedBrowser, detect_installed_browsers
from app.integrations.dev_tools import DevToolsConnector, detect_dev_tools
from app.integrations.discovery import InstalledAppDiscoveryService
from app.integrations.google_workspace import GoogleOAuthClientConfig, GoogleWorkspaceConnector
from app.integrations.microsoft_office import MicrosoftOfficeConnector, detect_microsoft_office
from app.models.contracts import (
    ModelDescriptor,
    ModelGenerationConfig,
    ProviderId,
)
from app.permissions.models import ApprovalResponse, AutonomyLevel, PermissionLevel, PermissionRequest
from app.security.boundaries import SecurityBoundaryError, TrustSource, UntrustedContent
from app.security.credentials import InMemoryCredentialStore, credential_target_for_provider
from app.sensors.audio import (
    AudioDeviceInfo,
    MicrophoneError,
    QtMicrophoneBackend,
    compute_pcm16_rms,
    pcm16_to_wav_bytes,
)
from app.sensors.camera import CameraDeviceInfo, CameraError, CapturedPhoto, QtCameraBackend
from app.sensors.speech import STTBackendMode
from app.sensors.tts import TTSVoiceInfo
from app.settings.store import SettingsStore
from app.ui.controller import OrbitDesktopApp


class _ScriptedPrompt:
    def __init__(self, *, approve: bool = True, level: PermissionLevel = PermissionLevel.ALLOW_FOR_SESSION) -> None:
        self.approve = approve
        self.level = level
        self.requests: list[PermissionRequest] = []

    def request_approval(self, request: PermissionRequest) -> ApprovalResponse:
        self.requests.append(request)
        if not self.approve:
            return ApprovalResponse(False, PermissionLevel.DENIED, True, reason="Denied in test")
        lvl = PermissionLevel.ASK_EVERY_TIME if len(self.requests) and request.action_preview.requires_explicit_confirmation else self.level
        return ApprovalResponse(True, lvl, True, reason="Approved in test")


class _FakeMicBackend:
    def __init__(self) -> None:
        self._capturing = False
        self.stop_calls = 0

    def list_devices(self) -> list[AudioDeviceInfo]:
        return [
            AudioDeviceInfo(device_id="mic_1", description="Synthetic Orbit Mic", is_default=True),
        ]

    def is_capturing(self) -> bool:
        return self._capturing

    def start_capture(
        self,
        device_id: str | None = None,
        *,
        sample_rate: int = 16000,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        del device_id, sample_rate
        self._capturing = True
        if on_level is not None:
            on_level(0.42)

    def stop_capture(self) -> bytes:
        self._capturing = False
        self.stop_calls += 1
        pcm = (b"\x10\x00\xe0\xff" * 400)
        return pcm16_to_wav_bytes(pcm, sample_rate=16000)


class _FakeCameraBackend:
    def __init__(self) -> None:
        self._active = False
        self.stop_calls = 0
        self.last_on_frame = None

    def list_cameras(self) -> list[CameraDeviceInfo]:
        return [CameraDeviceInfo(device_id="cam_1", description="Synthetic Orbit Camera", is_default=True)]

    def is_active(self) -> bool:
        return self._active

    def start(
        self,
        device_id: str | None = None,
        *,
        on_frame: Callable[[bytes, int, int], None] | None = None,
    ) -> str:
        del device_id
        self._active = True
        self.last_on_frame = on_frame
        return "Synthetic Orbit Camera"

    def capture_image(self) -> CapturedPhoto:
        if not self._active:
            raise CameraError("Camera not started")
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage

        img = QImage(2, 2, QImage.Format.Format_RGB32)
        img.fill(0xFF38BDF8)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        tiny_png = bytes(buf.data())
        return CapturedPhoto(
            png_bytes=tiny_png,
            width=2,
            height=2,
            device_name="Synthetic Orbit Camera",
            captured_at="2026-12-16T00:00:00Z",
            untrusted_source=UntrustedContent(
                source=TrustSource.DOCUMENT,
                content="camera:Synthetic:1x1",
                origin="local_camera",
            ),
        )

    def stop(self) -> None:
        if self._active:
            self.stop_calls += 1
        self._active = False


class _FakeTTSBackend:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stopped = 0
        self.rate = 0.0
        self.volume = 0.85
        self.voice = "Microsoft Zira Desktop"

    def list_voices(self) -> list[TTSVoiceInfo]:
        return [TTSVoiceInfo(voice_id="zira", name="Microsoft Zira Desktop", locale="en-US")]

    def set_voice(self, voice_name: str) -> None:
        self.voice = voice_name

    def set_rate(self, rate: float) -> None:
        self.rate = rate

    def set_volume(self, volume: float) -> None:
        self.volume = volume

    def speak(self, text: str) -> None:
        self.spoken.append(text)

    def stop(self) -> None:
        self.stopped += 1

    def is_speaking(self) -> bool:
        return False


class _MockHttpTransport:
    def __init__(self, handler: Callable[[str, str, Mapping[str, object] | None], dict[str, object]]) -> None:
        self._handler = handler
        self.requests: list[tuple[str, str, Mapping[str, object] | None, Mapping[str, str] | None]] = []

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        payload: Mapping[str, object] | None = None,
        timeout_seconds: float = 60.0,
        cancellation_token: CancellationToken | None = None,
    ) -> dict[str, object]:
        del timeout_seconds, cancellation_token
        self.requests.append((method, url, payload, headers))
        return self._handler(method, url, payload)

    def stream_lines(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        payload: Mapping[str, object] | None = None,
        timeout_seconds: float = 60.0,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        del method, url, headers, payload, timeout_seconds, cancellation_token
        return iter(())


class _FakeBrowserBackend:
    def __init__(self) -> None:
        self._open = False
        self._url = ""
        self.closed_count = 0
        self.captcha_mode = False

    @property
    def is_open(self) -> bool:
        return self._open

    def open_url(self, url: str, *, timeout_ms: int = 15000) -> BrowserPageSnapshot:
        del timeout_ms
        self._open = True
        self._url = url
        return self.get_page_info()

    def get_page_info(self) -> BrowserPageSnapshot:
        body = (
            "Please complete reCAPTCHA to verify you are human"
            if self.captcha_mode
            else "Welcome to Orbit synthetic test page."
        )
        return BrowserPageSnapshot(
            url=self._url or "https://example.org",
            title="Captcha Gate" if self.captcha_mode else "Orbit Synthetic Page",
            text_excerpt=UntrustedContent(source=TrustSource.WEBPAGE, content=body, origin=self._url or "https://example.org"),
            links=[{"text": "Docs", "href": "https://example.org/docs"}],
            inputs=[{"selector": "input[name='q']", "type": "text"}],
            buttons=["Search"],
        )

    def click_element(self, selector: str, *, timeout_ms: int = 5000) -> BrowserPageSnapshot:
        del selector, timeout_ms
        return self.get_page_info()

    def fill_input(self, selector: str, value: str, *, timeout_ms: int = 5000) -> BrowserPageSnapshot:
        del timeout_ms
        return BrowserPageSnapshot(
            url=self._url or "https://example.org",
            title="Orbit Synthetic Page",
            text_excerpt=UntrustedContent(
                source=TrustSource.WEBPAGE,
                content=f"Filled {selector}={value}",
                origin=self._url or "https://example.org",
            ),
        )

    def close(self) -> None:
        self._open = False
        self.closed_count += 1


class Phase6VoiceCameraIntegrationsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_microphone_device_detection_permission_recording_and_tts(self) -> None:
        real_devices = QtMicrophoneBackend().list_devices()
        self.assertIsInstance(real_devices, list)

        with tempfile.TemporaryDirectory() as tmp:
            mic_backend = _FakeMicBackend()
            tts_backend = _FakeTTSBackend()
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
                mic_backend=mic_backend,
                tts_backend=tts_backend,
            )
            try:
                self.assertEqual(len(ctx.microphone_service.list_devices()), 1)
                self.assertGreater(compute_pcm16_rms(b"\x00\x40\x00\xc0"), 0.1)

                # Denied by default
                with self.assertRaises(MicrophoneError):
                    ctx.microphone_service.start_recording()
                self.assertFalse(ctx.microphone_service.is_recording)

                # Visible recording indicator & WAV capture once permitted
                indicator_events: list[tuple[bool, float]] = []
                ctx.microphone_service.register_indicator_listener(
                    lambda active, lvl: indicator_events.append((active, lvl))
                )
                ctx.policy.set_level(Capability.MICROPHONE, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))
                ctx.microphone_service.start_recording(task_id="t1", session_id="s1")
                self.assertTrue(ctx.microphone_service.is_recording)
                wav = ctx.microphone_service.stop_recording()
                self.assertFalse(ctx.microphone_service.is_recording)
                self.assertTrue(wav.startswith(b"RIFF"))
                self.assertTrue(indicator_events[0][0])
                self.assertFalse(indicator_events[-1][0])

                # TTS offline voice list, configure, speak, stop
                voices = ctx.tts_service.list_voices()
                self.assertEqual(voices[0].name, "Microsoft Zira Desktop")
                ctx.tts_service.configure(voice_name="Microsoft Zira Desktop", rate=0.25, volume=0.9)
                self.assertTrue(ctx.tts_service.speak("Orbit response ready."))
                self.assertEqual(tts_backend.spoken, ["Orbit response ready."])
                ctx.tts_service.stop()
                self.assertEqual(tts_backend.stopped, 1)
            finally:
                ctx.storage.close()

    def test_speech_to_text_local_http_faster_whisper_and_cloud_consent(self) -> None:
        class _MockResp:
            def __init__(self, body: bytes) -> None:
                self._body = body

            def read(self) -> bytes:
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        captured_urls: list[str] = []

        def _mock_urlopen(req, timeout: float = 30.0):
            del timeout
            captured_urls.append(req.full_url)
            return _MockResp(json.dumps({"text": "Create a summary document"}).encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            creds = InMemoryCredentialStore()
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=creds,
            )
            ctx.speech_service._urlopen = _mock_urlopen  # noqa: SLF001
            try:
                wav = pcm16_to_wav_bytes(b"\x10\x00\x20\x00" * 100)
                res = ctx.speech_service.transcribe_wav(
                    wav,
                    mode=STTBackendMode.LOCAL_WHISPER_HTTP,
                    endpoint="http://127.0.0.1:8000/v1/audio/transcriptions",
                )
                self.assertTrue(res.ok, res.error)
                self.assertEqual(res.text, "Create a summary document")
                self.assertEqual(res.untrusted_content.source, TrustSource.MESSAGE)
                self.assertEqual(captured_urls, ["http://127.0.0.1:8000/v1/audio/transcriptions"])

                # Local faster-whisper without model folder refuses gracefully (no auto-download)
                fw = ctx.speech_service.transcribe_wav(
                    wav,
                    mode=STTBackendMode.LOCAL_FASTER_WHISPER,
                    local_model_path="",
                )
                self.assertFalse(fw.ok)

                # Cloud STT blocked when offline_mode=True or NETWORK_REQUEST denied
                creds.set_secret(credential_target_for_provider("openai"), "sk-test-secret-key-123456")
                cloud_denied = ctx.speech_service.transcribe_wav(
                    wav,
                    mode=STTBackendMode.CLOUD_OPENAI_COMPATIBLE,
                    endpoint="https://api.openai.com/v1/audio/transcriptions",
                    cloud_provider=ProviderId.OPENAI,
                    offline_mode=False,
                )
                self.assertFalse(cloud_denied.ok)
                self.assertIn("denied", cloud_denied.error.lower())
            finally:
                ctx.storage.close()

    def test_camera_detection_permission_capture_release_and_vision_check(self) -> None:
        real_cams = QtCameraBackend().list_cameras()
        self.assertIsInstance(real_cams, list)

        # Verify packaged frozen beta disables unverified hardware mic/camera enumeration and capture cleanly
        from unittest.mock import patch
        from app.sensors.audio import is_packaged_sensor_disabled

        with patch("app.sensors.audio.sys.frozen", True, create=True), patch.dict(
            os.environ, {"ORBIT_ENABLE_EXPERIMENTAL_SENSORS": ""}
        ):
            self.assertTrue(is_packaged_sensor_disabled())
            self.assertEqual(QtMicrophoneBackend().list_devices(), [])
            self.assertEqual(QtCameraBackend().list_cameras(), [])
            with self.assertRaises(MicrophoneError):
                QtMicrophoneBackend().start_capture(None)
            with self.assertRaises(CameraError):
                QtCameraBackend().start(None)

        with tempfile.TemporaryDirectory() as tmp:
            cam_backend = _FakeCameraBackend()
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
                camera_backend=cam_backend,
            )
            try:
                self.assertEqual(len(ctx.camera_service.list_cameras()), 1)
                with self.assertRaises(CameraError):
                    ctx.camera_service.capture_image()

                events: list[tuple[bool, str]] = []
                ctx.camera_service.register_indicator_listener(lambda a, d: events.append((a, d)))
                ctx.policy.set_level(Capability.CAMERA, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))
                photo = ctx.camera_service.capture_image()
                self.assertEqual(photo.width, 2)
                self.assertFalse(ctx.camera_service.is_active)  # Auto-released after single capture
                self.assertEqual(cam_backend.stop_calls, 1)
                self.assertTrue(events[0][0])
                self.assertFalse(events[-1][0])

                # Non-vision model rejected clearly
                text_only_model = ModelDescriptor(
                    model_id="llama-text-only",
                    display_name="Text Only",
                    provider_id=ProviderId.LM_STUDIO,
                    supports_vision=False,
                )
                ok_non_vis, msg_non_vis = ctx.camera_service.prepare_vision_analysis(
                    photo=photo,
                    model=text_only_model,
                    config=ModelGenerationConfig(
                        provider_id=ProviderId.LM_STUDIO,
                        model="llama-text-only",
                        endpoint="http://127.0.0.1:1234/v1",
                    ),
                )
                self.assertFalse(ok_non_vis)
                self.assertIn("vision", msg_non_vis.lower())

                # Vision model on remote endpoint blocked when NETWORK_REQUEST denied
                vis_model = ModelDescriptor(
                    model_id="gpt-4o",
                    display_name="GPT-4o",
                    provider_id=ProviderId.OPENAI,
                    supports_vision=True,
                )
                ok_cloud, msg_cloud = ctx.camera_service.prepare_vision_analysis(
                    photo=photo,
                    model=vis_model,
                    config=ModelGenerationConfig(
                        provider_id=ProviderId.OPENAI,
                        model="gpt-4o",
                        endpoint="https://api.openai.com/v1",
                    ),
                )
                self.assertFalse(ok_cloud)
                self.assertIn("denied", msg_cloud.lower())
            finally:
                ctx.storage.close()

    def test_google_workspace_oauth_pkce_actions_redaction_and_disconnect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            def _handle_google(method: str, url: str, payload: Mapping[str, object] | None) -> dict[str, object]:
                if "oauth2.googleapis.com/token" in url:
                    return {
                        "access_token": "ya29.mock-access-token-xyz",
                        "refresh_token": "1//mock-refresh-token",
                        "expires_in": 3600,
                        "scope": "https://www.googleapis.com/auth/drive.file",
                    }
                if "www.googleapis.com/drive/v3/files" in url and method == "GET":
                    return {"files": [{"id": "file_1", "name": "Quarterly Plan.docx"}]}
                if "docs.googleapis.com/v1/documents" in url and method == "POST":
                    return {"documentId": "doc_123", "title": str((payload or {}).get("title", ""))}
                if "gmail.googleapis.com/gmail/v1/users/me/drafts" in url:
                    return {"id": "draft_1"}
                if "gmail.googleapis.com/gmail/v1/users/me/messages/send" in url:
                    return {"id": "sent_1"}
                return {"ok": True}

            transport = _MockHttpTransport(_handle_google)
            creds = InMemoryCredentialStore()
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=creds,
                transport=transport,
            )
            try:
                gw = ctx.connector_registry.get("google_workspace")
                self.assertIsInstance(gw, GoogleWorkspaceConnector)
                assert isinstance(gw, GoogleWorkspaceConnector)
                st0, _ = gw.get_status()
                self.assertEqual(st0, IntegrationStatus.CONFIGURATION_REQUIRED)

                gw.save_oauth_client(
                    GoogleOAuthClientConfig(client_id="client-123.apps.googleusercontent.com", client_secret="secret-xyz")
                )
                st1, _ = gw.get_status()
                self.assertEqual(st1, IntegrationStatus.DISCONNECTED)

                auth_url, state, verifier = gw.build_pkce_auth_url(services=("drive", "docs", "gmail_read"))
                self.assertIn("code_challenge_method=S256", auth_url)
                self.assertTrue(state)
                ex = gw.exchange_authorization_code(code="mock-code", code_verifier=verifier)
                self.assertTrue(ex["connected"])

                # Permissions still denied by default -> status reports PERMISSION_REQUIRED
                st2, _ = gw.get_status()
                self.assertEqual(st2, IntegrationStatus.PERMISSION_REQUIRED)

                ctx.policy.set_level(Capability.EXTERNAL_INTEGRATIONS, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.NETWORK_REQUEST, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))
                st3, _ = gw.get_status()
                self.assertEqual(st3, IntegrationStatus.CONNECTED)

                res = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="docs_create_document",
                    arguments={"title": "Orbit Spec"},
                    task_id="gw_1",
                    session_id="gw_sess",
                )
                self.assertTrue(res.ok)
                self.assertEqual(res.data["documentId"], "doc_123")

                # Explicit confirmation required for sending Gmail:
                # 1) Denied by default when EXTERNAL_SEND is DENIED
                prompt = _ScriptedPrompt(approve=False)
                ctx.permission_manager.set_approval_prompt(prompt)
                send_default_denied = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="gmail_send_message",
                    arguments={"to": "user@example.com", "subject": "Hi", "body": "Test"},
                    task_id="gw_2a",
                    session_id="gw_sess",
                )
                self.assertFalse(send_default_denied.ok)

                # 2) Even if EXTERNAL_SEND is ALLOW_FOR_SESSION, fresh confirmation is STILL prompted
                ctx.policy.set_level(Capability.EXTERNAL_SEND, PermissionLevel.ALLOW_FOR_SESSION)
                send_res = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="gmail_send_message",
                    arguments={"to": "user@example.com", "subject": "Hi", "body": "Test"},
                    task_id="gw_2b",
                    session_id="gw_sess",
                )
                self.assertFalse(send_res.ok)
                self.assertEqual(len(prompt.requests), 1)
                self.assertTrue(prompt.requests[0].action_preview.requires_explicit_confirmation)

                # Disconnect clears tokens
                gw.disconnect()
                st4, _ = gw.get_status()
                self.assertEqual(st4, IntegrationStatus.DISCONNECTED)
                # Ensure tokens never leaked into audit logs
                audit_dump = json.dumps([e.to_dict() for e in ctx.audit_sink.list_events()])
                self.assertNotIn("ya29.mock-access-token-xyz", audit_dump)
                self.assertNotIn("secret-xyz", audit_dump)
            finally:
                ctx.storage.close()

    def test_microsoft_office_detection_and_real_docx_xlsx_pptx_generation(self) -> None:
        det = detect_microsoft_office()
        self.assertTrue(det.openxml_ready)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
            )
            try:
                ctx.policy.allowed_directories = [str(root)]
                ctx.policy.set_level(Capability.FILES_READ, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.FILES_WRITE, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.APP_CONTROL, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))

                office = ctx.connector_registry.get("microsoft_office")
                self.assertIsInstance(office, MicrosoftOfficeConnector)
                st, _ = office.get_status()
                self.assertEqual(st, IntegrationStatus.CONNECTED)

                docx_path = root / "report.docx"
                r1 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="word_create_document",
                    arguments={"path": str(docx_path), "title": "Orbit Brief", "paragraphs": ["Line one."]},
                    task_id="off_1",
                    session_id="off_s",
                )
                self.assertTrue(r1.ok)
                self.assertTrue(docx_path.exists())

                r2 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="word_append_text",
                    arguments={"path": str(docx_path), "heading": "Summary", "text": "Line two.", "bold": True},
                    task_id="off_2",
                    session_id="off_s",
                )
                self.assertTrue(r2.ok)

                r3 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="word_read_document",
                    arguments={"path": str(docx_path)},
                    task_id="off_3",
                    session_id="off_s",
                )
                self.assertTrue(r3.ok)
                self.assertIsInstance(r3.data["content"], UntrustedContent)
                self.assertIn("Line two.", r3.data["content"].content)

                xlsx_path = root / "budget.xlsx"
                r4 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="excel_create_workbook",
                    arguments={"path": str(xlsx_path), "sheet_name": "Items", "rows": [["Item", "Cost"], ["PC", 0]]},
                    task_id="off_4",
                    session_id="off_s",
                )
                self.assertTrue(r4.ok)
                r5 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="excel_update_cells",
                    arguments={"path": str(xlsx_path), "sheet_name": "Items", "cell_updates": {"B2": 42}},
                    task_id="off_5",
                    session_id="off_s",
                )
                self.assertTrue(r5.ok)
                r6 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="excel_read_range",
                    arguments={"path": str(xlsx_path), "sheet_name": "Items", "cell_range": "A1:B2"},
                    task_id="off_6",
                    session_id="off_s",
                )
                self.assertTrue(r6.ok)
                self.assertEqual(r6.data["rows"][1][1], 42)

                pptx_path = root / "deck.pptx"
                r7 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="powerpoint_create_presentation",
                    arguments={"path": str(pptx_path), "title": "Orbit Deck", "subtitle": "Phase 6"},
                    task_id="off_7",
                    session_id="off_s",
                )
                self.assertTrue(r7.ok)
                r8 = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="powerpoint_add_slide",
                    arguments={"path": str(pptx_path), "slide_title": "Key Points", "bullets": ["Safe", "Local-first"]},
                    task_id="off_8",
                    session_id="off_s",
                )
                self.assertTrue(r8.ok)
                self.assertEqual(r8.data["slide_count"], 2)

                # Reject outside allowlist
                bad = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="word_create_document",
                    arguments={"path": r"C:\Windows\System32\evil.docx", "title": "No"},
                    task_id="off_bad",
                    session_id="off_s",
                )
                self.assertFalse(bad.ok)
            finally:
                ctx.storage.close()

    def test_browsers_dev_tools_discovery_and_security_gates(self) -> None:
        self.assertIsInstance(detect_installed_browsers(), list)
        self.assertIsInstance(detect_dev_tools(), list)

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "repo"
            proj.mkdir()
            (proj / "note.py").write_text("print('orbit')\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(proj), "init"], capture_output=True, check=False)

            browser_backend = _FakeBrowserBackend()
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
                browser_backend=browser_backend,
            )
            try:
                ctx.policy.allowed_directories = [str(proj)]
                ctx.policy.set_level(Capability.BROWSER_AUTOMATION, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.FILES_READ, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.FILES_WRITE, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.APP_CONTROL, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))

                nav = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="browser_navigate",
                    arguments={"url": "https://example.org"},
                    task_id="br_1",
                    session_id="br_s",
                )
                self.assertTrue(nav.ok)

                # CAPTCHA / auth wall strictly blocks automation
                browser_backend.captcha_mode = True
                blocked = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="browser_read_page",
                    arguments={},
                    task_id="br_2",
                    session_id="br_s",
                )
                self.assertFalse(blocked.ok)
                self.assertIn("captcha", blocked.error.lower())
                browser_backend.captcha_mode = False

                # DevToolsConnector safe git status & rejection of .env write and shell injection
                gs = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="dev_git_status",
                    arguments={"project_path": str(proj)},
                    task_id="dev_1",
                    session_id="dev_s",
                )
                self.assertTrue(gs.ok)

                env_bad = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="dev_write_source_file",
                    arguments={"path": str(proj / ".env"), "content": "API_KEY=bad"},
                    task_id="dev_2",
                    session_id="dev_s",
                )
                self.assertFalse(env_bad.ok)

                dev_conn = ctx.connector_registry.get("dev_tools")
                assert isinstance(dev_conn, DevToolsConnector)
                with self.assertRaises(SecurityBoundaryError):
                    dev_conn.execute_action(
                        "dev_run_approved_task",
                        {"argv": ["python", "-c", "import os; os.system('calc')"]},
                    )
                with self.assertRaises(SecurityBoundaryError):
                    dev_conn.execute_action(
                        "dev_run_approved_task",
                        {"argv": ["python", "--version && dir"]},
                    )

                # InstalledAppDiscovery manual refresh & connector toggle
                discovery = InstalledAppDiscoveryService(
                    connector_registry=ctx.connector_registry,
                    policy=ctx.policy,
                    installed_lister=lambda: [
                        InstalledAppInfo(name="Google Chrome", target_path=r"C:\Chrome\chrome.exe"),
                        InstalledAppInfo(name="Custom Notepad", target_path=r"C:\notepad.exe"),
                    ],
                    running_lister=lambda: [
                        RunningAppInfo(hwnd=1, title="Google Chrome", pid=100, process_name="chrome.exe")
                    ],
                )
                entries = discovery.refresh()
                self.assertEqual(len(entries), 2)
                self.assertEqual(entries[0].connector_id, "browsers")
                self.assertTrue(entries[0].is_running)

                self.assertTrue(discovery.set_connector_enabled("browsers", False))
                br_conn = ctx.connector_registry.get("browsers")
                assert isinstance(br_conn, BrowserConnector)
                st_disabled, _ = br_conn.get_status()
                self.assertEqual(st_disabled, IntegrationStatus.DISCONNECTED)
            finally:
                ctx.storage.close()

    def test_multistep_pop_connector_workflow_and_emergency_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "docs_out"
            work.mkdir()
            target_docx = work / "project_plan.docx"

            plan_json = json.dumps(
                {
                    "reasoning_summary": "Create and populate a Word document inside the approved folder.",
                    "steps": [
                        {
                            "title": "Create Word document",
                            "description": "Create Word document",
                            "tool_name": "word_create_document",
                            "arguments": {"path": str(target_docx), "title": "Orbit Plan"},
                            "expected_outcome": "Document created on disk",
                        },
                        {
                            "title": "Append summary text",
                            "description": "Append summary text to Word document",
                            "tool_name": "word_append_text",
                            "arguments": {"path": str(target_docx), "text": "Phase 6 multistep complete."},
                            "expected_outcome": "Paragraph count updated",
                        },
                    ],
                }
            )
            transport = _MockHttpTransport(
                lambda _m, _u, _p: {"choices": [{"message": {"content": plan_json}}]}
            )
            mic_backend = _FakeMicBackend()
            cam_backend = _FakeCameraBackend()
            browser_backend = _FakeBrowserBackend()

            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
                transport=transport,
                mic_backend=mic_backend,
                camera_backend=cam_backend,
                browser_backend=browser_backend,
                config_supplier=lambda: ModelGenerationConfig(
                    provider_id=ProviderId.LM_STUDIO,
                    model="local-model",
                    endpoint="http://127.0.0.1:1234/v1",
                ),
            )
            try:
                ctx.policy.autonomy_level = AutonomyLevel.AUTONOMOUS_BOUNDED
                ctx.policy.allowed_directories = [str(work)]
                ctx.policy.set_level(Capability.FILES_WRITE, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.FILES_READ, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.MICROPHONE, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.policy.set_level(Capability.CAMERA, PermissionLevel.ALLOW_FOR_SESSION)
                ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))

                instruction = f"Create {target_docx} and append summary text."
                cfg = ModelGenerationConfig(
                    provider_id=ProviderId.LM_STUDIO,
                    model="local-model",
                    endpoint="http://127.0.0.1:1234/v1",
                )
                task = ctx.lifecycle.create_task(AssistantMode.POP, instruction)
                tel = PlanningTelemetry()
                obj, plan, caps = ctx.agent_engine.prepare_plan(
                    instruction,
                    task=task,
                    session_id="pop_wf",
                    model_config=cfg,
                    telemetry=tel,
                )
                report = ctx.agent_engine.run_plan(
                    task=task,
                    objective=obj,
                    plan=plan,
                    capabilities=caps,
                    session_id="pop_wf",
                    telemetry=tel,
                )
                self.assertEqual(report.status, TaskState.COMPLETED)
                self.assertTrue(target_docx.exists())

                read_res = ctx.tool_executor.execute(
                    mode=AssistantMode.POP,
                    tool_name="word_read_document",
                    arguments={"path": str(target_docx)},
                    task_id="verify_doc",
                    session_id="pop_wf",
                )
                self.assertTrue(read_res.ok)
                self.assertIn("Phase 6 multistep complete.", read_res.data["content"].content)

                # Start mic + camera, then engage Emergency Stop -> both stop and release immediately
                ctx.microphone_service.start_recording(task_id="mic_run", session_id="pop_wf")
                ctx.camera_service.start_camera(task_id="cam_run", session_id="pop_wf")
                self.assertTrue(ctx.microphone_service.is_recording)
                self.assertTrue(ctx.camera_service.is_active)

                ctx.emergency_stop.engage("Test emergency stop during Phase 6 sensor operations")
                self.assertFalse(ctx.microphone_service.is_recording)
                self.assertFalse(ctx.camera_service.is_active)
                self.assertGreaterEqual(mic_backend.stop_calls, 1)
                self.assertGreaterEqual(cam_backend.stop_calls, 1)
            finally:
                ctx.storage.close()

    def test_phase6_ui_integrations_dashboard_chat_mic_tts_and_pop_camera(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
                mic_backend=_FakeMicBackend(),
                camera_backend=_FakeCameraBackend(),
                tts_backend=_FakeTTSBackend(),
            )
            store = SettingsStore(path=Path(tmp) / "settings.json")
            ctrl = OrbitDesktopApp(
                app=self.app,
                context=ctx,
                settings_store=store,
                instance_name=f"orbit-p6-{os.getpid()}-{id(self)}",
                enable_tray=False,
            )
            ctx.permission_manager.set_approval_prompt(_ScriptedPrompt(approve=True))
            try:
                # Settings tab count stays 8, Integrations sub-tabs cover all 8 categories
                self.assertEqual(ctrl.settings_window.tabs.count(), 8)
                self.assertEqual(ctrl.settings_window.integrations_panel.subtabs.count(), 8)

                # Manual refresh in Installed Applications sub-tab
                ctrl.settings_window.integrations_panel.refresh_installed_apps()
                self.assertGreaterEqual(
                    ctrl.settings_window.integrations_panel.installed_apps_list.count(), 1
                )

                # Chat mic default-deny then permitted push-to-talk + visible indicator
                ctrl.chat_window.handle_mic_clicked()
                self.assertIn("denied by default", ctrl.chat_window.status_label.text().lower())

                ctx.policy.set_level(Capability.MICROPHONE, PermissionLevel.ALLOW_FOR_SESSION)
                ctrl.chat_window.refresh_sensor_states()
                ctrl.chat_window.handle_mic_clicked()
                self.assertTrue(ctx.microphone_service.is_recording)
                self.assertEqual(ctrl.chat_window.mic_btn.text(), "Stop Mic")
                ctx.microphone_service.force_stop()

                # Pop Camera tab start -> capture -> release
                ctx.policy.set_level(Capability.CAMERA, PermissionLevel.ALLOW_FOR_SESSION)
                ctrl.pop_window.start_camera_preview()
                self.assertTrue(ctx.camera_service.is_active)
                photo = ctrl.pop_window.capture_camera_photo()
                self.assertIsNotNone(photo)
                ctrl.pop_window.stop_camera_preview()
                self.assertFalse(ctx.camera_service.is_active)
                QTest.qWait(50)
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
