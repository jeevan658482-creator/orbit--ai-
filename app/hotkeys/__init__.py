"""Global shortcut parsing, conflict detection, and Windows hotkey registration."""

from app.hotkeys.win32_hotkeys import (
    ERROR_HOTKEY_ALREADY_REGISTERED,
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    WM_HOTKEY,
    GlobalHotkeyManager,
    HotkeyBackend,
    HotkeyBinding,
    HotkeyRegistrationResult,
    ParsedShortcut,
    ShortcutParseError,
    Win32HotkeyBackend,
    parse_shortcut,
)

__all__ = [
    "ERROR_HOTKEY_ALREADY_REGISTERED",
    "GlobalHotkeyManager",
    "HotkeyBackend",
    "HotkeyBinding",
    "HotkeyRegistrationResult",
    "MOD_ALT",
    "MOD_CONTROL",
    "MOD_NOREPEAT",
    "MOD_SHIFT",
    "MOD_WIN",
    "ParsedShortcut",
    "ShortcutParseError",
    "WM_HOTKEY",
    "Win32HotkeyBackend",
    "parse_shortcut",
]
