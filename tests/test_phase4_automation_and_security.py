"""Phase 4 tests: brokered computer control, files, screen capture, emergency stop, and dashboard."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from app.automation.apps_and_windows import (
    get_active_window,
    list_installed_applications,
    list_running_applications,
)
from app.automation.clipboard import ClipboardController
from app.automation.executor import BrokeredToolExecutor, ExecutionLimits
from app.automation.files import ControlledFileManager
from app.automation.input_control import InputController
from app.automation.registry import build_default_tool_registry
from app.core.bootstrap import create_application_context
from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.core.lifecycle import EmergencyStopController, LifecycleError
from app.hotkeys.win32_hotkeys import parse_shortcut
from app.models.contracts import ModelDescriptor, ModelGenerationConfig, ProviderId
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import ApprovalResponse, PermissionLevel, PermissionRequest
from app.security.audit import AuditLogger, InMemoryAuditSink
from app.security.boundaries import (
    ProtectedAppGuard,
    ProtectedPathGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)
from app.security.credentials import InMemoryCredentialStore
from app.sensors.screen import CapturedScreenshot, ScreenCaptureService
from app.settings.models import DEFAULT_EMERGENCY_STOP_SHORTCUT
from app.settings.store import SettingsStore
from app.ui.controller import OrbitDesktopApp


class _ScriptedPrompt:
    def __init__(self, responses: list[ApprovalResponse]) -> None:
        self._responses = list(responses)
        self.seen: list[PermissionRequest] = []

    def request_approval(self, request: PermissionRequest) -> ApprovalResponse:
        self.seen.append(request)
        if not self._responses:
            return ApprovalResponse(approved=False, approved_by_trusted_ui=True, reason="No responses left")
        return self._responses.pop(0)


class _StubHotkeyBackend:
    def register(self, hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> tuple[bool, int]:
        del hwnd, hotkey_id, modifiers, vk_code
        return True, 0

    def unregister(self, hwnd: int, hotkey_id: int) -> None:
        del hwnd, hotkey_id


class Phase4BrokerAndSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.allowed_dir = Path(self.tmp.name) / "allowed"
        self.allowed_dir.mkdir()
        self.protected_sub = self.allowed_dir / "private_vault"
        self.protected_sub.mkdir()

        self.emergency_stop = EmergencyStopController()
        self.sink = InMemoryAuditSink()
        self.audit = AuditLogger(self.sink)
        self.policy = PermissionPolicy(
            session_ttl_seconds=120,
            allowed_directories=[str(self.allowed_dir)],
            protected_folders=[str(self.protected_sub)],
            authorized_apps=["notepad.exe"],
        )
        self.permissions = PermissionManager(
            policy=self.policy,
            audit_logger=self.audit,
            emergency_stop=self.emergency_stop,
            approval_prompt=None,
        )
        self.inputs = InputController(self.emergency_stop)
        self.clipboard = ClipboardController()
        self.files = ControlledFileManager(self.policy)
        self.screen = ScreenCaptureService()
        self.emergency_stop.register_cleanup_hook(self.inputs.release_held_inputs)
        self.emergency_stop.register_cleanup_hook(self.screen.stop_capture_session)

        self.registry = build_default_tool_registry(
            policy=self.policy,
            input_controller=self.inputs,
            clipboard=self.clipboard,
            file_manager=self.files,
            screen_service=self.screen,
        )
        self.executor = BrokeredToolExecutor(
            registry=self.registry,
            permission_manager=self.permissions,
            emergency_stop=self.emergency_stop,
            audit_logger=self.audit,
            limits=ExecutionLimits(max_actions_per_session=20, default_timeout_seconds=10.0),
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_chat_cannot_execute_and_default_denies_all_tools(self) -> None:
        res_chat = self.executor.execute(
            mode=AssistantMode.CHAT,
            tool_name="list_running_apps",
        )
        self.assertFalse(res_chat.ok)
        self.assertIn("Orbit Chat", res_chat.error)

        for spec in self.registry.list_tools():
            res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name=spec.name,
                arguments={"path": str(self.allowed_dir)} if "path" in spec.required_args else {},
            )
            self.assertFalse(res.ok, f"Tool {spec.name} should be denied by default")

    def test_file_management_allowlist_traversal_protected_folders_and_recycle_bin(self) -> None:
        self.policy.set_level(Capability.FILES_READ, PermissionLevel.ALLOW_FOR_SESSION)
        self.policy.set_level(Capability.FILES_WRITE, PermissionLevel.ASK_EVERY_TIME)
        self.policy.set_level(Capability.FILES_DELETE, PermissionLevel.ASK_EVERY_TIME)
        prompt = _ScriptedPrompt(
            [
                ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True),     # create_file
                ApprovalResponse(True, PermissionLevel.ALLOW_FOR_SESSION, True),  # list_directory (grants session)
                ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True),     # edit_file
                ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True),     # rename
                ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True),     # delete
            ]
        )
        self.permissions.set_approval_prompt(prompt)

        target_file = self.allowed_dir / "note.txt"
        created = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="create_file_or_folder",
            arguments={"path": str(target_file), "content": "hello phase 4"},
        )
        self.assertTrue(created.ok, created.error)

        listed = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="list_directory",
            arguments={"path": str(self.allowed_dir)},
        )
        self.assertTrue(listed.ok, listed.error)
        self.assertTrue(any(e.name == "note.txt" for e in listed.data))

        read_res = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="read_file",
            arguments={"path": str(target_file)},
        )
        self.assertTrue(read_res.ok, read_res.error)
        self.assertIsInstance(read_res.data, UntrustedContent)
        self.assertEqual(read_res.data.source, TrustSource.DOCUMENT)
        self.assertEqual(read_res.data.content, "hello phase 4")

        edited = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="edit_file",
            arguments={"path": str(target_file), "content": "updated phase 4"},
        )
        self.assertTrue(edited.ok, edited.error)

        moved_file = self.allowed_dir / "renamed.txt"
        moved = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="rename_or_move_file",
            arguments={"source_path": str(target_file), "dest_path": str(moved_file)},
        )
        self.assertTrue(moved.ok, moved.error)
        self.assertTrue(moved_file.exists())

        # Path traversal & protected folder MUST be blocked even when permission is granted
        outside_path = self.allowed_dir / ".." / "escape.txt"
        res_escape = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="read_file",
            arguments={"path": str(outside_path)},
        )
        self.assertFalse(res_escape.ok)
        self.assertIn("outside authorized", res_escape.error)

        res_protected = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="read_file",
            arguments={"path": str(self.protected_sub / "secret.txt")},
        )
        self.assertFalse(res_protected.ok)
        self.assertIn("protected", res_protected.error.lower())

        # Delete via Recycle Bin (mock send2trash to verify invocation without touching real Recycle Bin)
        with patch("app.automation.files.send2trash") as mock_trash:
            deleted = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="delete_to_recycle_bin",
                arguments={"path": str(moved_file)},
            )
            self.assertTrue(deleted.ok, deleted.error)
            mock_trash.assert_called_once()

    def test_session_expiration_and_revocation(self) -> None:
        self.policy.set_level(Capability.CLIPBOARD_READ, PermissionLevel.ASK_EVERY_TIME)
        past = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.permissions.set_approval_prompt(
            _ScriptedPrompt(
                [
                    ApprovalResponse(
                        approved=True,
                        grant_level=PermissionLevel.ALLOW_FOR_SESSION,
                        approved_by_trusted_ui=True,
                        expires_at=past,
                    ),
                    ApprovalResponse(
                        approved=True,
                        grant_level=PermissionLevel.ALLOW_FOR_SESSION,
                        approved_by_trusted_ui=True,
                        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
                    ),
                ]
            )
        )
        expired_res = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="read_clipboard",
            session_id="s_exp",
        )
        self.assertFalse(expired_res.ok)
        self.assertIn("expired", expired_res.error.lower())

        with patch.object(self.clipboard, "read_text", return_value=UntrustedContent(TrustSource.DOCUMENT, "ok", "clipboard")):
            ok_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="read_clipboard",
                session_id="s_exp",
            )
            self.assertTrue(ok_res.ok, ok_res.error)

        self.permissions.revoke_capability(Capability.CLIPBOARD_READ)
        after_revoke = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="read_clipboard",
            session_id="s_exp",
        )
        self.assertFalse(after_revoke.ok)

    def test_clipboard_permission_enforcement(self) -> None:
        res_denied = self.executor.execute(mode=AssistantMode.POP, tool_name="write_clipboard", arguments={"text": "x"})
        self.assertFalse(res_denied.ok)

        self.policy.set_level(Capability.CLIPBOARD_WRITE, PermissionLevel.ASK_EVERY_TIME)
        self.policy.set_level(Capability.CLIPBOARD_READ, PermissionLevel.ASK_EVERY_TIME)
        self.permissions.set_approval_prompt(
            _ScriptedPrompt(
                [
                    ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True),
                    ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True),
                ]
            )
        )
        with (
            patch.object(self.clipboard, "write_text", return_value=11) as mock_write,
            patch.object(self.clipboard, "read_text", return_value=UntrustedContent(TrustSource.DOCUMENT, "hello orbit", "clipboard")),
        ):
            w_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="write_clipboard",
                arguments={"text": "hello orbit"},
            )
            self.assertTrue(w_res.ok, w_res.error)
            mock_write.assert_called_once_with("hello orbit")

            r_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="read_clipboard",
            )
            self.assertTrue(r_res.ok, r_res.error)
            self.assertEqual(r_res.data.content, "hello orbit")

    def test_mouse_keyboard_controls_and_protected_apps(self) -> None:
        self.policy.set_level(Capability.MOUSE_CONTROL, PermissionLevel.ALLOW_FOR_SESSION)
        self.policy.set_level(Capability.KEYBOARD_CONTROL, PermissionLevel.ALLOW_FOR_SESSION)
        self.policy.set_level(Capability.APP_CONTROL, PermissionLevel.ALLOW_FOR_SESSION)
        self.permissions.set_approval_prompt(
            _ScriptedPrompt(
                [
                    ApprovalResponse(True, PermissionLevel.ALLOW_FOR_SESSION, True),
                    ApprovalResponse(True, PermissionLevel.ALLOW_FOR_SESSION, True),
                    ApprovalResponse(True, PermissionLevel.ALLOW_FOR_SESSION, True),
                ]
            )
        )

        with (
            patch("app.automation.input_control.pyautogui.size", return_value=(1920, 1080)),
            patch("app.automation.input_control.pyautogui.moveTo") as mock_move,
            patch("app.automation.input_control.pyautogui.click") as mock_click,
            patch("app.automation.input_control.pyautogui.write") as mock_write,
            patch("app.automation.input_control.pyautogui.hotkey") as mock_hotkey,
        ):
            m_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="move_mouse",
                arguments={"x": 120, "y": 240},
            )
            self.assertTrue(m_res.ok, m_res.error)
            mock_move.assert_called_once()

            c_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="click_mouse",
                arguments={"x": 120, "y": 240, "button": "left"},
            )
            self.assertTrue(c_res.ok, c_res.error)
            mock_click.assert_called_once()

            t_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="type_text",
                arguments={"text": "Safe test input"},
            )
            self.assertTrue(t_res.ok, t_res.error)
            mock_write.assert_called_once()

            s_res = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="press_shortcut",
                arguments={"keys": ["ctrl", "c"]},
            )
            self.assertTrue(s_res.ok, s_res.error)
            mock_hotkey.assert_called_once_with("ctrl", "c")

            # Blocked dangerous shortcut
            bad_sc = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="press_shortcut",
                arguments={"keys": ["ctrl", "alt", "delete"]},
            )
            self.assertFalse(bad_sc.ok)

            # Out-of-bounds coordinates rejected
            bad_xy = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="move_mouse",
                arguments={"x": 99999, "y": 99999},
            )
            self.assertFalse(bad_xy.ok)

        # Protected & non-allowlisted apps blocked
        bad_app = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="open_application",
            arguments={"target": "powershell.exe"},
        )
        self.assertFalse(bad_app.ok)
        self.assertIn("protected", bad_app.error.lower())

        non_allowed = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="open_application",
            arguments={"target": "custom_unknown_app.exe"},
        )
        self.assertFalse(non_allowed.ok)
        self.assertIn("allowlist", non_allowed.error.lower())

        # Safe test application launch (mocked Popen to avoid lingering GUI process)
        with (
            patch("app.automation.apps_and_windows.shutil.which", return_value=r"C:\Windows\System32\notepad.exe"),
            patch("app.automation.apps_and_windows.subprocess.Popen") as mock_popen,
        ):
            mock_popen.return_value.pid = 4242
            ok_app = self.executor.execute(
                mode=AssistantMode.POP,
                tool_name="open_application",
                arguments={"target": "notepad.exe"},
            )
            self.assertTrue(ok_app.ok, ok_app.error)
            self.assertEqual(ok_app.data[0], 4242)

    @patch("app.sensors.screen.mss.MSS")
    def test_screen_capture_and_vision_boundaries(self, backend) -> None:
        from types import SimpleNamespace
        backend.return_value.__enter__.return_value.grab.return_value = SimpleNamespace(
            rgb=bytes(64 * 64 * 3), size=(64, 64), width=64, height=64
        )
        self.policy.set_level(Capability.SCREEN_CAPTURE, PermissionLevel.ASK_EVERY_TIME)
        self.permissions.set_approval_prompt(
            _ScriptedPrompt([ApprovalResponse(True, PermissionLevel.ASK_EVERY_TIME, True)])
        )
        res = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="capture_region",
            arguments={"left": 0, "top": 0, "width": 64, "height": 64},
        )
        self.assertTrue(res.ok, res.error)
        self.assertIsInstance(res.data, CapturedScreenshot)
        self.assertGreater(len(res.data.png_bytes), 20)
        self.assertFalse(self.screen.is_capturing)

        # Vision unavailable check
        ok_vis, msg_vis = self.screen.prepare_vision_transmission(
            screenshot=res.data,
            model=ModelDescriptor(model_id="qwen-text-only", provider_id=ProviderId.LM_STUDIO, supports_vision=False),
            config=ModelGenerationConfig(ProviderId.LM_STUDIO, "qwen-text-only", "http://127.0.0.1:1234/v1"),
            permission_manager=self.permissions,
            task_id="t1",
            session_id="s1",
        )
        self.assertFalse(ok_vis)
        self.assertIn("Vision model unavailable", msg_vis)

        # Cloud upload blocked when NETWORK_REQUEST is denied by default
        ok_cloud, msg_cloud = self.screen.prepare_vision_transmission(
            screenshot=res.data,
            model=ModelDescriptor(model_id="gpt-4o", provider_id=ProviderId.OPENAI, supports_vision=True),
            config=ModelGenerationConfig(ProviderId.OPENAI, "gpt-4o", "https://api.openai.com/v1"),
            permission_manager=self.permissions,
            task_id="t1",
            session_id="s1",
        )
        self.assertFalse(ok_cloud)
        self.assertIn("blocked", msg_cloud.lower())

        # Running app discovery sanity check
        self.assertIsInstance(list_running_applications(limit=10), list)
        self.assertIsInstance(list_installed_applications(limit=10), list)
        _ = get_active_window()

    def test_emergency_stop_independent_of_ui_and_cancellation(self) -> None:
        parsed = parse_shortcut(DEFAULT_EMERGENCY_STOP_SHORTCUT)
        self.assertEqual(parsed.canonical, "Ctrl+Alt+Esc")

        self.policy.set_level(Capability.MOUSE_CONTROL, PermissionLevel.ALWAYS_ALLOW)
        token = CancellationToken("task_cancel_1")
        self.emergency_stop.register_token(token)

        with patch.object(self.inputs, "release_held_inputs") as mock_release:
            # Rebind cleanup hook to patched method to observe call
            self.emergency_stop.register_cleanup_hook(mock_release)
            self.emergency_stop.engage("Independent kill switch test")
            mock_release.assert_called_once()

        self.assertTrue(self.emergency_stop.is_engaged)
        self.assertTrue(token.is_cancelled)
        self.assertFalse(self.screen.is_capturing)

        blocked = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="move_mouse",
            arguments={"x": 10, "y": 10},
            cancellation_token=token,
        )
        self.assertFalse(blocked.ok)
        self.assertIn("emergency stop", blocked.error.lower())

        with self.assertRaises(LifecycleError):
            self.emergency_stop.reset(confirmed_by_user=False)
        self.emergency_stop.reset(confirmed_by_user=True)

        # Individual action cancellation
        token2 = CancellationToken("task_cancel_2")
        token2.cancel("User cancelled")
        cancelled = self.executor.execute(
            mode=AssistantMode.POP,
            tool_name="move_mouse",
            arguments={"x": 10, "y": 10},
            cancellation_token=token2,
        )
        self.assertFalse(cancelled.ok)
        self.assertIn("cancelled", cancelled.error.lower())


class Phase4UIPopAndDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_pop_inline_card_dry_run_and_permission_dashboard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            allowed_dir = Path(tmp) / "workspace"
            allowed_dir.mkdir()
            (allowed_dir / "sample.txt").write_text("orbit content", encoding="utf-8")

            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
            )
            ctrl = OrbitDesktopApp(
                app=self.app,
                context=ctx,
                settings_store=SettingsStore(Path(tmp) / "settings.json"),
                hotkey_backend=_StubHotkeyBackend(),
                instance_name=f"orbit-p4-{uuid4().hex[:8]}",
                enable_tray=False,
            )
            try:
                ctrl.start(initial_mode="settings", show_on_start=True)

                # Configure allowed directory & authorized app in Permission Dashboard
                ctrl.settings_window.allowed_dir_edit.setText(str(allowed_dir))
                ctrl.settings_window.add_allowed_directory()
                self.assertIn(str(allowed_dir), ctx.policy.allowed_directories)

                ctrl.settings_window.auth_app_edit.setText("calc.exe")
                ctrl.settings_window.add_authorized_app()
                self.assertIn("calc.exe", ctx.policy.authorized_apps)

                # Pop Agent preview & Dry-Run mode
                ctrl.show_pop()
                idx = ctrl.pop_window.tool_combo.findData("read_file")
                self.assertGreaterEqual(idx, 0)
                ctrl.pop_window.tool_combo.setCurrentIndex(idx)
                ctrl.pop_window.tool_args_edit.setText(f'{{"path": "{str(allowed_dir / "sample.txt").replace(chr(92), "/")}"}}')
                ctrl.pop_window.preview_selected_tool()
                self.assertTrue(ctrl.pop_window.permission_card.isVisible())

                # Dry-run blocks actual execution even if Allow Once is clicked
                ctrl.pop_window.dry_run_cb.setChecked(True)
                ctrl.pop_window._allow_once_inline_card()  # noqa: SLF001
                ctrl.pop_window.wait_for_tool_idle(2000)
                QTest.qWait(80)
                self.assertIn("dry-run", ctrl.pop_window.current_action_label.text().lower())

                # Disable dry-run and execute approved read_file via inline Allow for Session
                ctrl.pop_window.dry_run_cb.setChecked(False)
                ctrl.pop_window.preview_selected_tool()
                ctrl.pop_window._allow_session_inline_card()  # noqa: SLF001
                ctrl.pop_window.wait_for_tool_idle(2000)
                QTest.qWait(80)
                self.assertIn("Completed: read_file", ctrl.pop_window.current_action_label.text())

                # Audit events persisted to SQLite & visible in Dashboard
                ctrl.settings_window.refresh_recent_actions()
                self.assertGreater(ctrl.settings_window.recent_actions_list.count(), 0)
                self.assertGreater(len(ctx.storage.list_audit_events()), 0)

                # Disable all agent capabilities & clear activity history
                ctrl.settings_window.disable_all_agent_capabilities()
                self.assertEqual(ctx.policy.get_level(Capability.FILES_READ), PermissionLevel.DENIED)
                ctrl.settings_window.clear_local_activity_history()
                self.assertEqual(ctx.storage.list_audit_events(), [])
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
