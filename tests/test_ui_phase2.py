"""PySide6 UI, tray, single-instance, and startup/shutdown tests for Phases 2-3."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from typing import Callable, Iterator, Mapping
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PySide6.QtCore import QDeadlineTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.bootstrap import create_application_context
from app.core.contracts import CancellationToken, Capability, TaskState
from app.core.single_instance import SingleInstanceGuard
from app.hotkeys.win32_hotkeys import ERROR_HOTKEY_ALREADY_REGISTERED
from app.permissions.models import PermissionLevel
from app.security.credentials import InMemoryCredentialStore
from app.settings.models import ThemeMode
from app.settings.store import SettingsStore
from app.ui.controller import OrbitDesktopApp


class _StubBackend:
    def __init__(self) -> None:
        self.registered: dict[int, tuple[int, int]] = {}

    def register(self, hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> tuple[bool, int]:
        combo = (modifiers, vk_code)
        if combo in self.registered.values():
            return False, ERROR_HOTKEY_ALREADY_REGISTERED
        self.registered[hotkey_id] = combo
        return True, 0

    def unregister(self, hwnd: int, hotkey_id: int) -> None:
        self.registered.pop(hotkey_id, None)


class _FakeLMStudioTransport:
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
        del method, url, headers, payload, timeout_seconds, cancellation_token
        return {"data": [{"id": "local-qwen-test"}]}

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
        yield 'data: {"choices":[{"delta":{"content":"Hello from "}}]}'
        yield 'data: {"choices":[{"delta":{"content":"LM Studio!"}}]}'
        yield "data: [DONE]"


class Phase2DesktopUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _create_controller(self, tmp_dir: str, *, enable_tray: bool = True) -> OrbitDesktopApp:
        store = SettingsStore(Path(tmp_dir) / "settings.json")
        backend = _StubBackend()
        context = create_application_context(
            db_path=Path(tmp_dir) / "orbit.db",
            credential_store=InMemoryCredentialStore(),
            transport=_FakeLMStudioTransport(),
        )
        return OrbitDesktopApp(
            app=self.app,
            context=context,
            settings_store=store,
            hotkey_backend=backend,
            instance_name=f"orbit-test-{uuid4().hex[:10]}",
            enable_tray=enable_tray,
        )

    @staticmethod
    def _wait_for_ui(condition: Callable[[], bool]) -> None:
        """Pump queued Qt events until the expected state or a bounded timeout."""
        deadline = QDeadlineTimer(3000)
        while not condition() and not deadline.hasExpired():
            QTest.qWait(20)

    def test_packaged_preview_disables_hardware_capture_controls(self) -> None:
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("app.ui.chat_window.is_packaged_sensor_disabled", return_value=True),
            patch("app.ui.pop_window.is_packaged_sensor_disabled", return_value=True),
        ):
            ctrl = self._create_controller(tmp, enable_tray=False)
            try:
                ctrl.chat_window.refresh_sensor_states()
                self.assertFalse(ctrl.chat_window.mic_btn.isEnabled())
                self.assertIn("unavailable", ctrl.chat_window.mic_btn.toolTip())
                self.assertFalse(ctrl.pop_window.voice_btn.isEnabled())
                self.assertFalse(ctrl.pop_window.cam_start_btn.isEnabled())
                self.assertFalse(ctrl.pop_window.cam_capture_btn.isEnabled())
                self.assertIn("unavailable", ctrl.pop_window.camera_meta_label.text())
            finally:
                ctrl.shutdown()

    def test_startup_windows_escape_hide_and_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = self._create_controller(tmp, enable_tray=True)
            try:
                results = ctrl.start(initial_mode="chat", show_on_start=True)
                self.assertEqual(len(results), 3)
                self.assertTrue(all(r.registered for r in results))

                self.assertTrue(ctrl.chat_window.isVisible())
                QTest.keyClick(ctrl.chat_window.input_box, Qt.Key.Key_Escape)
                self._wait_for_ui(lambda: not ctrl.chat_window.isVisible())
                self.assertFalse(ctrl.chat_window.isVisible())

                if ctrl.tray is not None and ctrl.tray.is_available:
                    self.assertTrue(ctrl.tray.is_visible)
                    ctrl.tray.open_pop_requested.emit()
                    self.app.processEvents()
                    self.assertTrue(ctrl.pop_window.isVisible())
            finally:
                ctrl.shutdown()
            self.assertEqual(len(ctrl.hotkey_manager.bindings), 0)
            self.assertFalse(ctrl.chat_window.isVisible())
            self.assertFalse(ctrl.pop_window.isVisible())
            self.assertFalse(ctrl.floating_dot.isVisible())

    def test_orbit_chat_send_and_unimplemented_sensor_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = self._create_controller(tmp, enable_tray=False)
            ctrl.settings.selected_model = "local-qwen-test"
            ctrl.chat_window.set_available_models([], selected_model="local-qwen-test")
            ctrl.start(initial_mode="chat", show_on_start=True)
            try:
                self.assertFalse(ctrl.chat_window.is_expanded)
                ctrl.chat_window.input_box.setPlainText("Hello Orbit")
                ctrl.chat_window.send_btn.click()
                self._wait_for_ui(lambda: len(ctrl.chat_window.turns) >= 2)

                self.assertTrue(ctrl.chat_window.is_expanded)
                self.assertEqual(
                    ctrl.chat_window.turns,
                    [("user", "Hello Orbit"), ("assistant", "Hello from LM Studio!")],
                )
                self.assertIn("Hello from LM Studio!", ctrl.chat_window.conversation_view.toPlainText())

                ctrl.chat_window.handle_mic_clicked()
                self.assertIn("denied by default", ctrl.chat_window.status_label.text().lower())

                ctrl.chat_window.handle_screen_clicked()
                self.assertIn("denied by default", ctrl.chat_window.status_label.text().lower())
            finally:
                ctrl.shutdown()

    def test_pop_agent_task_controls_and_emergency_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = self._create_controller(tmp, enable_tray=False)
            ctrl.start(initial_mode="pop", show_on_start=True)
            try:
                ctrl.pop_window.task_input.setText("Organize project notes")
                ctrl.pop_window.start_btn.click()
                self.app.processEvents()

                task = ctrl.pop_window._current_task  # noqa: SLF001
                self.assertIsNotNone(task)
                assert task is not None
                self.assertEqual(task.state, TaskState.PAUSED)
                self.assertGreaterEqual(ctrl.pop_window.history_list.count(), 1)

                ctrl.pop_window.emergency_btn.click()
                self.app.processEvents()
                self.assertTrue(ctrl.context.emergency_stop.is_engaged)
                self.assertEqual(task.state, TaskState.EMERGENCY_STOPPED)
                self.assertFalse(ctrl.pop_window.start_btn.isEnabled())
            finally:
                ctrl.shutdown()

    def test_settings_tabs_theme_and_shortcut_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = self._create_controller(tmp, enable_tray=False)
            ctrl.start(initial_mode="settings", show_on_start=True)
            try:
                self.assertEqual(ctrl.settings_window.tabs.count(), 8)

                ctrl.settings_window.theme_combo.setCurrentIndex(1)
                self.app.processEvents()
                self.assertEqual(ctrl.settings.theme, ThemeMode.LIGHT)

                ctrl.settings_window.pop_shortcut_edit.setText("Alt+Space")
                has_conflict, _ = ctrl.settings_window.check_shortcut_conflicts()
                self.assertTrue(has_conflict)
                self.assertFalse(ctrl.settings_window.apply_shortcuts())

                ctrl.settings_window.pop_shortcut_edit.setText("Ctrl+Alt+P")
                self.assertTrue(ctrl.settings_window.apply_shortcuts())
                self.assertEqual(ctrl.pop_window.shortcut_hint.text(), "Ctrl+Alt+P")

                ctrl.context.policy.set_level(Capability.FILES_READ, PermissionLevel.ASK_EVERY_TIME)
                ctrl.settings_window.revoke_all_permissions()
                self.assertEqual(
                    ctrl.context.policy.get_level(Capability.FILES_READ),
                    PermissionLevel.DENIED,
                )
            finally:
                ctrl.shutdown()

    def test_single_instance_forwards_activation_command(self) -> None:
        instance_name = f"orbit-single-test-{uuid4().hex[:10]}"
        received: list[str] = []
        primary = SingleInstanceGuard(server_name=instance_name)
        secondary = SingleInstanceGuard(server_name=instance_name)
        try:
            self.assertTrue(
                primary.try_acquire_or_notify(
                    "show_chat", on_command=lambda cmd: received.append(cmd)
                )
            )
            self.assertFalse(secondary.try_acquire_or_notify("show_pop"))
            QTest.qWait(80)
            self.assertEqual(received, ["show_pop"])
        finally:
            primary.release()


if __name__ == "__main__":
    unittest.main()
