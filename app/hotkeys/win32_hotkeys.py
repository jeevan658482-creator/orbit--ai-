"""Windows global shortcut parsing, conflict detection, and native registration."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass, field
from typing import Callable, Protocol

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_MODIFIER_MAP: dict[str, tuple[int, str]] = {
    "ctrl": (MOD_CONTROL, "Ctrl"),
    "control": (MOD_CONTROL, "Ctrl"),
    "alt": (MOD_ALT, "Alt"),
    "shift": (MOD_SHIFT, "Shift"),
    "win": (MOD_WIN, "Win"),
    "meta": (MOD_WIN, "Win"),
    "super": (MOD_WIN, "Win"),
}

_SPECIAL_KEYS: dict[str, tuple[int, str]] = {
    "space": (0x20, "Space"),
    "tab": (0x09, "Tab"),
    "enter": (0x0D, "Enter"),
    "return": (0x0D, "Enter"),
    "backspace": (0x08, "Backspace"),
    "back": (0x08, "Backspace"),
    "esc": (0x1B, "Esc"),
    "escape": (0x1B, "Esc"),
    "delete": (0x2E, "Delete"),
    "del": (0x2E, "Delete"),
    "insert": (0x2D, "Insert"),
    "ins": (0x2D, "Insert"),
    "home": (0x24, "Home"),
    "end": (0x23, "End"),
    "pageup": (0x21, "PageUp"),
    "pgup": (0x21, "PageUp"),
    "pagedown": (0x22, "PageDown"),
    "pgdn": (0x22, "PageDown"),
    "left": (0x25, "Left"),
    "up": (0x26, "Up"),
    "right": (0x27, "Right"),
    "down": (0x28, "Down"),
    "slash": (0xBF, "/"),
    "/": (0xBF, "/"),
    "comma": (0xBC, ","),
    ",": (0xBC, ","),
    "period": (0xBE, "."),
    ".": (0xBE, "."),
    "semicolon": (0xBA, ";"),
    ";": (0xBA, ";"),
}
for _fn in range(1, 13):
    _SPECIAL_KEYS[f"f{_fn}"] = (0x6F + _fn, f"F{_fn}")

# Windows OS-reserved shortcuts that should be flagged as reserved even if unregistered.
_WINDOWS_RESERVED_CANONICAL: frozenset[str] = frozenset(
    {
        "Ctrl+Alt+Delete",
        "Win+L",
        "Win+D",
        "Win+Tab",
        "Alt+Tab",
        "Alt+F4",
        "Ctrl+Shift+Esc",
    }
)


class ShortcutParseError(ValueError):
    """Raised when a keyboard shortcut string is empty, malformed, or unsupported."""


@dataclass(frozen=True, slots=True)
class ParsedShortcut:
    """Normalized Windows global shortcut definition."""

    canonical: str
    modifiers: int
    vk_code: int


@dataclass(frozen=True, slots=True)
class HotkeyRegistrationResult:
    """Outcome of registering or probing a global shortcut."""

    action_id: str
    shortcut: str
    registered: bool
    conflict: bool = False
    error_message: str = ""


@dataclass(slots=True)
class HotkeyBinding:
    """Registered global hotkey entry."""

    hotkey_id: int
    action_id: str
    parsed: ParsedShortcut
    callback: Callable[[], None]


def parse_shortcut(shortcut: str) -> ParsedShortcut:
    """Parse a human-readable shortcut such as 'Alt+Shift+Space' into Win32 codes."""
    raw = shortcut.strip()
    if not raw:
        raise ShortcutParseError("Shortcut cannot be empty.")

    parts = [part.strip() for part in raw.split("+") if part.strip()]
    if len(parts) < 2:
        raise ShortcutParseError(
            "Global shortcuts require at least one modifier (Ctrl, Alt, Shift, Win) and a key."
        )

    modifiers = 0
    mod_names: list[str] = []
    key_token: str | None = None

    for part in parts:
        lowered = part.lower()
        if lowered in _MODIFIER_MAP:
            flag, label = _MODIFIER_MAP[lowered]
            if not (modifiers & flag):
                modifiers |= flag
                mod_names.append(label)
        else:
            if key_token is not None:
                raise ShortcutParseError(f"Multiple primary keys in shortcut '{shortcut}'.")
            key_token = part

    if modifiers == 0 or key_token is None:
        raise ShortcutParseError(f"Invalid shortcut '{shortcut}'.")

    key_lower = key_token.lower()
    if key_lower in _SPECIAL_KEYS:
        vk_code, key_label = _SPECIAL_KEYS[key_lower]
    elif len(key_token) == 1 and key_token.isalnum():
        upper = key_token.upper()
        vk_code = ord(upper)
        key_label = upper
    else:
        raise ShortcutParseError(f"Unsupported key '{key_token}' in shortcut '{shortcut}'.")

    order = {"Ctrl": 0, "Alt": 1, "Shift": 2, "Win": 3}
    sorted_mods = sorted(mod_names, key=lambda name: order.get(name, 99))
    canonical = "+".join([*sorted_mods, key_label])
    return ParsedShortcut(canonical=canonical, modifiers=modifiers | MOD_NOREPEAT, vk_code=vk_code)


class HotkeyBackend(Protocol):
    """Low-level OS hotkey registration adapter."""

    def register(self, hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> tuple[bool, int]:
        """Register hotkey and return (success, error_code)."""

    def unregister(self, hwnd: int, hotkey_id: int) -> None:
        """Unregister hotkey if present."""


class Win32HotkeyBackend:
    """Windows user32 RegisterHotKey / UnregisterHotKey adapter."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            self._user32 = None
        else:
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)

    def register(self, hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> tuple[bool, int]:
        if self._user32 is None:
            return False, 0
        ctypes.set_last_error(0)
        ok = bool(self._user32.RegisterHotKey(hwnd, hotkey_id, modifiers, vk_code))
        err = 0 if ok else int(ctypes.get_last_error())
        return ok, err

    def unregister(self, hwnd: int, hotkey_id: int) -> None:
        if self._user32 is None:
            return
        self._user32.UnregisterHotKey(hwnd, hotkey_id)


class GlobalHotkeyManager:
    """Manages customizable global shortcuts and detects Windows & internal conflicts."""

    def __init__(self, backend: HotkeyBackend | None = None, hwnd: int = 0) -> None:
        self._backend: HotkeyBackend = backend or Win32HotkeyBackend()
        self._hwnd = hwnd
        self._next_id = 100
        self._bindings_by_id: dict[int, HotkeyBinding] = {}
        self._bindings_by_action: dict[str, HotkeyBinding] = {}

    @property
    def bindings(self) -> dict[str, HotkeyBinding]:
        return dict(self._bindings_by_action)

    def check_conflict(
        self,
        shortcut: str,
        *,
        ignore_action_id: str | None = None,
    ) -> tuple[bool, str]:
        """Check whether shortcut conflicts with Orbit actions, Windows reserved keys, or other apps."""
        try:
            parsed = parse_shortcut(shortcut)
        except ShortcutParseError as exc:
            return True, str(exc)

        if parsed.canonical in _WINDOWS_RESERVED_CANONICAL:
            return True, f"'{parsed.canonical}' is reserved by Windows."

        for action_id, existing in self._bindings_by_action.items():
            if action_id == ignore_action_id:
                continue
            if existing.parsed.canonical == parsed.canonical:
                return True, f"'{parsed.canonical}' is already assigned to '{action_id}'."

        # If this action already holds the exact same shortcut, it's not a conflict with itself.
        if ignore_action_id and ignore_action_id in self._bindings_by_action:
            if self._bindings_by_action[ignore_action_id].parsed.canonical == parsed.canonical:
                return False, ""

        probe_id = 9999
        ok, err = self._backend.register(self._hwnd, probe_id, parsed.modifiers, parsed.vk_code)
        if ok:
            self._backend.unregister(self._hwnd, probe_id)
            return False, ""
        if err == ERROR_HOTKEY_ALREADY_REGISTERED:
            return True, f"'{parsed.canonical}' is already claimed by another Windows application."
        return True, f"Windows could not register '{parsed.canonical}' (error code {err})."

    def register_action(
        self,
        action_id: str,
        shortcut: str,
        callback: Callable[[], None],
    ) -> HotkeyRegistrationResult:
        """Register or replace an action's global shortcut."""
        self.unregister_action(action_id)

        try:
            parsed = parse_shortcut(shortcut)
        except ShortcutParseError as exc:
            return HotkeyRegistrationResult(
                action_id=action_id,
                shortcut=shortcut,
                registered=False,
                conflict=True,
                error_message=str(exc),
            )

        if parsed.canonical in _WINDOWS_RESERVED_CANONICAL:
            return HotkeyRegistrationResult(
                action_id=action_id,
                shortcut=parsed.canonical,
                registered=False,
                conflict=True,
                error_message=f"'{parsed.canonical}' is reserved by Windows.",
            )

        for other_id, existing in self._bindings_by_action.items():
            if existing.parsed.canonical == parsed.canonical:
                return HotkeyRegistrationResult(
                    action_id=action_id,
                    shortcut=parsed.canonical,
                    registered=False,
                    conflict=True,
                    error_message=f"'{parsed.canonical}' conflicts with '{other_id}'.",
                )

        hotkey_id = self._next_id
        self._next_id += 1
        ok, err = self._backend.register(self._hwnd, hotkey_id, parsed.modifiers, parsed.vk_code)
        if not ok:
            conflict = err == ERROR_HOTKEY_ALREADY_REGISTERED
            msg = (
                f"'{parsed.canonical}' is already registered by another application."
                if conflict
                else f"Failed to register '{parsed.canonical}' (Win32 error {err})."
            )
            return HotkeyRegistrationResult(
                action_id=action_id,
                shortcut=parsed.canonical,
                registered=False,
                conflict=conflict,
                error_message=msg,
            )

        binding = HotkeyBinding(
            hotkey_id=hotkey_id,
            action_id=action_id,
            parsed=parsed,
            callback=callback,
        )
        self._bindings_by_id[hotkey_id] = binding
        self._bindings_by_action[action_id] = binding
        return HotkeyRegistrationResult(
            action_id=action_id,
            shortcut=parsed.canonical,
            registered=True,
        )

    def unregister_action(self, action_id: str) -> None:
        binding = self._bindings_by_action.pop(action_id, None)
        if binding is None:
            return
        self._bindings_by_id.pop(binding.hotkey_id, None)
        self._backend.unregister(self._hwnd, binding.hotkey_id)

    def unregister_all(self) -> None:
        for action_id in list(self._bindings_by_action.keys()):
            self.unregister_action(action_id)

    def handle_hotkey_id(self, hotkey_id: int) -> bool:
        """Dispatch a WM_HOTKEY wParam ID to its registered callback."""
        binding = self._bindings_by_id.get(hotkey_id)
        if binding is None:
            return False
        binding.callback()
        return True
