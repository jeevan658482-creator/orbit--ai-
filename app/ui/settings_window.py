"""Separate Settings window covering Appearance, Shortcuts, AI Providers, Permissions Dashboard, Integrations, Memory, Privacy, and About."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.contracts import AppIdentity, Capability
from app.hotkeys.win32_hotkeys import GlobalHotkeyManager
from app.integrations.base import ConnectorRegistry
from app.integrations.discovery import InstalledAppDiscoveryService
from app.integrations.mcp_client import MCPClientManager
from app.memory.personal_memory import PersonalMemoryService
from app.memory.storage import LocalStorage
from app.memory.universal_search import UniversalSearchService
from app.models.contracts import (
    AIProviderError,
    ConnectionTestResult,
    ModelDescriptor,
    ModelGenerationConfig,
    ProviderId,
)
from app.models.providers import ProviderRegistry
from app.models.http_transport import validate_http_url
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import AutonomyLevel, PermissionLevel
from app.plugins.manager import PluginManager
from app.security.audit import InMemoryAuditSink
from app.security.credentials import CredentialStoreError
from app.sensors.audio import MicrophoneService
from app.sensors.camera import CameraService
from app.sensors.speech import SpeechRecognizerService
from app.sensors.tts import TextToSpeechService
from app.settings.models import (
    DEFAULT_CHAT_SHORTCUT,
    DEFAULT_EMERGENCY_STOP_SHORTCUT,
    DEFAULT_POP_SHORTCUT,
    OrbitSettings,
    ThemeMode,
)
from app.ui.integrations_panel import IntegrationsDashboardWidget
from app.ui.phase7_panel import Phase7DashboardWidget
from app.ui.workers import ProviderProbeWorker
from app.workflows.engine import WorkflowEngine
from app.workflows.scheduler import AutomationSchedulerService
from app.workflows.teach_mode import TeachModeService


class SettingsWindow(QDialog):
    """Modular tabbed settings window for Orbit and Pop."""

    theme_changed = Signal(str)
    always_on_top_changed = Signal(bool)
    floating_dot_changed = Signal(bool)
    animations_changed = Signal(bool)
    shortcuts_applied = Signal(str, str, str)
    permissions_changed = Signal()
    ai_settings_changed = Signal()
    models_detected = Signal(list)
    settings_saved = Signal()
    first_question_requested = Signal()

    def __init__(
        self,
        *,
        settings: OrbitSettings,
        hotkey_manager: GlobalHotkeyManager,
        policy: PermissionPolicy,
        permission_manager: PermissionManager,
        audit_sink: InMemoryAuditSink,
        storage: LocalStorage,
        provider_registry: ProviderRegistry,
        identity: AppIdentity,
        connector_registry: ConnectorRegistry | None = None,
        app_discovery: InstalledAppDiscoveryService | None = None,
        mic_service: MicrophoneService | None = None,
        speech_service: SpeechRecognizerService | None = None,
        tts_service: TextToSpeechService | None = None,
        camera_service: CameraService | None = None,
        memory_service: PersonalMemoryService | None = None,
        search_service: UniversalSearchService | None = None,
        workflow_engine: WorkflowEngine | None = None,
        teach_mode: TeachModeService | None = None,
        scheduler_service: AutomationSchedulerService | None = None,
        plugin_manager: PluginManager | None = None,
        mcp_manager: MCPClientManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._hotkeys = hotkey_manager
        self._policy = policy
        self._permission_manager = permission_manager
        self._audit_sink = audit_sink
        self._storage = storage
        self._registry = provider_registry
        self._identity = identity
        self._connector_registry = connector_registry
        self._app_discovery = app_discovery
        self._mic_service = mic_service
        self._speech_service = speech_service
        self._tts_service = tts_service
        self._camera_service = camera_service
        self._memory_service = memory_service
        self._search_service = search_service
        self._workflow_engine = workflow_engine
        self._teach_mode = teach_mode
        self._scheduler_service = scheduler_service
        self._plugin_manager = plugin_manager
        self._mcp_manager = mcp_manager
        self._capability_combos: dict[Capability, QComboBox] = {}
        self._detected_models: list[ModelDescriptor] = []
        self._probe_thread: QThread | None = None
        self._probe_worker: ProviderProbeWorker | None = None

        self.setObjectName("SettingsDialog")
        self.setWindowTitle("Orbit Settings")
        self.setMinimumSize(780, 580)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 16, 16, 16)
        root_layout.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Orbit Settings")
        title.setObjectName("TitleLabel")
        subtitle = QLabel("Phase 8 · Verified Security, Performance & Integrations")
        subtitle.setObjectName("SubtitleLabel")
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(subtitle)
        root_layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_appearance_tab(), "Appearance")
        self.tabs.addTab(self._build_shortcuts_tab(), "Keyboard Shortcuts")
        self.tabs.addTab(self._build_ai_providers_tab(), "AI Providers")
        self.tabs.addTab(self._build_permissions_tab(), "Permissions")
        self.tabs.addTab(self._build_integrations_tab(), "Integrations")
        self.tabs.addTab(self._build_memory_tab(), "Memory")
        self.tabs.addTab(self._build_privacy_tab(), "Privacy")
        self.tabs.addTab(self._build_about_tab(), "About Orbit")
        root_layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.footer_status = QLabel("Preferences save locally; API keys save in Windows Credential Manager.")
        self.footer_status.setObjectName("HintLabel")
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.hide)
        footer.addWidget(self.footer_status, 1)
        footer.addWidget(close_btn)
        root_layout.addLayout(footer)

    def _build_appearance_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        form.setSpacing(12)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Dark", ThemeMode.DARK.value)
        self.theme_combo.addItem("Light", ThemeMode.LIGHT.value)
        self.theme_combo.setCurrentIndex(1 if self._settings.theme == ThemeMode.LIGHT else 0)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)

        self.always_on_top_cb = QCheckBox("Keep floating Orbit Chat and Pop windows always on top")
        self.always_on_top_cb.setChecked(self._settings.always_on_top)
        self.always_on_top_cb.toggled.connect(self._on_always_on_top_toggled)

        self.floating_dot_cb = QCheckBox("Show optional floating desktop dot")
        self.floating_dot_cb.setChecked(self._settings.show_floating_dot)
        self.floating_dot_cb.toggled.connect(self._on_floating_dot_toggled)

        self.animations_cb = QCheckBox("Enable lightweight open/close fade animations")
        self.animations_cb.setChecked(self._settings.animations_enabled)
        self.animations_cb.toggled.connect(self._on_animations_toggled)

        form.addRow("Theme:", self.theme_combo)
        form.addRow("Window behavior:", self.always_on_top_cb)
        form.addRow("Desktop dot:", self.floating_dot_cb)
        form.addRow("Animations:", self.animations_cb)
        return tab

    def _build_shortcuts_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        form = QFormLayout()
        form.setSpacing(10)

        self.chat_shortcut_edit = QLineEdit(self._settings.chat_shortcut)
        self.pop_shortcut_edit = QLineEdit(self._settings.pop_shortcut)
        self.stop_shortcut_edit = QLineEdit(self._settings.emergency_stop_shortcut)

        form.addRow("Orbit Chat shortcut:", self.chat_shortcut_edit)
        form.addRow("Pop Agent shortcut:", self.pop_shortcut_edit)
        form.addRow("Emergency Stop shortcut:", self.stop_shortcut_edit)
        layout.addLayout(form)

        self.shortcut_feedback = QLabel(
            "Defaults: Alt+Space (Chat), Alt+Shift+Space (Pop), Ctrl+Alt+Esc (Emergency Stop)."
        )
        self.shortcut_feedback.setWordWrap(True)
        self.shortcut_feedback.setObjectName("HintLabel")
        layout.addWidget(self.shortcut_feedback)

        btn_row = QHBoxLayout()
        self.check_conflict_btn = QPushButton("Check Conflicts")
        self.check_conflict_btn.clicked.connect(self.check_shortcut_conflicts)
        self.apply_shortcuts_btn = QPushButton("Apply Shortcuts")
        self.apply_shortcuts_btn.setObjectName("PrimaryButton")
        self.apply_shortcuts_btn.clicked.connect(self.apply_shortcuts)
        self.reset_shortcuts_btn = QPushButton("Reset Defaults")
        self.reset_shortcuts_btn.clicked.connect(self.reset_default_shortcuts)

        btn_row.addWidget(self.check_conflict_btn)
        btn_row.addWidget(self.apply_shortcuts_btn)
        btn_row.addWidget(self.reset_shortcuts_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)
        layout.addStretch(1)
        return tab

    def _build_ai_providers_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        form = QFormLayout()
        form.setSpacing(9)

        self.provider_combo = QComboBox()
        for meta in self._registry.all_metadata():
            kind = "Local" if meta.is_local else "Cloud BYOK"
            self.provider_combo.addItem(f"{meta.display_name} [{kind}]", meta.provider_id.value)
        idx = self.provider_combo.findData(self._settings.selected_provider)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_selection_changed)

        self.endpoint_edit = QLineEdit(
            self._settings.endpoint_for_provider(self._settings.selected_provider)
        )
        self.endpoint_edit.setPlaceholderText("http://127.0.0.1:1234/v1")

        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Enter API key (stored in Windows Credential Manager)")
        self.save_key_btn = QPushButton("Save Key")
        self.save_key_btn.clicked.connect(self.save_api_key_for_selected_provider)
        self.delete_key_btn = QPushButton("Clear Key")
        self.delete_key_btn.clicked.connect(self.delete_api_key_for_selected_provider)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.save_key_btn)
        key_row.addWidget(self.delete_key_btn)

        self.key_status_label = QLabel()
        self.key_status_label.setObjectName("HintLabel")

        model_row = QHBoxLayout()
        self.default_model_combo = QComboBox()
        self.default_model_combo.setEditable(True)
        self.default_model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.default_model_combo.lineEdit().setPlaceholderText("Detect models or type a model ID")
        if self._settings.selected_model:
            self.default_model_combo.addItem(self._settings.selected_model)
            self.default_model_combo.setCurrentText(self._settings.selected_model)
        self.detect_models_btn = QPushButton("Detect Models")
        self.detect_models_btn.clicked.connect(self.test_and_detect_models)
        self.test_conn_btn = QPushButton("Test Connection")
        self.test_conn_btn.setObjectName("PrimaryButton")
        self.test_conn_btn.clicked.connect(self.test_and_detect_models)
        model_row.addWidget(self.default_model_combo, 1)
        model_row.addWidget(self.detect_models_btn)
        model_row.addWidget(self.test_conn_btn)

        self.connection_status_badge = QLabel("Not tested")
        self.connection_status_badge.setObjectName("StatusBadgeWarn")

        self.temperature_spin = QDoubleSpinBox()
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setDecimals(2)
        self.temperature_spin.setValue(self._settings.temperature)

        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(64, 32768)
        self.max_tokens_spin.setSingleStep(128)
        self.max_tokens_spin.setValue(self._settings.max_tokens)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 300)
        self.timeout_spin.setSuffix(" s")
        self.timeout_spin.setValue(self._settings.request_timeout_seconds)

        self.offline_mode_cb = QCheckBox(
            "Offline Mode (block all non-local cloud providers; allow localhost only)"
        )
        self.offline_mode_cb.setChecked(self._settings.offline_mode)

        form.addRow("AI Provider:", self.provider_combo)
        form.addRow("API Endpoint:", self.endpoint_edit)
        form.addRow("API Key (BYOK):", key_row)
        form.addRow("Key Status:", self.key_status_label)
        form.addRow("Default Model:", model_row)
        form.addRow("Connection Status:", self.connection_status_badge)
        form.addRow("Temperature:", self.temperature_spin)
        form.addRow("Max Tokens:", self.max_tokens_spin)
        form.addRow("Timeout:", self.timeout_spin)
        form.addRow("Network Policy:", self.offline_mode_cb)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.first_question_btn = QPushButton("Ask your first question")
        self.first_question_btn.setEnabled(False)
        self.first_question_btn.clicked.connect(self._ask_first_question)
        self.save_ai_btn = QPushButton("Save AI Settings")
        self.save_ai_btn.setObjectName("PrimaryButton")
        self.save_ai_btn.clicked.connect(self.save_ai_settings)
        btn_row.addWidget(self.save_ai_btn)
        btn_row.addWidget(self.first_question_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        hint = QLabel("Choose Local (LM Studio / Ollama) or Cloud BYOK. Cloud usage may cost money. Test connection → Ask your first question.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        for field in (self.endpoint_edit, self.default_model_combo.lineEdit()):
            field.textChanged.connect(lambda: self.first_question_btn.setEnabled(False))
        self.offline_mode_cb.toggled.connect(lambda: self.first_question_btn.setEnabled(False))
        self._refresh_key_status()
        return tab

    def current_provider_id(self) -> ProviderId:
        return ProviderId(str(self.provider_combo.currentData()))

    def current_generation_config(self) -> ModelGenerationConfig:
        pid = self.current_provider_id()
        return ModelGenerationConfig(
            provider_id=pid,
            model=self.default_model_combo.currentText().strip(),
            endpoint=self.endpoint_edit.text().strip()
            or self._registry.get_metadata(pid).default_endpoint,
            temperature=float(self.temperature_spin.value()),
            max_tokens=int(self.max_tokens_spin.value()),
            timeout_seconds=float(self.timeout_spin.value()),
            offline_mode=self.offline_mode_cb.isChecked(),
        )

    def _on_provider_selection_changed(self) -> None:
        pid = self.current_provider_id()
        self.endpoint_edit.setText(self._settings.endpoint_for_provider(pid.value))
        self.api_key_edit.clear()
        self._refresh_key_status()
        self._set_connection_badge("Not tested", ok=None)
        self.first_question_btn.setEnabled(False)

    def _refresh_key_status(self) -> None:
        pid = self.current_provider_id()
        meta = self._registry.get_metadata(pid)
        has_key = self._registry.has_api_key(pid)
        if has_key:
            self.key_status_label.setText("Stored securely in Windows Credential Manager.")
        elif not meta.requires_api_key:
            self.key_status_label.setText("Optional for local endpoint (none stored).")
        else:
            self.key_status_label.setText("No API key stored (required for this cloud provider).")

    def save_api_key_for_selected_provider(self) -> None:
        pid = self.current_provider_id()
        secret = self.api_key_edit.text().strip()
        if not secret:
            self.footer_status.setText("Enter an API key before saving.")
            return
        try:
            self._registry.set_api_key(pid, secret)
        except CredentialStoreError as exc:
            self.footer_status.setText(f"Credential store error: {exc}")
            return
        self.api_key_edit.clear()
        self.first_question_btn.setEnabled(False)
        self._refresh_key_status()
        self.footer_status.setText(f"Saved API key for {pid.value} in Windows Credential Manager.")

    def delete_api_key_for_selected_provider(self) -> None:
        pid = self.current_provider_id()
        self._registry.delete_api_key(pid)
        self.api_key_edit.clear()
        self._refresh_key_status()
        self.footer_status.setText(f"Removed stored API key for {pid.value}.")

    def _set_connection_badge(self, text: str, *, ok: bool | None) -> None:
        self.connection_status_badge.setText(text)
        if ok is True:
            self.connection_status_badge.setObjectName("StatusBadgeSafe")
        elif ok is False:
            self.connection_status_badge.setObjectName("StatusBadgeDanger")
        else:
            self.connection_status_badge.setObjectName("StatusBadgeWarn")
        self.connection_status_badge.style().unpolish(self.connection_status_badge)
        self.connection_status_badge.style().polish(self.connection_status_badge)

    def test_and_detect_models(self) -> None:
        if self._probe_thread is not None:
            return
        if not self.save_ai_settings():
            return
        cfg = self.current_generation_config()
        self.first_question_btn.setEnabled(False)
        self._set_connection_badge("Testing connection…", ok=None)
        self.detect_models_btn.setEnabled(False)
        self.test_conn_btn.setEnabled(False)
        for control in (self.provider_combo, self.endpoint_edit, self.default_model_combo, self.offline_mode_cb, self.save_key_btn, self.delete_key_btn):
            control.setEnabled(False)

        thread = QThread(self)
        worker = ProviderProbeWorker(registry=self._registry, config=cfg)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.probe_completed.connect(self._on_probe_completed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_probe_refs, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)
        self._probe_thread = thread
        self._probe_worker = worker
        thread.start()

    @Slot()
    def _clear_probe_refs(self) -> None:
        self._probe_thread = None
        self._probe_worker = None
        self.detect_models_btn.setEnabled(True)
        self.test_conn_btn.setEnabled(True)
        for control in (self.provider_combo, self.endpoint_edit, self.default_model_combo, self.offline_mode_cb, self.save_key_btn, self.delete_key_btn):
            control.setEnabled(True)

    @Slot(object)
    def _on_probe_completed(self, result_obj: object) -> None:
        if not isinstance(result_obj, ConnectionTestResult):
            return
        self._set_connection_badge(result_obj.message, ok=result_obj.ok)
        if result_obj.ok:
            self._detected_models = list(result_obj.models)
            current = self.default_model_combo.currentText().strip()
            self.default_model_combo.blockSignals(True)
            self.default_model_combo.clear()
            for m in result_obj.models:
                self.default_model_combo.addItem(m.model_id)
            if current:
                self.default_model_combo.setCurrentText(current)
            elif result_obj.models:
                self.default_model_combo.setCurrentIndex(0)
                self._settings.selected_model = result_obj.models[0].model_id
            self.default_model_combo.blockSignals(False)
            self.models_detected.emit(self._detected_models)
            self.settings_saved.emit()
        self.first_question_btn.setEnabled(result_obj.ok and result_obj.provider_id == self.current_provider_id() and bool(self.default_model_combo.currentText().strip()))
        self.footer_status.setText(result_obj.message)

    def _ask_first_question(self) -> None:
        if self.save_ai_settings():
            self.hide()
            self.first_question_requested.emit()

    def save_ai_settings(self) -> bool:
        pid = self.current_provider_id()
        endpoint = (
            self.endpoint_edit.text().strip() or self._registry.get_metadata(pid).default_endpoint
        )
        try:
            endpoint = validate_http_url(endpoint)
        except AIProviderError as exc:
            self.footer_status.setText(str(exc))
            return False
        self._settings.selected_provider = pid.value
        self._settings.set_endpoint_for_provider(pid.value, endpoint)
        self._settings.selected_model = self.default_model_combo.currentText().strip()
        self._settings.temperature = float(self.temperature_spin.value())
        self._settings.max_tokens = int(self.max_tokens_spin.value())
        self._settings.request_timeout_seconds = int(self.timeout_spin.value())
        self._settings.offline_mode = self.offline_mode_cb.isChecked()
        self.ai_settings_changed.emit()
        self.settings_saved.emit()
        self.footer_status.setText("Saved AI provider settings (without secrets).")
        return True

    def wait_for_probe_idle(self, timeout_ms: int = 2000) -> None:
        thread = self._probe_thread
        if thread is not None:
            try:
                thread.quit()
                thread.wait(timeout_ms)
            except RuntimeError:
                pass
            self._clear_probe_refs()

    def _build_permissions_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top_row = QHBoxLayout()
        self.autonomy_combo = QComboBox()
        for lvl in AutonomyLevel:
            self.autonomy_combo.addItem(lvl.value, lvl.value)
        idx = self.autonomy_combo.findData(self._policy.autonomy_level.value)
        if idx >= 0:
            self.autonomy_combo.setCurrentIndex(idx)
        self.autonomy_combo.currentIndexChanged.connect(self._on_autonomy_changed)

        self.revoke_all_btn = QPushButton("Revoke Active Grants")
        self.revoke_all_btn.clicked.connect(self.revoke_all_permissions)

        self.disable_all_btn = QPushButton("Disable All Agent Capabilities")
        self.disable_all_btn.setObjectName("DangerButton")
        self.disable_all_btn.clicked.connect(self.disable_all_agent_capabilities)

        top_row.addWidget(QLabel("Autonomy:"))
        top_row.addWidget(self.autonomy_combo)
        top_row.addStretch(1)
        top_row.addWidget(self.revoke_all_btn)
        top_row.addWidget(self.disable_all_btn)
        layout.addLayout(top_row)

        self.perm_subtabs = QTabWidget()

        # Sub-tab 1: Capabilities
        caps_tab = QWidget()
        caps_layout = QVBoxLayout(caps_tab)
        self.perm_table = QTableWidget(len(Capability), 2)
        self.perm_table.setHorizontalHeaderLabels(["Capability Category", "Policy (Default: Denied)"])
        self.perm_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.perm_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.perm_table.verticalHeader().setVisible(False)

        for row, cap in enumerate(Capability):
            name_item = QTableWidgetItem(cap.value)
            name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.perm_table.setItem(row, 0, name_item)

            combo = QComboBox()
            for lvl in PermissionLevel:
                combo.addItem(lvl.value, lvl.value)
            current_lvl = self._policy.get_level(cap).value
            c_idx = combo.findData(current_lvl)
            if c_idx >= 0:
                combo.setCurrentIndex(c_idx)
            combo.currentIndexChanged.connect(
                lambda _i, c=cap, cb=combo: self._on_capability_level_changed(c, cb)
            )
            self._capability_combos[cap] = combo
            self.perm_table.setCellWidget(row, 1, combo)
        caps_layout.addWidget(self.perm_table, 1)
        self.perm_subtabs.addTab(caps_tab, "Capabilities")

        # Sub-tab 2: Authorized Apps, Allowed Directories & Protected Folders
        boundaries_tab = QWidget()
        b_layout = QVBoxLayout(boundaries_tab)

        # Authorized apps
        b_layout.addWidget(QLabel("Authorized Applications (non-protected allowlist):"))
        apps_row = QHBoxLayout()
        self.auth_app_edit = QLineEdit()
        self.auth_app_edit.setPlaceholderText("Add executable name (e.g. notepad.exe)")
        self.add_app_btn = QPushButton("Add App")
        self.add_app_btn.clicked.connect(self.add_authorized_app)
        self.remove_app_btn = QPushButton("Remove Selected")
        self.remove_app_btn.clicked.connect(self.remove_authorized_app)
        apps_row.addWidget(self.auth_app_edit, 1)
        apps_row.addWidget(self.add_app_btn)
        apps_row.addWidget(self.remove_app_btn)
        self.auth_apps_list = QListWidget()
        self.auth_apps_list.setMaximumHeight(85)
        b_layout.addLayout(apps_row)
        b_layout.addWidget(self.auth_apps_list)

        # Allowed directories
        b_layout.addWidget(QLabel("Allowed File Directories (for Pop file tools):"))
        allow_dir_row = QHBoxLayout()
        self.allowed_dir_edit = QLineEdit()
        self.allowed_dir_edit.setPlaceholderText("Directory path allowed for file operations")
        self.browse_allowed_btn = QPushButton("Browse…")
        self.browse_allowed_btn.clicked.connect(self._browse_allowed_dir)
        self.add_allowed_dir_btn = QPushButton("Add")
        self.add_allowed_dir_btn.clicked.connect(self.add_allowed_directory)
        self.remove_allowed_dir_btn = QPushButton("Remove")
        self.remove_allowed_dir_btn.clicked.connect(self.remove_allowed_directory)
        allow_dir_row.addWidget(self.allowed_dir_edit, 1)
        allow_dir_row.addWidget(self.browse_allowed_btn)
        allow_dir_row.addWidget(self.add_allowed_dir_btn)
        allow_dir_row.addWidget(self.remove_allowed_dir_btn)
        self.allowed_dirs_list = QListWidget()
        self.allowed_dirs_list.setMaximumHeight(85)
        b_layout.addLayout(allow_dir_row)
        b_layout.addWidget(self.allowed_dirs_list)

        # Protected folders
        b_layout.addWidget(QLabel("Extra Protected Folders (always blocked in addition to OS/secrets):"))
        prot_row = QHBoxLayout()
        self.protected_dir_edit = QLineEdit()
        self.protected_dir_edit.setPlaceholderText("Protected folder path")
        self.browse_prot_btn = QPushButton("Browse…")
        self.browse_prot_btn.clicked.connect(self._browse_protected_dir)
        self.add_prot_btn = QPushButton("Add")
        self.add_prot_btn.clicked.connect(self.add_protected_folder)
        self.remove_prot_btn = QPushButton("Remove")
        self.remove_prot_btn.clicked.connect(self.remove_protected_folder)
        prot_row.addWidget(self.protected_dir_edit, 1)
        prot_row.addWidget(self.browse_prot_btn)
        prot_row.addWidget(self.add_prot_btn)
        prot_row.addWidget(self.remove_prot_btn)
        self.protected_dirs_list = QListWidget()
        self.protected_dirs_list.setMaximumHeight(85)
        b_layout.addLayout(prot_row)
        b_layout.addWidget(self.protected_dirs_list)
        self.perm_subtabs.addTab(boundaries_tab, "Apps & Folders")

        # Sub-tab 3: Recent Agent Actions & Audit History
        audit_tab = QWidget()
        audit_layout = QVBoxLayout(audit_tab)
        audit_btns = QHBoxLayout()
        self.refresh_audit_btn = QPushButton("Refresh Actions")
        self.refresh_audit_btn.clicked.connect(self.refresh_recent_actions)
        self.clear_audit_btn = QPushButton("Clear Local Activity History")
        self.clear_audit_btn.setObjectName("DangerButton")
        self.clear_audit_btn.clicked.connect(self.clear_local_activity_history)
        audit_btns.addWidget(self.refresh_audit_btn)
        audit_btns.addStretch(1)
        audit_btns.addWidget(self.clear_audit_btn)
        self.recent_actions_list = QListWidget()
        self.recent_actions_list.setWordWrap(True)
        audit_layout.addLayout(audit_btns)
        audit_layout.addWidget(self.recent_actions_list, 1)
        self.perm_subtabs.addTab(audit_tab, "Recent Actions")

        layout.addWidget(self.perm_subtabs, 1)
        self._refresh_boundary_lists()
        self.refresh_recent_actions()
        return tab

    def _refresh_boundary_lists(self) -> None:
        self.auth_apps_list.clear()
        for app in self._settings.authorized_apps:
            self.auth_apps_list.addItem(app)
        self.allowed_dirs_list.clear()
        for d in self._settings.allowed_directories:
            self.allowed_dirs_list.addItem(d)
        self.protected_dirs_list.clear()
        for d in self._settings.protected_folders:
            self.protected_dirs_list.addItem(d)

    def add_authorized_app(self) -> None:
        app_name = self.auth_app_edit.text().strip()
        if not app_name:
            return
        if app_name not in self._settings.authorized_apps:
            self._settings.authorized_apps.append(app_name)
        self._policy.authorized_apps = list(self._settings.authorized_apps)
        self.auth_app_edit.clear()
        self._refresh_boundary_lists()
        self.settings_saved.emit()

    def remove_authorized_app(self) -> None:
        item = self.auth_apps_list.currentItem()
        if item is None:
            return
        val = item.text()
        self._settings.authorized_apps = [a for a in self._settings.authorized_apps if a != val]
        self._policy.authorized_apps = list(self._settings.authorized_apps)
        self._refresh_boundary_lists()
        self.settings_saved.emit()

    def _browse_allowed_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Allowed Directory")
        if folder:
            self.allowed_dir_edit.setText(folder)

    def add_allowed_directory(self) -> None:
        path = self.allowed_dir_edit.text().strip()
        if not path:
            return
        if path not in self._settings.allowed_directories:
            self._settings.allowed_directories.append(path)
        self._policy.allowed_directories = list(self._settings.allowed_directories)
        self.allowed_dir_edit.clear()
        self._refresh_boundary_lists()
        self.settings_saved.emit()

    def remove_allowed_directory(self) -> None:
        item = self.allowed_dirs_list.currentItem()
        if item is None:
            return
        val = item.text()
        self._settings.allowed_directories = [
            d for d in self._settings.allowed_directories if d != val
        ]
        self._policy.allowed_directories = list(self._settings.allowed_directories)
        self._refresh_boundary_lists()
        self.settings_saved.emit()

    def _browse_protected_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Protected Folder")
        if folder:
            self.protected_dir_edit.setText(folder)

    def add_protected_folder(self) -> None:
        path = self.protected_dir_edit.text().strip()
        if not path:
            return
        if path not in self._settings.protected_folders:
            self._settings.protected_folders.append(path)
        self._policy.protected_folders = list(self._settings.protected_folders)
        self.protected_dir_edit.clear()
        self._refresh_boundary_lists()
        self.settings_saved.emit()

    def remove_protected_folder(self) -> None:
        item = self.protected_dirs_list.currentItem()
        if item is None:
            return
        val = item.text()
        self._settings.protected_folders = [
            d for d in self._settings.protected_folders if d != val
        ]
        self._policy.protected_folders = list(self._settings.protected_folders)
        self._refresh_boundary_lists()
        self.settings_saved.emit()

    def refresh_recent_actions(self) -> None:
        self.recent_actions_list.clear()
        rows = self._storage.list_audit_events(limit=100)
        if not rows:
            events = list(reversed(self._audit_sink.list_events()))
            if not events:
                self.recent_actions_list.addItem("No recorded agent or permission events.")
                return
            for ev in events:
                self.recent_actions_list.addItem(
                    f"[{ev.timestamp}] {ev.decision.value.upper()} · {ev.capability} · {ev.redacted_target} — {ev.result}"
                )
            return
        for r in rows:
            self.recent_actions_list.addItem(
                f"[{r['timestamp']}] {r['decision'].upper()} · {r['capability']} · {r['redacted_target']} — {r['result']}"
            )

    def clear_local_activity_history(self) -> None:
        self._storage.clear_audit_events()
        self._audit_sink.clear()
        self.refresh_recent_actions()
        self.refresh_privacy_tab()
        self.footer_status.setText("Cleared local agent activity history.")

    def _build_integrations_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.startup_cb = QCheckBox(
            "Launch on login (preference only). Manage actual startup in Setup or Windows Startup Apps."
        )
        self.startup_cb.setChecked(self._settings.start_on_windows_login)
        if getattr(sys, "frozen", False):
            self.startup_cb.setText("Manage launch on login in Setup or Windows Startup Apps")
            self.startup_cb.setEnabled(False)
        self.startup_cb.toggled.connect(self._on_startup_toggled)
        layout.addWidget(self.startup_cb)

        self.integrations_panel = IntegrationsDashboardWidget(
            settings=self._settings,
            policy=self._policy,
            connector_registry=self._connector_registry,
            app_discovery=self._app_discovery,
            mic_service=self._mic_service,
            speech_service=self._speech_service,
            tts_service=self._tts_service,
            camera_service=self._camera_service,
        )
        self.integrations_panel.settings_changed.connect(self.settings_saved.emit)
        self.integrations_panel.status_message.connect(self._set_footer_status)
        self.integrations_panel.open_ai_tab_requested.connect(lambda: self.tabs.setCurrentIndex(2))
        layout.addWidget(self.integrations_panel, 1)
        return tab

    @Slot(str)
    def _set_footer_status(self, text: str) -> None:
        if hasattr(self, "footer_status"):
            self.footer_status.setText(text)

    def refresh_integrations_dashboard(self) -> None:
        if hasattr(self, "integrations_panel"):
            self.integrations_panel.refresh_all()

    def _build_memory_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.phase7_panel = Phase7DashboardWidget(
            settings=self._settings,
            policy=self._policy,
            memory_service=self._memory_service,
            search_service=self._search_service,
            workflow_engine=self._workflow_engine,
            teach_mode=self._teach_mode,
            scheduler_service=self._scheduler_service,
            plugin_manager=self._plugin_manager,
            mcp_manager=self._mcp_manager,
        )
        self.phase7_panel.settings_changed.connect(self.settings_saved.emit)
        self.phase7_panel.status_message.connect(self._set_footer_status)
        self.memory_cb = self.phase7_panel.memory_cb
        self.retention_spin = self.phase7_panel.retention_spin
        layout.addWidget(self.phase7_panel, 1)
        return tab

    def refresh_phase7_dashboard(self) -> None:
        if hasattr(self, "phase7_panel"):
            self.phase7_panel.refresh_all()

    def _build_privacy_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.privacy_info = QLabel()
        self.privacy_info.setWordWrap(True)
        self.refresh_privacy_tab()
        layout.addWidget(self.privacy_info)
        layout.addStretch(1)
        return tab

    def refresh_privacy_tab(self) -> None:
        event_count = len(self._storage.list_audit_events(limit=2000)) or len(
            self._audit_sink.list_events()
        )
        self.privacy_info.setText(
            "Orbit Privacy & Security Guarantees:\n"
            "• Telemetry: Disabled (local-first architecture).\n"
            "• Credential safety: BYOK API keys are stored in Windows Credential Manager, never SQLite or JSON.\n"
            "• Audit logging: Enabled locally with automatic secret/target redaction "
            f"({event_count} session event(s) recorded).\n"
            "• Screen & Sensor indicators: On-demand only with visible active indicators.\n"
            "• Untrusted data rule: Webpages, documents, screenshots, and model outputs never override policy."
        )

    def _build_about_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        about = QLabel(
            f"{self._identity.name} — {self._identity.tagline}\n\n"
            f"Version: {self._identity.version} (Phase 4: Computer Control & Permission Security Foundation)\n"
            "Platform: Windows 10 / Windows 11 (PC only)\n"
            f"Repository: {self._identity.repository_url}\n"
            "Infrastructure cost target: INR 0 (Local-first + BYOK)."
        )
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(about)
        layout.addStretch(1)
        return tab

    def _on_theme_changed(self) -> None:
        mode = str(self.theme_combo.currentData())
        self._settings.theme = ThemeMode.LIGHT if mode == ThemeMode.LIGHT.value else ThemeMode.DARK
        self.theme_changed.emit(self._settings.theme.value)
        self.settings_saved.emit()

    def _on_always_on_top_toggled(self, checked: bool) -> None:
        self._settings.always_on_top = checked
        self.always_on_top_changed.emit(checked)
        self.settings_saved.emit()

    def _on_floating_dot_toggled(self, checked: bool) -> None:
        self._settings.show_floating_dot = checked
        self.floating_dot_changed.emit(checked)
        self.settings_saved.emit()

    def _on_animations_toggled(self, checked: bool) -> None:
        self._settings.animations_enabled = checked
        self.animations_changed.emit(checked)
        self.settings_saved.emit()

    def _on_autonomy_changed(self) -> None:
        raw = str(self.autonomy_combo.currentData())
        self._policy.autonomy_level = AutonomyLevel(raw)
        self._settings.autonomy_level = raw
        self.permissions_changed.emit()
        self.settings_saved.emit()

    def _on_capability_level_changed(self, capability: Capability, combo: QComboBox) -> None:
        lvl = PermissionLevel(str(combo.currentData()))
        self._policy.set_level(capability, lvl)
        self._settings.capability_levels[capability.value] = lvl.value
        self.permissions_changed.emit()
        self.settings_saved.emit()

    def revoke_all_permissions(self) -> None:
        self._permission_manager.revoke_all(reason="Revoked all permissions in Settings UI")
        for cap, combo in self._capability_combos.items():
            combo.blockSignals(True)
            idx = combo.findData(PermissionLevel.DENIED.value)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)
            self._settings.capability_levels[cap.value] = PermissionLevel.DENIED.value
        self.permissions_changed.emit()
        self.settings_saved.emit()
        self.refresh_recent_actions()
        self.refresh_privacy_tab()
        self.footer_status.setText("All sensitive capabilities reset to Denied.")

    def disable_all_agent_capabilities(self) -> None:
        self._permission_manager.disable_all_capabilities(
            reason="Disabled all agent capabilities in Permission Dashboard"
        )
        self._settings.autonomy_level = AutonomyLevel.MANUAL.value
        self.autonomy_combo.blockSignals(True)
        idx = self.autonomy_combo.findData(AutonomyLevel.MANUAL.value)
        if idx >= 0:
            self.autonomy_combo.setCurrentIndex(idx)
        self.autonomy_combo.blockSignals(False)
        for cap, combo in self._capability_combos.items():
            combo.blockSignals(True)
            c_idx = combo.findData(PermissionLevel.DENIED.value)
            if c_idx >= 0:
                combo.setCurrentIndex(c_idx)
            combo.blockSignals(False)
            self._settings.capability_levels[cap.value] = PermissionLevel.DENIED.value
        self.permissions_changed.emit()
        self.settings_saved.emit()
        self.refresh_recent_actions()
        self.refresh_privacy_tab()
        self.footer_status.setText("All Pop agent capabilities disabled.")

    def _on_startup_toggled(self, checked: bool) -> None:
        self._settings.start_on_windows_login = checked
        self.settings_saved.emit()

    def _on_memory_toggled(self, checked: bool) -> None:
        self._settings.memory_enabled = checked
        self.settings_saved.emit()

    def _on_retention_changed(self, days: int) -> None:
        self._settings.history_retention_days = days
        self.settings_saved.emit()

    def check_shortcut_conflicts(self) -> tuple[bool, str]:
        chat_sc = self.chat_shortcut_edit.text().strip()
        pop_sc = self.pop_shortcut_edit.text().strip()
        stop_sc = self.stop_shortcut_edit.text().strip()

        pairs = [
            ("orbit_chat", chat_sc),
            ("pop_agent", pop_sc),
            ("emergency_stop", stop_sc),
        ]
        seen: dict[str, str] = {}
        issues: list[str] = []
        for action_id, sc in pairs:
            conflict, msg = self._hotkeys.check_conflict(sc, ignore_action_id=action_id)
            if conflict:
                issues.append(f"{action_id}: {msg}")
            norm = sc.lower().replace(" ", "")
            if norm in seen:
                issues.append(f"{action_id} duplicates {seen[norm]} ({sc}).")
            else:
                seen[norm] = action_id

        if issues:
            text = "Conflicts detected: " + " | ".join(issues)
            self.shortcut_feedback.setText(text)
            return True, text

        text = "No shortcut conflicts detected."
        self.shortcut_feedback.setText(text)
        return False, text

    def apply_shortcuts(self) -> bool:
        has_conflict, message = self.check_shortcut_conflicts()
        if has_conflict:
            self.footer_status.setText(message)
            return False

        chat_sc = self.chat_shortcut_edit.text().strip()
        pop_sc = self.pop_shortcut_edit.text().strip()
        stop_sc = self.stop_shortcut_edit.text().strip()
        self.shortcuts_applied.emit(chat_sc, pop_sc, stop_sc)
        self.footer_status.setText("Global shortcuts updated.")
        return True

    def reset_default_shortcuts(self) -> None:
        self.chat_shortcut_edit.setText(DEFAULT_CHAT_SHORTCUT)
        self.pop_shortcut_edit.setText(DEFAULT_POP_SHORTCUT)
        self.stop_shortcut_edit.setText(DEFAULT_EMERGENCY_STOP_SHORTCUT)
        self.apply_shortcuts()
