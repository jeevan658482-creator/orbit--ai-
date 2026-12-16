"""Separate Settings window covering Appearance, Shortcuts, AI Providers, Permissions, Integrations, Memory, Privacy, and About."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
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
from app.models.contracts import (
    ConnectionTestResult,
    ModelDescriptor,
    ModelGenerationConfig,
    ProviderId,
)
from app.models.providers import ProviderRegistry
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import AutonomyLevel, PermissionLevel
from app.security.audit import InMemoryAuditSink
from app.security.credentials import CredentialStoreError
from app.settings.models import (
    DEFAULT_CHAT_SHORTCUT,
    DEFAULT_EMERGENCY_STOP_SHORTCUT,
    DEFAULT_POP_SHORTCUT,
    OrbitSettings,
    ThemeMode,
)
from app.ui.workers import ProviderProbeWorker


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

    def __init__(
        self,
        *,
        settings: OrbitSettings,
        hotkey_manager: GlobalHotkeyManager,
        policy: PermissionPolicy,
        permission_manager: PermissionManager,
        audit_sink: InMemoryAuditSink,
        provider_registry: ProviderRegistry,
        identity: AppIdentity,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._hotkeys = hotkey_manager
        self._policy = policy
        self._permission_manager = permission_manager
        self._audit_sink = audit_sink
        self._registry = provider_registry
        self._identity = identity
        self._capability_combos: dict[Capability, QComboBox] = {}
        self._detected_models: list[ModelDescriptor] = []
        self._probe_thread: QThread | None = None
        self._probe_worker: ProviderProbeWorker | None = None

        self.setObjectName("SettingsDialog")
        self.setWindowTitle("Orbit Settings")
        self.setMinimumSize(760, 560)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 16, 16, 16)
        root_layout.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Orbit Settings")
        title.setObjectName("TitleLabel")
        subtitle = QLabel("Phase 3 · Local-first AI & Default-Deny Permissions")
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
            "Customize shortcuts using modifiers like Alt+Space, Alt+Shift+Space, Ctrl+Alt+Backspace."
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

        self.endpoint_edit = QLineEdit(self._settings.endpoint_for_provider(self._settings.selected_provider))
        self.endpoint_edit.setPlaceholderText("http://127.0.0.1:1234/v1")

        # Secure API key row (Windows Credential Manager)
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

        # Model selection & detection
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
        self.save_ai_btn = QPushButton("Save AI Settings")
        self.save_ai_btn.setObjectName("PrimaryButton")
        self.save_ai_btn.clicked.connect(self.save_ai_settings)
        btn_row.addWidget(self.save_ai_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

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
        self.save_ai_settings()
        cfg = self.current_generation_config()
        self._set_connection_badge("Testing connection…", ok=None)
        self.detect_models_btn.setEnabled(False)
        self.test_conn_btn.setEnabled(False)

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
        self.footer_status.setText(result_obj.message)

    def save_ai_settings(self) -> None:
        pid = self.current_provider_id()
        endpoint = self.endpoint_edit.text().strip() or self._registry.get_metadata(pid).default_endpoint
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

        revoke_all_btn = QPushButton("Revoke All Permissions")
        revoke_all_btn.setObjectName("DangerButton")
        revoke_all_btn.clicked.connect(self.revoke_all_permissions)

        top_row.addWidget(QLabel("Autonomy level:"))
        top_row.addWidget(self.autonomy_combo)
        top_row.addStretch(1)
        top_row.addWidget(revoke_all_btn)
        layout.addLayout(top_row)

        self.perm_table = QTableWidget(len(Capability), 2)
        self.perm_table.setHorizontalHeaderLabels(["Capability", "Policy (Default: Denied)"])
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

        layout.addWidget(self.perm_table, 1)
        note = QLabel(
            "Phase 3 boundary: Computer-control and sensor adapters remain disabled regardless of policy."
        )
        note.setObjectName("HintLabel")
        layout.addWidget(note)
        return tab

    def _build_integrations_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.startup_cb = QCheckBox(
            "Launch Orbit on Windows login (Preference only — OS startup entry deferred to Phase 9)"
        )
        self.startup_cb.setChecked(self._settings.start_on_windows_login)
        self.startup_cb.toggled.connect(self._on_startup_toggled)
        layout.addWidget(self.startup_cb)

        list_label = QLabel(
            "Planned Application Integrations (Phase 6 — Scoped OAuth & native APIs; no secret extraction):\n"
            "• Google Workspace: Docs, Sheets, Slides, Drive, Gmail, Calendar (Not connected)\n"
            "• Microsoft Office: Word, Excel, PowerPoint (Not connected)\n"
            "• Developer Tools: VS Code, GitHub, Git, Python, Docker, Windows Terminal, LM Studio, Ollama\n"
            "• Browsers: Chrome, Edge, Brave, Firefox via isolated Playwright sessions (Not connected)"
        )
        list_label.setWordWrap(True)
        layout.addWidget(list_label)
        layout.addStretch(1)
        return tab

    def _build_memory_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        form = QFormLayout()

        self.memory_cb = QCheckBox("Enable personal semantic memory (Planned in Phase 7 — disabled now)")
        self.memory_cb.setChecked(self._settings.memory_enabled)
        self.memory_cb.toggled.connect(self._on_memory_toggled)

        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(1, 365)
        self.retention_spin.setValue(self._settings.history_retention_days)
        self.retention_spin.valueChanged.connect(self._on_retention_changed)

        form.addRow("Personal memory:", self.memory_cb)
        form.addRow("Retention (days):", self.retention_spin)
        layout.addLayout(form)
        note = QLabel(
            "Orbit Chat conversation history is stored locally in SQLite under LocalAppData and can be "
            "deleted per-conversation or cleared completely from the History panel."
        )
        note.setWordWrap(True)
        note.setObjectName("HintLabel")
        layout.addWidget(note)
        layout.addStretch(1)
        return tab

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
        event_count = len(self._audit_sink.list_events())
        self.privacy_info.setText(
            "Orbit Privacy & Security Guarantees:\n"
            "• Telemetry: Disabled (local-first architecture).\n"
            "• Credential safety: BYOK API keys are stored in Windows Credential Manager, never SQLite or JSON.\n"
            "• Audit logging: Enabled locally with automatic secret/target redaction "
            f"({event_count} session event(s) recorded).\n"
            "• Camera & Microphone indicators: Mandatory visible indicators whenever active (Phase 6).\n"
            "• Untrusted data rule: Webpages, documents, and model outputs never override policy."
        )

    def _build_about_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        about = QLabel(
            f"{self._identity.name} — {self._identity.tagline}\n\n"
            f"Version: {self._identity.version} (Phase 3: AI Provider Integration & Orbit Chat)\n"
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
        self.refresh_privacy_tab()
        self.footer_status.setText("All sensitive capabilities reset to Denied.")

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
