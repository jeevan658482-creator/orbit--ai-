"""Desktop application controller integrating windows, tray, hotkeys, AI providers, and SQLite."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer

from PySide6.QtWidgets import QApplication

from app.chat.interface import RegistryChatProvider
from app.core.bootstrap import OrbitContext, create_application_context
from app.core.contracts import Capability
from app.core.single_instance import DEFAULT_INSTANCE_NAME, SingleInstanceGuard
from app.hotkeys.win32_hotkeys import (
    WM_HOTKEY,
    GlobalHotkeyManager,
    HotkeyBackend,
    HotkeyRegistrationResult,
)
from app.models.contracts import ModelDescriptor, ModelGenerationConfig, ProviderId
from app.permissions.models import AutonomyLevel, PermissionLevel
from app.settings.models import OrbitSettings, ThemeMode
from app.settings.store import SettingsStore
from app.ui.chat_window import OrbitChatWindow
from app.ui.floating_dot import FloatingDotWidget
from app.ui.icons import create_orbit_icon
from app.ui.pop_window import PopAgentWindow, QtApprovalPrompt
from app.ui.settings_window import SettingsWindow
from app.ui.themes import build_stylesheet, get_palette
from app.ui.tray import SystemTrayManager
from app.workflows.scheduler import EventTriggerType


class _Win32HotkeyEventFilter(QAbstractNativeEventFilter):
    """Routes Windows WM_HOTKEY messages directly to GlobalHotkeyManager."""

    def __init__(self, handler: Callable[[int], bool]) -> None:
        super().__init__()
        self._handler = handler

    def nativeEventFilter(self, eventType, message):  # noqa: N802, ANN001
        if sys.platform == "win32" and bytes(eventType) == b"windows_generic_MSG" and message is not None:
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                if self._handler(int(msg.wParam)):
                    return True, 0
        return False, 0


class OrbitDesktopApp(QObject):
    """Coordinates Orbit Chat, Pop Agent, Settings, Floating Dot, Tray, Hotkeys, and AI."""

    def __init__(
        self,
        *,
        app: QApplication,
        context: OrbitContext | None = None,
        settings_store: SettingsStore | None = None,
        hotkey_backend: HotkeyBackend | None = None,
        instance_name: str = DEFAULT_INSTANCE_NAME,
        enable_tray: bool = True,
    ) -> None:
        super().__init__(app)
        self.app = app
        self._shutting_down = False
        self.context = context or create_application_context()
        self.settings_store = settings_store or SettingsStore()
        self.settings: OrbitSettings = self.settings_store.load()
        self._apply_settings_to_policy()

        # Connect ChatService & AITaskPlanner to live settings
        self.context.chat_service.set_provider(
            RegistryChatProvider(
                self.context.provider_registry,
                self.current_generation_config,
            )
        )
        self.context.ai_planner._config_supplier = self.current_generation_config  # noqa: SLF001

        self.icon = create_orbit_icon()
        self.app.setWindowIcon(self.icon)
        self.app.setQuitOnLastWindowClosed(False)

        self.single_instance = SingleInstanceGuard(server_name=instance_name, parent=self)
        self.hotkey_manager = GlobalHotkeyManager(backend=hotkey_backend)
        self._native_filter = _Win32HotkeyEventFilter(self.hotkey_manager.handle_hotkey_id)
        self.app.installNativeEventFilter(self._native_filter)

        # Windows
        self.chat_window = OrbitChatWindow(
            self.context.chat_service,
            storage=self.context.storage,
            settings=self.settings,
            microphone_service=self.context.microphone_service,
            speech_service=self.context.speech_service,
            tts_service=self.context.tts_service,
            permission_manager=self.context.permission_manager,
            policy=self.context.policy,
            memory_service=self.context.memory_service,
            search_service=self.context.universal_search,
        )
        self.pop_window = PopAgentWindow(
            lifecycle=self.context.lifecycle,
            emergency_stop=self.context.emergency_stop,
            permission_manager=self.context.permission_manager,
            policy=self.context.policy,
            tool_executor=self.context.tool_executor,
            agent_engine=self.context.agent_engine,
            storage=self.context.storage,
            model_config_supplier=self.current_generation_config,
            microphone_service=self.context.microphone_service,
            speech_service=self.context.speech_service,
            camera_service=self.context.camera_service,
            provider_registry=self.context.provider_registry,
            settings=self.settings,
            teach_mode=self.context.teach_mode,
            workflow_engine=self.context.workflow_engine,
            profile_registry=self.context.profile_registry,
            always_on_top=self.settings.always_on_top,
            animations_enabled=self.settings.animations_enabled,
            shortcut_label=self.settings.pop_shortcut,
        )
        self.pop_window.set_model_context(
            self.settings.selected_provider, self.settings.selected_model
        )
        self.context.permission_manager.set_approval_prompt(
            QtApprovalPrompt(parent_provider=self.pop_window)
        )

        self.floating_dot = FloatingDotWidget(always_on_top=self.settings.always_on_top)
        self.settings_window = SettingsWindow(
            settings=self.settings,
            hotkey_manager=self.hotkey_manager,
            policy=self.context.policy,
            permission_manager=self.context.permission_manager,
            audit_sink=self.context.audit_sink,
            storage=self.context.storage,
            provider_registry=self.context.provider_registry,
            identity=self.context.identity,
            connector_registry=self.context.connector_registry,
            app_discovery=self.context.app_discovery,
            mic_service=self.context.microphone_service,
            speech_service=self.context.speech_service,
            tts_service=self.context.tts_service,
            camera_service=self.context.camera_service,
            memory_service=self.context.memory_service,
            search_service=self.context.universal_search,
            workflow_engine=self.context.workflow_engine,
            teach_mode=self.context.teach_mode,
            scheduler_service=self.context.scheduler_service,
            plugin_manager=self.context.plugin_manager,
            mcp_manager=self.context.mcp_manager,
        )
        self.tray = SystemTrayManager(self.icon, parent=self) if enable_tray else None

        self._scheduler_timer = QTimer(self)
        self._scheduler_timer.setInterval(15000)
        self._scheduler_timer.timeout.connect(self._on_scheduler_tick)
        if self.tray is not None:
            self.context.scheduler_service.set_notification_callback(
                lambda title, msg: self.tray.show_message(title, msg) if self.tray else None
            )

        self._wire_signals()
        self.apply_theme(self.settings.theme)
        self.set_floating_dot_visible(self.settings.show_floating_dot)
        if self.tray is not None:
            self.tray.update_shortcut_labels(
                self.settings.chat_shortcut, self.settings.pop_shortcut, self.settings.emergency_stop_shortcut
            )
            self.tray.set_dot_checked(self.settings.show_floating_dot)

    def current_generation_config(self) -> ModelGenerationConfig:
        pid = ProviderId(self.settings.selected_provider)
        return ModelGenerationConfig(
            provider_id=pid,
            model=self.settings.selected_model,
            endpoint=self.settings.endpoint_for_provider(pid.value),
            temperature=self.settings.temperature,
            max_tokens=self.settings.max_tokens,
            timeout_seconds=float(self.settings.request_timeout_seconds),
            offline_mode=self.settings.offline_mode,
        )

    def _apply_settings_to_policy(self) -> None:
        self.context.policy.autonomy_level = AutonomyLevel(self.settings.autonomy_level)
        self.context.policy.session_ttl_seconds = self.settings.session_ttl_seconds
        self.context.policy.authorized_apps = list(self.settings.authorized_apps)
        self.context.policy.allowed_directories = list(self.settings.allowed_directories)
        self.context.policy.protected_folders = list(self.settings.protected_folders)
        for cap in Capability:
            raw_lvl = self.settings.capability_levels.get(cap.value, PermissionLevel.DENIED.value)
            self.context.policy.set_level(cap, PermissionLevel(raw_lvl))
        disabled = set(self.settings.disabled_connectors)
        for conn in self.context.connector_registry.all():
            conn.set_enabled(conn.connector_id not in disabled)
        self.context.microphone_service.select_device(self.settings.mic_device_id or None)
        self.context.camera_service.select_camera(self.settings.camera_device_id or None)
        self.context.tts_service.configure(
            voice_name=self.settings.tts_voice,
            rate=self.settings.tts_rate,
            volume=self.settings.tts_volume,
        )
        self.context.tts_service.auto_speak = self.settings.tts_auto_speak
        self.context.memory_service.enabled = self.settings.memory_enabled
        self.context.memory_service.allow_cloud_sharing = self.settings.memory_allow_cloud
        self.context.memory_service.retention_days = self.settings.history_retention_days
        self.context.embedding_provider.configure(
            endpoint=self.settings.embedding_endpoint,
            model=self.settings.embedding_model,
            enabled=self.settings.embedding_enabled,
        )
        self.context.agent_engine.set_active_profile(self.settings.active_agent_profile)

    def _wire_signals(self) -> None:
        self.chat_window.open_settings_requested.connect(self.show_settings)
        self.chat_window.open_pop_requested.connect(self.show_pop)
        self.chat_window.model_selected.connect(self._on_model_selected)
        self.chat_window.pin_toggled.connect(self._on_always_on_top_changed)

        self.pop_window.open_settings_requested.connect(self.show_settings)
        self.pop_window.open_chat_requested.connect(self.show_chat)
        self.pop_window.autonomy_mode_changed.connect(self._on_pop_autonomy_changed)
        self.pop_window.pin_toggled.connect(self._on_always_on_top_changed)

        self.floating_dot.chat_requested.connect(self.toggle_chat)
        self.floating_dot.pop_requested.connect(self.toggle_pop)
        self.floating_dot.emergency_stop_requested.connect(self._on_emergency_stop)
        self.floating_dot.settings_requested.connect(self.show_settings)
        self.floating_dot.hide_dot_requested.connect(lambda: self.set_floating_dot_visible(False))
        self.pop_window.activity_changed.connect(self._on_pop_activity_changed)
        self.pop_window.emergency_stop_reset.connect(self._on_emergency_stop_reset)

        self.settings_window.theme_changed.connect(
            lambda mode: self.apply_theme(ThemeMode(mode))
        )
        self.settings_window.always_on_top_changed.connect(self._on_always_on_top_changed)
        self.settings_window.floating_dot_changed.connect(self.set_floating_dot_visible)
        self.settings_window.animations_changed.connect(self._on_animations_changed)
        self.settings_window.shortcuts_applied.connect(self.update_shortcuts)
        self.settings_window.permissions_changed.connect(self.pop_window.sync_autonomy_from_policy)
        self.settings_window.permissions_changed.connect(self.chat_window.refresh_sensor_states)
        self.settings_window.permissions_changed.connect(self.settings_window.refresh_integrations_dashboard)
        self.settings_window.permissions_changed.connect(self.settings_window.refresh_phase7_dashboard)
        self.settings_window.models_detected.connect(self._on_models_detected)
        self.settings_window.ai_settings_changed.connect(self._on_ai_settings_changed)
        self.settings_window.settings_saved.connect(self.save_settings)
        self.settings_window.first_question_requested.connect(self.show_chat)

        if self.tray is not None:
            self.tray.open_chat_requested.connect(self.toggle_chat)
            self.tray.open_pop_requested.connect(self.toggle_pop)
            self.tray.toggle_dot_requested.connect(self._toggle_dot_from_tray)
            self.tray.open_settings_requested.connect(self.show_settings)
            self.tray.emergency_stop_requested.connect(self._on_emergency_stop)
            self.tray.quit_requested.connect(self.shutdown)

    def start(
        self,
        *,
        initial_mode: str = "chat",
        show_on_start: bool = True,
    ) -> list[HotkeyRegistrationResult]:
        if self.tray is not None:
            self.tray.show()
        self._scheduler_timer.start()
        self.context.scheduler_service.emit_event(EventTriggerType.STARTUP, target_value="orbit_startup")
        results = self.register_global_shortcuts()
        if show_on_start:
            if initial_mode == "pop":
                self.show_pop()
            elif initial_mode == "settings":
                self.show_settings()
            elif initial_mode != "tray":
                self.show_chat()

        conflicts = [res for res in results if not res.registered]
        if conflicts and self.tray is not None:
            summary = "; ".join(f"{r.action_id}: {r.error_message}" for r in conflicts)
            self.tray.notify("Orbit Shortcut Conflict", summary)
        return results

    def acquire_single_instance(self, command: str = "show_chat") -> bool:
        return self.single_instance.try_acquire_or_notify(
            command=command,
            on_command=self.handle_instance_command,
        )

    def handle_instance_command(self, command: str) -> None:
        if command == "show_pop":
            self.show_pop()
        elif command == "show_settings":
            self.show_settings()
        else:
            self.show_chat()

    def register_global_shortcuts(self) -> list[HotkeyRegistrationResult]:
        results = [
            self.hotkey_manager.register_action(
                "orbit_chat",
                self.settings.chat_shortcut,
                self.toggle_chat,
            ),
            self.hotkey_manager.register_action(
                "pop_agent",
                self.settings.pop_shortcut,
                self.toggle_pop,
            ),
            self.hotkey_manager.register_action(
                "emergency_stop",
                self.settings.emergency_stop_shortcut,
                self._on_emergency_stop,
            ),
        ]

        if self.tray is not None:
            labels = {result.action_id: result.shortcut if result.registered else "unavailable" for result in results}
            self.tray.update_shortcut_labels(labels["orbit_chat"], labels["pop_agent"], labels["emergency_stop"])
        return results

    def update_shortcuts(
        self,
        chat_sc: str,
        pop_sc: str,
        stop_sc: str,
    ) -> list[HotkeyRegistrationResult]:
        self.settings.chat_shortcut = chat_sc
        self.settings.pop_shortcut = pop_sc
        self.settings.emergency_stop_shortcut = stop_sc
        results = self.register_global_shortcuts()
        self.chat_window.update_shortcut_label(chat_sc)
        self.pop_window.update_shortcut_label(pop_sc)
        self.save_settings()
        return results

    def apply_theme(self, mode: ThemeMode) -> None:
        self.settings.theme = mode
        self.app.setStyleSheet(build_stylesheet(mode))
        pal = get_palette(mode)
        self.floating_dot.set_theme_colors(pal.bg_window, pal.border, pal.accent)
        self.chat_window.refresh_theme()

    def set_floating_dot_visible(self, visible: bool) -> None:
        self.settings.show_floating_dot = visible
        self.floating_dot.setVisible(visible)
        if self.tray is not None:
            self.tray.set_dot_checked(visible)
        self.settings_window.floating_dot_cb.blockSignals(True)
        self.settings_window.floating_dot_cb.setChecked(visible)
        self.settings_window.floating_dot_cb.blockSignals(False)

    def _toggle_dot_from_tray(self) -> None:
        self.set_floating_dot_visible(not self.floating_dot.isVisible())
        self.save_settings()

    def _on_always_on_top_changed(self, enabled: bool) -> None:
        self.settings.always_on_top = enabled
        self.chat_window.set_always_on_top(enabled)
        self.pop_window.set_always_on_top(enabled)
        self.save_settings()

    def _on_animations_changed(self, enabled: bool) -> None:
        self.settings.animations_enabled = enabled
        self.chat_window.set_animations_enabled(enabled)
        self.pop_window.set_animations_enabled(enabled)

    def _on_model_selected(self, model_name: str) -> None:
        self.settings.selected_model = model_name
        self.pop_window.set_model_context(self.settings.selected_provider, model_name)
        self.save_settings()

    def _on_pop_autonomy_changed(self, autonomy_value: str) -> None:
        self.settings.autonomy_level = autonomy_value
        idx = self.settings_window.autonomy_combo.findData(autonomy_value)
        if idx >= 0:
            self.settings_window.autonomy_combo.blockSignals(True)
            self.settings_window.autonomy_combo.setCurrentIndex(idx)
            self.settings_window.autonomy_combo.blockSignals(False)
        self.save_settings()

    def _on_models_detected(self, models: list[ModelDescriptor]) -> None:
        self.chat_window.set_available_models(models, selected_model=self.settings.selected_model)

    def _on_ai_settings_changed(self) -> None:
        self.chat_window.set_available_models(
            self.settings_window._detected_models,  # noqa: SLF001
            selected_model=self.settings.selected_model,
        )
        self.chat_window.status_label.setText(self.chat_window._default_status_text())  # noqa: SLF001
        self.pop_window.set_model_context(
            self.settings.selected_provider, self.settings.selected_model
        )

    def _on_emergency_stop(self) -> None:
        self.floating_dot.set_status_mode("danger")
        self.chat_window.stop_generation()
        self.pop_window.trigger_emergency_stop()

    def _on_pop_activity_changed(self, active: bool) -> None:
        if self.context.emergency_stop.is_engaged:
            return
        self.floating_dot.set_status_mode("active" if active else "idle")

    def _on_emergency_stop_reset(self) -> None:
        self.floating_dot.set_status_mode("idle")

    def show_chat(self) -> None:
        self.chat_window.show_floating()

    def toggle_chat(self) -> None:
        self.chat_window.toggle_floating()

    def show_pop(self) -> None:
        self.pop_window.show_floating()

    def toggle_pop(self) -> None:
        self.pop_window.toggle_floating()

    def show_settings(self) -> None:
        self.settings_window.refresh_recent_actions()
        self.settings_window.refresh_privacy_tab()
        self.settings_window.refresh_integrations_dashboard()
        self.settings_window.refresh_phase7_dashboard()
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()

    def _on_scheduler_tick(self) -> None:
        if not self._shutting_down:
            self.context.scheduler_service.tick()

    def save_settings(self) -> None:
        if self._shutting_down:
            return
        self.settings_store.save(self.settings)
        # Mirror non-secret model preferences in SQLite preferences table
        self.context.storage.set_preference(
            "ai_model_preferences",
            {
                "provider_id": self.settings.selected_provider,
                "model_id": self.settings.selected_model,
                "temperature": self.settings.temperature,
                "max_tokens": self.settings.max_tokens,
                "timeout_seconds": self.settings.request_timeout_seconds,
                "offline_mode": self.settings.offline_mode,
            },
        )

    def shutdown(self) -> None:
        self._shutting_down = True
        self._scheduler_timer.stop()
        self.context.teach_mode.stop_recording()
        self.chat_window.stop_generation()
        self.chat_window.wait_for_idle(1500)
        self.pop_window.stop_current_task()
        self.pop_window.wait_for_tool_idle(1500)
        self.settings_window.wait_for_probe_idle(1500)
        self.hotkey_manager.unregister_all()
        self.app.removeNativeEventFilter(self._native_filter)
        self.settings_store.save(self.settings)
        self.context.microphone_service.force_stop()
        self.context.camera_service.stop_camera()
        self.context.tts_service.stop()
        self.context.browser_service.close()
        self.context.storage.optimize()
        self.context.storage.close()
        self.chat_window.hide()
        self.pop_window.hide()
        self.floating_dot.hide()
        self.settings_window.hide()
        if self.tray is not None:
            self.tray.hide()
        self.single_instance.release()
        self.app.quit()
