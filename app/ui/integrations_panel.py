"""Modular 8-category Integrations Dashboard widget embedded in Orbit Settings."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.contracts import AssistantMode, Capability
from app.integrations.base import ConnectorRegistry, IntegrationStatus
from app.integrations.browsers import detect_installed_browsers
from app.integrations.dev_tools import detect_dev_tools
from app.integrations.discovery import InstalledAppDiscoveryService
from app.integrations.google_workspace import GoogleOAuthClientConfig, GoogleWorkspaceConnector
from app.integrations.microsoft_office import detect_microsoft_office
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import SecurityBoundaryError
from app.sensors.audio import MicrophoneService, is_packaged_sensor_disabled
from app.sensors.camera import CameraService
from app.sensors.speech import SpeechRecognizerService, STTBackendMode
from app.sensors.tts import TextToSpeechService
from app.settings.models import OrbitSettings


class IntegrationsDashboardWidget(QWidget):
    """Functional Integrations Dashboard across all 8 Orbit integration categories."""

    settings_changed = Signal()
    status_message = Signal(str)
    open_ai_tab_requested = Signal()

    def __init__(
        self,
        *,
        settings: OrbitSettings,
        policy: PermissionPolicy,
        connector_registry: ConnectorRegistry | None = None,
        app_discovery: InstalledAppDiscoveryService | None = None,
        mic_service: MicrophoneService | None = None,
        speech_service: SpeechRecognizerService | None = None,
        tts_service: TextToSpeechService | None = None,
        camera_service: CameraService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._policy = policy
        self._connectors = connector_registry
        self._discovery = app_discovery
        self._mic = mic_service
        self._speech = speech_service
        self._tts = tts_service
        self._camera = camera_service
        self._pending_oauth_verifier: str = ""
        self._pending_oauth_state: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(8)

        self.subtabs = QTabWidget()
        self.subtabs.addTab(self._build_google_tab(), "Google Workspace")
        self.subtabs.addTab(self._build_office_tab(), "Microsoft Office")
        self.subtabs.addTab(self._build_browsers_tab(), "Browsers")
        self.subtabs.addTab(self._build_dev_tools_tab(), "Development Tools")
        self.subtabs.addTab(self._build_voice_tab(), "Microphone & Voice")
        self.subtabs.addTab(self._build_camera_tab(), "Camera")
        self.subtabs.addTab(self._build_local_ai_tab(), "Local AI Providers")
        self.subtabs.addTab(self._build_installed_apps_tab(), "Installed Applications")
        root.addWidget(self.subtabs, 1)

        if self._mic is not None:
            self._mic.register_indicator_listener(self._on_mic_indicator_changed)
        if self._camera is not None:
            self._camera.register_indicator_listener(self._on_camera_indicator_changed)

        self.refresh_all()

    # --- 1. Google Workspace ---
    def _build_google_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        form = QFormLayout()

        self.google_status_badge = QLabel("Status: Not configured")
        self.google_status_badge.setObjectName("StatusBadgeWarn")

        self.google_client_id = QLineEdit()
        self.google_client_id.setPlaceholderText("Google Cloud Desktop OAuth Client ID")
        self.google_client_secret = QLineEdit()
        self.google_client_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.google_client_secret.setPlaceholderText("Optional Desktop Client Secret (stored in Credential Manager)")
        self.google_redirect_uri = QLineEdit("http://127.0.0.1:8769/callback")

        self.google_auth_url_edit = QLineEdit()
        self.google_auth_url_edit.setReadOnly(True)
        self.google_auth_url_edit.setPlaceholderText("Generated OAuth 2.0 PKCE URL appears here")
        self.google_auth_code_edit = QLineEdit()
        self.google_auth_code_edit.setPlaceholderText("Paste authorization code from Google redirect")

        form.addRow("Status:", self.google_status_badge)
        form.addRow("OAuth Client ID:", self.google_client_id)
        form.addRow("Client Secret:", self.google_client_secret)
        form.addRow("Redirect URI:", self.google_redirect_uri)
        form.addRow("PKCE Auth URL:", self.google_auth_url_edit)
        form.addRow("Auth Code:", self.google_auth_code_edit)
        layout.addLayout(form)

        btns = QHBoxLayout()
        save_cfg_btn = QPushButton("Save OAuth Config")
        save_cfg_btn.clicked.connect(self.save_google_oauth_config)
        gen_url_btn = QPushButton("Generate OAuth URL")
        gen_url_btn.clicked.connect(self.generate_google_auth_url)
        connect_btn = QPushButton("Connect Account")
        connect_btn.setObjectName("PrimaryButton")
        connect_btn.clicked.connect(self.exchange_google_auth_code)
        test_btn = QPushButton("Test")
        test_btn.clicked.connect(self.test_google_connection)
        disc_btn = QPushButton("Disconnect")
        disc_btn.clicked.connect(self.disconnect_google_account)
        for b in (save_cfg_btn, gen_url_btn, connect_btn, test_btn, disc_btn):
            btns.addWidget(b)
        layout.addLayout(btns)

        note = QLabel(
            "Supports Google Drive, Docs, Sheets, Slides, Gmail, and Calendar via official APIs and "
            "minimum-scoped OAuth 2.0 PKCE. Never extracts browser cookies or passwords (see docs/GOOGLE_SETUP.md)."
        )
        note.setWordWrap(True)
        note.setObjectName("HintLabel")
        layout.addWidget(note)
        layout.addStretch(1)
        return w

    def _google_connector(self) -> GoogleWorkspaceConnector | None:
        if self._connectors is None:
            return None
        conn = self._connectors.get("google_workspace")
        return conn if isinstance(conn, GoogleWorkspaceConnector) else None

    def save_google_oauth_config(self) -> None:
        conn = self._google_connector()
        if conn is None:
            return
        try:
            conn.save_oauth_client(
                GoogleOAuthClientConfig(
                    client_id=self.google_client_id.text(),
                    client_secret=self.google_client_secret.text(),
                    redirect_uri=self.google_redirect_uri.text(),
                )
            )
            self.status_message.emit("Saved Google OAuth Client config to Windows Credential Manager.")
        except SecurityBoundaryError as exc:
            self.status_message.emit(str(exc))
        self.refresh_connectors_table()

    def generate_google_auth_url(self) -> None:
        conn = self._google_connector()
        if conn is None:
            return
        try:
            url, state, verifier = conn.build_pkce_auth_url()
            self._pending_oauth_state = state
            self._pending_oauth_verifier = verifier
            self.google_auth_url_edit.setText(url)
            self.status_message.emit("Generated Google OAuth 2.0 PKCE URL. Open in browser and paste code.")
        except Exception as exc:
            self.status_message.emit(f"Google OAuth URL error: {exc}")

    def exchange_google_auth_code(self) -> None:
        conn = self._google_connector()
        if conn is None:
            return
        code = self.google_auth_code_edit.text().strip()
        if not code or not self._pending_oauth_verifier:
            self.status_message.emit("Generate OAuth URL and paste the authorization code first.")
            return
        try:
            res = conn.exchange_authorization_code(
                code=code, code_verifier=self._pending_oauth_verifier
            )
            self.google_auth_code_edit.clear()
            self.status_message.emit(f"Google Workspace connected ({len(res.get('scopes', []))} scopes).")
        except Exception as exc:
            self.status_message.emit(f"Google OAuth exchange failed: {exc}")
        self.refresh_connectors_table()

    def test_google_connection(self) -> None:
        conn = self._google_connector()
        if conn is None:
            return
        st, msg = conn.test_connection()
        self._apply_badge(self.google_status_badge, st, msg)
        self.status_message.emit(f"Google Workspace: {msg}")

    def disconnect_google_account(self) -> None:
        conn = self._google_connector()
        if conn is None:
            return
        conn.disconnect()
        self.status_message.emit("Disconnected Google Workspace account tokens.")
        self.refresh_connectors_table()

    # --- 2. Microsoft Office ---
    def _build_office_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self.office_status_label = QLabel()
        self.office_status_label.setWordWrap(True)
        refresh_btn = QPushButton("Refresh Office Detection")
        refresh_btn.clicked.connect(self.refresh_office_status)
        layout.addWidget(self.office_status_label)
        layout.addWidget(refresh_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return w

    def refresh_office_status(self) -> None:
        det = detect_microsoft_office()
        conn = self._connectors.get("microsoft_office") if self._connectors else None
        conn_detail = ""
        if conn is not None:
            st, msg = conn.get_status()
            conn_detail = f"\nConnector Status: {st.value} — {msg}"
        self.office_status_label.setText(
            f"Desktop Word installed: {'Yes' if det.word_installed else 'No'}\n"
            f"Desktop Excel installed: {'Yes' if det.excel_installed else 'No'}\n"
            f"Desktop PowerPoint installed: {'Yes' if det.powerpoint_installed else 'No'}\n"
            f"Windows COM automation available: {'Yes' if det.com_available else 'No'}\n"
            f"Local OpenXML libraries (python-docx / openpyxl / python-pptx): "
            f"{'Ready' if det.openxml_ready else 'Missing'}"
            f"{conn_detail}"
        )

    # --- 3. Browsers ---
    def _build_browsers_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self.browsers_list = QListWidget()
        refresh_btn = QPushButton("Refresh Browsers")
        refresh_btn.clicked.connect(self.refresh_browsers_status)
        note = QLabel(
            "Orbit detects Chrome, Edge, Brave, and Firefox and runs browser actions in isolated ephemeral "
            "sessions. Stored browser passwords, cookies, and sessions are never accessed."
        )
        note.setWordWrap(True)
        note.setObjectName("HintLabel")
        layout.addWidget(self.browsers_list, 1)
        layout.addWidget(refresh_btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(note)
        return w

    def refresh_browsers_status(self) -> None:
        self.browsers_list.clear()
        for b in detect_installed_browsers():
            state = "Installed" if b.installed else "Not installed"
            path_part = f" — {b.executable_path}" if b.executable_path else ""
            self.browsers_list.addItem(f"{b.display_name}: {state}{path_part}")

    # --- 4. Development Tools ---
    def _build_dev_tools_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self.dev_tools_list = QListWidget()
        refresh_btn = QPushButton("Refresh Developer Tools")
        refresh_btn.clicked.connect(self.refresh_dev_tools_status)
        layout.addWidget(self.dev_tools_list, 1)
        layout.addWidget(refresh_btn, 0, Qt.AlignmentFlag.AlignLeft)
        return w

    def refresh_dev_tools_status(self) -> None:
        self.dev_tools_list.clear()
        for t in detect_dev_tools():
            state = "Installed" if t.installed else "Not installed"
            loc = f" ({t.executable_path})" if t.executable_path else ""
            self.dev_tools_list.addItem(f"{t.display_name}: {state}{loc}")

    # --- 5. Microphone & Voice (STT + TTS) ---
    def _build_voice_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        form = QFormLayout()

        self.mic_combo = QComboBox()
        self.mic_indicator_label = QLabel("Mic Indicator: Inactive (Denied by default)")
        self.mic_indicator_label.setObjectName("StatusBadgeSafe")
        self.mic_level_bar = QProgressBar()
        self.mic_level_bar.setRange(0, 100)
        self.mic_level_bar.setValue(0)

        self.stt_mode_combo = QComboBox()
        self.stt_mode_combo.addItem("Local Whisper HTTP Endpoint", STTBackendMode.LOCAL_WHISPER_HTTP.value)
        self.stt_mode_combo.addItem("Local faster-whisper (if installed)", STTBackendMode.LOCAL_FASTER_WHISPER.value)
        self.stt_mode_combo.addItem("BYOK Cloud Whisper API (Explicit Consent)", STTBackendMode.CLOUD_OPENAI_COMPATIBLE.value)
        idx = self.stt_mode_combo.findData(self._settings.stt_mode)
        if idx >= 0:
            self.stt_mode_combo.setCurrentIndex(idx)
        self.stt_mode_combo.currentIndexChanged.connect(self._save_voice_prefs)

        self.stt_endpoint_edit = QLineEdit(self._settings.stt_endpoint)
        self.stt_endpoint_edit.editingFinished.connect(self._save_voice_prefs)
        self.stt_model_path_edit = QLineEdit(self._settings.stt_local_model_path)
        self.stt_model_path_edit.setPlaceholderText("Optional path to local faster-whisper model folder")
        self.stt_model_path_edit.editingFinished.connect(self._save_voice_prefs)

        self.tts_voice_combo = QComboBox()
        self.tts_rate_slider = QSlider(Qt.Orientation.Horizontal)
        self.tts_rate_slider.setRange(-10, 10)
        self.tts_rate_slider.setValue(int(round(self._settings.tts_rate * 10)))
        self.tts_rate_slider.valueChanged.connect(self._save_voice_prefs)

        self.tts_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.tts_volume_slider.setRange(0, 100)
        self.tts_volume_slider.setValue(int(round(self._settings.tts_volume * 100)))
        self.tts_volume_slider.valueChanged.connect(self._save_voice_prefs)

        self.tts_auto_cb = QCheckBox("Automatically read Orbit Chat replies aloud (Text default: Off)")
        self.tts_auto_cb.setChecked(self._settings.tts_auto_speak)
        self.tts_auto_cb.toggled.connect(self._save_voice_prefs)

        form.addRow("Microphone:", self.mic_combo)
        form.addRow("Mic Indicator:", self.mic_indicator_label)
        form.addRow("Input Level:", self.mic_level_bar)
        form.addRow("Speech-to-Text Mode:", self.stt_mode_combo)
        form.addRow("STT Endpoint:", self.stt_endpoint_edit)
        form.addRow("Local Model Path:", self.stt_model_path_edit)
        form.addRow("TTS Voice:", self.tts_voice_combo)
        form.addRow("TTS Speed:", self.tts_rate_slider)
        form.addRow("TTS Volume:", self.tts_volume_slider)
        form.addRow("Auto-Speak:", self.tts_auto_cb)
        layout.addLayout(form)

        btns = QHBoxLayout()
        refresh_mic_btn = QPushButton("Refresh Audio Devices")
        refresh_mic_btn.clicked.connect(self.refresh_voice_devices)
        self.mic_test_btn = QPushButton("Test Microphone")
        self.mic_test_btn.clicked.connect(self.toggle_mic_test)
        test_tts_btn = QPushButton("Test TTS Voice")
        test_tts_btn.clicked.connect(self.test_tts_voice)
        stop_tts_btn = QPushButton("Stop TTS")
        stop_tts_btn.clicked.connect(self.stop_tts_voice)
        for b in (refresh_mic_btn, self.mic_test_btn, test_tts_btn, stop_tts_btn):
            btns.addWidget(b)
        layout.addLayout(btns)
        layout.addStretch(1)
        self.mic_combo.currentIndexChanged.connect(self._save_voice_prefs)
        self.tts_voice_combo.currentIndexChanged.connect(self._save_voice_prefs)
        return w

    def refresh_voice_devices(self) -> None:
        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        if self._mic is not None:
            for dev in self._mic.list_devices():
                tag = " (Default)" if dev.is_default else ""
                self.mic_combo.addItem(f"{dev.description}{tag}", dev.device_id)
            if self._mic.list_devices():
                idx = self.mic_combo.findData(self._settings.mic_device_id)
                if idx >= 0:
                    self.mic_combo.setCurrentIndex(idx)
            else:
                msg = (
                    "Disabled in v0.1.0-beta (hardware unverified)"
                    if is_packaged_sensor_disabled()
                    else "No microphone detected"
                )
                self.mic_combo.addItem(msg, "")
        self.mic_combo.blockSignals(False)

        self.tts_voice_combo.blockSignals(True)
        self.tts_voice_combo.clear()
        if self._tts is not None:
            for v in self._tts.list_voices():
                self.tts_voice_combo.addItem(f"{v.name} ({v.locale})", v.name)
            idx = self.tts_voice_combo.findData(self._settings.tts_voice)
            if idx >= 0:
                self.tts_voice_combo.setCurrentIndex(idx)
        self.tts_voice_combo.blockSignals(False)

        lvl = self._policy.get_level(Capability.MICROPHONE)
        if is_packaged_sensor_disabled():
            self.mic_indicator_label.setText("Mic Indicator: Disabled in v0.1.0-beta (hardware unverified)")
        elif lvl == PermissionLevel.DENIED and not (self._mic and self._mic.is_recording):
            self.mic_indicator_label.setText("Mic Indicator: Inactive (Permission denied by default)")

    def _save_voice_prefs(self) -> None:
        self._settings.mic_device_id = str(self.mic_combo.currentData() or "")
        self._settings.stt_mode = str(self.stt_mode_combo.currentData() or STTBackendMode.LOCAL_WHISPER_HTTP.value)
        self._settings.stt_endpoint = self.stt_endpoint_edit.text().strip() or "http://127.0.0.1:8000/v1/audio/transcriptions"
        self._settings.stt_local_model_path = self.stt_model_path_edit.text().strip()
        self._settings.tts_voice = str(self.tts_voice_combo.currentData() or "")
        self._settings.tts_rate = self.tts_rate_slider.value() / 10.0
        self._settings.tts_volume = self.tts_volume_slider.value() / 100.0
        self._settings.tts_auto_speak = self.tts_auto_cb.isChecked()
        if self._mic is not None:
            self._mic.select_device(self._settings.mic_device_id or None)
        if self._tts is not None:
            self._tts.configure(
                voice_name=self._settings.tts_voice,
                rate=self._settings.tts_rate,
                volume=self._settings.tts_volume,
            )
            self._tts.auto_speak = self._settings.tts_auto_speak
        self.settings_changed.emit()

    def toggle_mic_test(self) -> None:
        if self._mic is None:
            return
        if self._mic.is_recording:
            wav = self._mic.stop_recording()
            self.mic_test_btn.setText("Test Microphone")
            self.mic_level_bar.setValue(0)
            self.status_message.emit(f"Microphone test stopped ({len(wav)} WAV bytes captured).")
            return
        try:
            self._mic.select_device(self._settings.mic_device_id or None)
            self._mic.start_recording(
                task_id="settings_mic_test",
                session_id="settings_test",
            )
            self.mic_test_btn.setText("Stop Mic Test")
            self.status_message.emit("Microphone recording active (visible indicator on).")
        except Exception as exc:
            self.status_message.emit(str(exc))

    def _on_mic_indicator_changed(self, active: bool, rms: float) -> None:
        if active:
            self.mic_indicator_label.setText("Mic Indicator: RECORDING LIVE")
            self.mic_indicator_label.setObjectName("StatusBadgeDanger")
            self.mic_level_bar.setValue(min(100, int(rms * 250)))
        else:
            self.mic_indicator_label.setText("Mic Indicator: Inactive")
            self.mic_indicator_label.setObjectName("StatusBadgeSafe")
            self.mic_level_bar.setValue(0)
        self.mic_indicator_label.style().unpolish(self.mic_indicator_label)
        self.mic_indicator_label.style().polish(self.mic_indicator_label)

    def test_tts_voice(self) -> None:
        if self._tts is None:
            return
        self._save_voice_prefs()
        self._tts.speak("Hello, this is Orbit speaking with native Windows speech synthesis.")
        self.status_message.emit("Playing offline Windows TTS sample.")

    def stop_tts_voice(self) -> None:
        if self._tts is not None:
            self._tts.stop()
            self.status_message.emit("Stopped TTS playback.")

    # --- 6. Camera ---
    def _build_camera_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        form = QFormLayout()
        self.camera_combo = QComboBox()
        self.camera_combo.currentIndexChanged.connect(self._save_camera_pref)
        self.camera_indicator_label = QLabel("Camera Indicator: Inactive (Denied by default)")
        self.camera_indicator_label.setObjectName("StatusBadgeSafe")
        form.addRow("Camera Device:", self.camera_combo)
        form.addRow("Indicator:", self.camera_indicator_label)
        layout.addLayout(form)

        self.camera_preview_label = QLabel("Camera preview inactive. Requires explicit permission & Start.")
        self.camera_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_preview_label.setMinimumHeight(140)
        layout.addWidget(self.camera_preview_label, 1)

        btns = QHBoxLayout()
        ref_btn = QPushButton("Refresh Cameras")
        ref_btn.clicked.connect(self.refresh_camera_devices)
        start_btn = QPushButton("Start Camera Preview")
        start_btn.clicked.connect(self.start_camera_preview)
        cap_btn = QPushButton("Capture Frame")
        cap_btn.clicked.connect(self.capture_camera_frame)
        stop_btn = QPushButton("Stop & Release Camera")
        stop_btn.clicked.connect(self.stop_camera_preview)
        for b in (ref_btn, start_btn, cap_btn, stop_btn):
            btns.addWidget(b)
        layout.addLayout(btns)
        return w

    def refresh_camera_devices(self) -> None:
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        if self._camera is not None:
            devs = self._camera.list_cameras()
            for d in devs:
                self.camera_combo.addItem(d.description, d.device_id)
            if not devs:
                msg = (
                    "Disabled in v0.1.0-beta (hardware unverified)"
                    if is_packaged_sensor_disabled()
                    else "No camera detected"
                )
                self.camera_combo.addItem(msg, "")
            else:
                idx = self.camera_combo.findData(self._settings.camera_device_id)
                if idx >= 0:
                    self.camera_combo.setCurrentIndex(idx)
        self.camera_combo.blockSignals(False)

    def _save_camera_pref(self) -> None:
        self._settings.camera_device_id = str(self.camera_combo.currentData() or "")
        if self._camera is not None:
            self._camera.select_camera(self._settings.camera_device_id or None)
        self.settings_changed.emit()

    def start_camera_preview(self) -> None:
        if self._camera is None:
            return
        try:
            self._camera.select_camera(self._settings.camera_device_id or None)
            name = self._camera.start_camera(
                task_id="settings_cam_preview",
                session_id="settings_test",
                on_frame=self._on_camera_frame,
            )
            self.status_message.emit(f"Camera active: {name}")
        except Exception as exc:
            self.status_message.emit(f"Camera start blocked/failed: {exc}")

    def capture_camera_frame(self) -> None:
        if self._camera is None:
            return
        try:
            photo = self._camera.capture_image(
                task_id="settings_cam_capture",
                session_id="settings_test",
            )
            pix = QPixmap()
            if pix.loadFromData(photo.png_bytes, "PNG"):
                self.camera_preview_label.setPixmap(
                    pix.scaled(320, 160, Qt.AspectRatioMode.KeepAspectRatio)
                )
            self.status_message.emit(f"Captured frame ({photo.width}x{photo.height}) from {photo.device_name}.")
        except Exception as exc:
            self.status_message.emit(f"Camera capture failed: {exc}")

    def stop_camera_preview(self) -> None:
        if self._camera is not None:
            self._camera.stop_camera()
            self.camera_preview_label.setText("Camera stopped and hardware released.")
            self.status_message.emit("Camera stopped and resources released.")

    def _on_camera_frame(self, png_bytes: bytes, _w: int, _h: int) -> None:
        pix = QPixmap()
        if pix.loadFromData(png_bytes, "PNG"):
            self.camera_preview_label.setPixmap(
                pix.scaled(320, 160, Qt.AspectRatioMode.KeepAspectRatio)
            )

    def _on_camera_indicator_changed(self, active: bool, device_name: str) -> None:
        if active:
            self.camera_indicator_label.setText(f"Camera Indicator: ACTIVE ({device_name})")
            self.camera_indicator_label.setObjectName("StatusBadgeDanger")
        else:
            self.camera_indicator_label.setText("Camera Indicator: Inactive")
            self.camera_indicator_label.setObjectName("StatusBadgeSafe")
        self.camera_indicator_label.style().unpolish(self.camera_indicator_label)
        self.camera_indicator_label.style().polish(self.camera_indicator_label)

    # --- 7. Local AI Providers ---
    def _build_local_ai_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self.local_ai_label = QLabel()
        self.local_ai_label.setWordWrap(True)
        btn = QPushButton("Configure Providers & Test Connection")
        btn.clicked.connect(self.open_ai_tab_requested.emit)
        layout.addWidget(self.local_ai_label)
        layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return w

    def refresh_local_ai_summary(self) -> None:
        self.local_ai_label.setText(
            f"Active Provider: {self._settings.selected_provider}\n"
            f"Endpoint: {self._settings.endpoint_for_provider(self._settings.selected_provider)}\n"
            f"Selected Model: {self._settings.selected_model or 'None'}\n"
            f"Offline Mode: {'Enabled (Local endpoints only)' if self._settings.offline_mode else 'Disabled'}\n\n"
            "Local Providers Supported: LM Studio, Ollama, Custom OpenAI-compatible endpoints.\n"
            "Cloud Providers (Optional BYOK): OpenAI, Gemini, Anthropic Claude, Groq, OpenRouter."
        )

    # --- 8. Installed Applications & Connectors ---
    def _build_installed_apps_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        self.connectors_table = QTableWidget(0, 4)
        self.connectors_table.setHorizontalHeaderLabels(["Connector", "Status", "Detail", "Enabled"])
        self.connectors_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.connectors_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.connectors_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.connectors_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.connectors_table.setMaximumHeight(165)

        btns = QHBoxLayout()
        refresh_apps_btn = QPushButton("Refresh Installed Applications")
        refresh_apps_btn.setObjectName("PrimaryButton")
        refresh_apps_btn.clicked.connect(self.refresh_installed_apps)
        test_all_btn = QPushButton("Test All Connectors")
        test_all_btn.clicked.connect(self.refresh_connectors_table)
        btns.addWidget(refresh_apps_btn)
        btns.addWidget(test_all_btn)
        btns.addStretch(1)

        self.installed_apps_list = QListWidget()
        layout.addWidget(self.connectors_table)
        layout.addLayout(btns)
        layout.addWidget(self.installed_apps_list, 1)
        return w

    def refresh_connectors_table(self) -> None:
        self.connectors_table.setRowCount(0)
        if self._connectors is None:
            return
        summaries = self._connectors.summaries()
        self.connectors_table.setRowCount(len(summaries))
        for row, s in enumerate(summaries):
            self.connectors_table.setItem(row, 0, QTableWidgetItem(s.app_name))
            self.connectors_table.setItem(row, 1, QTableWidgetItem(s.status.value))
            self.connectors_table.setItem(row, 2, QTableWidgetItem(s.status_detail))
            cb = QCheckBox("Enabled")
            cb.setChecked(s.enabled)
            cb.toggled.connect(lambda checked, cid=s.connector_id: self._toggle_connector(cid, checked))
            self.connectors_table.setCellWidget(row, 3, cb)

            if s.connector_id == "google_workspace":
                self._apply_badge(self.google_status_badge, s.status, s.status_detail)

    def _toggle_connector(self, connector_id: str, enabled: bool) -> None:
        if self._discovery is not None:
            self._discovery.set_connector_enabled(connector_id, enabled)
        disabled = set(self._settings.disabled_connectors)
        if enabled:
            disabled.discard(connector_id)
        else:
            disabled.add(connector_id)
        self._settings.disabled_connectors = sorted(disabled)
        self.settings_changed.emit()
        self.refresh_connectors_table()

    def refresh_installed_apps(self) -> None:
        self.installed_apps_list.clear()
        if self._discovery is None:
            return
        entries = self._discovery.refresh()
        if not entries:
            self.installed_apps_list.addItem("No installed applications discovered yet.")
            return
        for e in entries[:120]:
            run_tag = "Running" if e.is_running else "Installed"
            conn_tag = e.connector_id or ("UIA Available" if e.uia_fallback_available else "Unsupported / Denied")
            self.installed_apps_list.addItem(
                f"{e.name} [{run_tag}] — Connector: {conn_tag} · Status: {e.integration_status.value}"
            )
        self.status_message.emit(f"Discovered {len(entries)} installed/running applications.")

    @staticmethod
    def _apply_badge(badge: QLabel, status: IntegrationStatus, detail: str) -> None:
        badge.setText(f"{status.value}: {detail}")
        if status == IntegrationStatus.CONNECTED:
            badge.setObjectName("StatusBadgeSafe")
        elif status == IntegrationStatus.ERROR:
            badge.setObjectName("StatusBadgeDanger")
        else:
            badge.setObjectName("StatusBadgeWarn")
        badge.style().unpolish(badge)
        badge.style().polish(badge)

    @Slot()
    def refresh_all(self) -> None:
        self.refresh_office_status()
        self.refresh_browsers_status()
        self.refresh_dev_tools_status()
        self.refresh_voice_devices()
        self.refresh_camera_devices()
        self.refresh_local_ai_summary()
        self.refresh_connectors_table()
