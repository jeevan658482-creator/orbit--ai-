"""Tests for shortcut parsing, conflict detection, Win32 hotkeys, and settings persistence."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from app.core.contracts import Capability
from app.hotkeys.win32_hotkeys import (
    ERROR_HOTKEY_ALREADY_REGISTERED,
    MOD_ALT,
    MOD_NOREPEAT,
    MOD_SHIFT,
    GlobalHotkeyManager,
    ShortcutParseError,
    Win32HotkeyBackend,
    parse_shortcut,
)
from app.permissions.models import PermissionLevel
from app.settings.models import OrbitSettings, ThemeMode
from app.settings.store import SettingsStore


class FakeHotkeyBackend:
    """Deterministic fake OS hotkey backend for testing conflicts and dispatch."""

    def __init__(self, claimed_keys: set[tuple[int, int]] | None = None) -> None:
        self.claimed: set[tuple[int, int]] = set(claimed_keys or set())
        self.registered: dict[int, tuple[int, int]] = {}

    def register(self, hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> tuple[bool, int]:
        combo = (modifiers, vk_code)
        if combo in self.claimed or combo in self.registered.values():
            return False, ERROR_HOTKEY_ALREADY_REGISTERED
        self.registered[hotkey_id] = combo
        return True, 0

    def unregister(self, hwnd: int, hotkey_id: int) -> None:
        self.registered.pop(hotkey_id, None)


class HotkeysAndSettingsTests(unittest.TestCase):
    def test_parse_shortcuts_canonical(self) -> None:
        chat = parse_shortcut("alt + space")
        self.assertEqual(chat.canonical, "Alt+Space")
        self.assertEqual(chat.modifiers, MOD_ALT | MOD_NOREPEAT)
        self.assertEqual(chat.vk_code, 0x20)

        pop = parse_shortcut("Shift+Alt+Space")
        self.assertEqual(pop.canonical, "Alt+Shift+Space")
        self.assertEqual(pop.modifiers, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT)
        self.assertEqual(pop.vk_code, 0x20)

        with self.assertRaises(ShortcutParseError):
            parse_shortcut("Space")

    def test_hotkey_registration_dispatch_and_conflicts(self) -> None:
        backend = FakeHotkeyBackend(claimed_keys={(MOD_ALT | MOD_NOREPEAT, ord("K"))})
        manager = GlobalHotkeyManager(backend=backend)
        triggered: list[str] = []

        r_chat = manager.register_action("orbit_chat", "Alt+Space", lambda: triggered.append("chat"))
        r_pop = manager.register_action("pop_agent", "Alt+Shift+Space", lambda: triggered.append("pop"))
        self.assertTrue(r_chat.registered)
        self.assertTrue(r_pop.registered)

        # Dispatch both
        chat_id = manager.bindings["orbit_chat"].hotkey_id
        pop_id = manager.bindings["pop_agent"].hotkey_id
        self.assertTrue(manager.handle_hotkey_id(chat_id))
        self.assertTrue(manager.handle_hotkey_id(pop_id))
        self.assertEqual(triggered, ["chat", "pop"])

        # Duplicate conflict inside Orbit
        dup_conflict, dup_msg = manager.check_conflict("Alt+Space", ignore_action_id="pop_agent")
        self.assertTrue(dup_conflict)
        self.assertIn("orbit_chat", dup_msg)

        # OS conflict (claimed by another application)
        os_conflict, os_msg = manager.check_conflict("Alt+K")
        self.assertTrue(os_conflict)
        self.assertIn("another Windows application", os_msg)

        # Windows reserved shortcut
        win_conflict, _ = manager.check_conflict("Win+L")
        self.assertTrue(win_conflict)

        manager.unregister_all()
        self.assertEqual(len(backend.registered), 0)

    @unittest.skipUnless(sys.platform == "win32", "Win32 hotkey registration runs on Windows only.")
    def test_live_win32_hotkey_probe_for_orbit_defaults(self) -> None:
        manager = GlobalHotkeyManager(backend=Win32HotkeyBackend())
        try:
            r1 = manager.register_action("orbit_chat", "Alt+Space", lambda: None)
            r2 = manager.register_action("pop_agent", "Alt+Shift+Space", lambda: None)
            # On Windows, registration either succeeds or reports a clean conflict if another tool holds it.
            self.assertIsInstance(r1.registered, bool)
            self.assertIsInstance(r2.registered, bool)
            if not r1.registered:
                self.assertTrue(r1.error_message)
            if not r2.registered:
                self.assertTrue(r2.error_message)
        finally:
            manager.unregister_all()

    def test_settings_store_roundtrip_and_default_deny(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            store = SettingsStore(path=path)

            defaults = store.load()
            self.assertEqual(defaults.theme, ThemeMode.DARK)
            self.assertEqual(defaults.chat_shortcut, "Alt+Space")
            self.assertEqual(defaults.pop_shortcut, "Alt+Shift+Space")
            for cap in Capability:
                self.assertEqual(defaults.capability_levels[cap.value], PermissionLevel.DENIED.value)

            defaults.theme = ThemeMode.LIGHT
            defaults.show_floating_dot = False
            defaults.chat_shortcut = "Ctrl+Alt+O"
            store.save(defaults)

            reloaded = store.load()
            self.assertEqual(reloaded.theme, ThemeMode.LIGHT)
            self.assertFalse(reloaded.show_floating_dot)
            self.assertEqual(reloaded.chat_shortcut, "Ctrl+Alt+O")
            self.assertFalse(reloaded.telemetry_enabled)


if __name__ == "__main__":
    unittest.main()
