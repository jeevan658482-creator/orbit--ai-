"""Bounded PyAutoGUI mouse and keyboard controls with emergency-stop input release."""

from __future__ import annotations

import ctypes
import sys
from typing import Sequence

import pyautogui

from app.core.contracts import CancellationToken
from app.core.lifecycle import EmergencyStopController
from app.security.boundaries import SecurityBoundaryError

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.02

_ALLOWED_MODIFIERS: frozenset[str] = frozenset({"ctrl", "alt", "shift", "win"})
_ALLOWED_SHORTCUT_KEYS: frozenset[str] = frozenset(
    {
        "enter",
        "return",
        "tab",
        "space",
        "backspace",
        "esc",
        "escape",
        "up",
        "down",
        "left",
        "right",
        "home",
        "end",
        "pageup",
        "pagedown",
        "a",
        "c",
        "v",
        "x",
        "z",
        "y",
        "s",
        "f",
        "n",
        "w",
        "t",
    }
    | {f"f{i}" for i in range(1, 13)}
)
_BLOCKED_SHORTCUTS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("ctrl", "alt", "delete"),
        ("ctrl", "alt", "del"),
        ("win", "l"),
        ("ctrl", "shift", "esc"),
        ("ctrl", "shift", "escape"),
    }
)


class InputController:
    """Executes bounded mouse and keyboard actions with emergency-stop release hooks."""

    def __init__(self, emergency_stop: EmergencyStopController) -> None:
        self._emergency_stop = emergency_stop

    def _check_not_stopped(self, token: CancellationToken | None = None) -> None:
        if self._emergency_stop.is_engaged:
            raise RuntimeError("Input blocked: Emergency Stop is engaged.")
        if token is not None and token.is_cancelled:
            raise RuntimeError("Input cancelled.")

    @staticmethod
    def _validate_coordinates(x: int, y: int) -> tuple[int, int]:
        width, height = pyautogui.size()
        xi, yi = int(x), int(y)
        if xi < 0 or yi < 0 or xi >= width or yi >= height:
            raise SecurityBoundaryError(
                f"Coordinates ({xi}, {yi}) are outside primary screen bounds ({width}x{height})."
            )
        return xi, yi

    def move_mouse(self, x: int, y: int, *, duration: float = 0.1) -> tuple[int, int]:
        self._check_not_stopped()
        xi, yi = self._validate_coordinates(x, y)
        pyautogui.moveTo(xi, yi, duration=max(0.0, min(1.0, float(duration))))
        return xi, yi

    def click_mouse(
        self,
        x: int | None = None,
        y: int | None = None,
        *,
        button: str = "left",
        clicks: int = 1,
    ) -> tuple[int, int]:
        self._check_not_stopped()
        if button not in {"left", "right", "middle"}:
            raise SecurityBoundaryError(f"Unsupported mouse button: '{button}'.")
        click_count = max(1, min(3, int(clicks)))
        if x is not None and y is not None:
            xi, yi = self._validate_coordinates(x, y)
            pyautogui.click(x=xi, y=yi, clicks=click_count, button=button)
            return xi, yi
        pos = pyautogui.position()
        pyautogui.click(clicks=click_count, button=button)
        return int(pos.x), int(pos.y)

    def scroll_mouse(self, clicks: int, *, x: int | None = None, y: int | None = None) -> int:
        self._check_not_stopped()
        bounded = max(-2000, min(2000, int(clicks)))
        if x is not None and y is not None:
            xi, yi = self._validate_coordinates(x, y)
            pyautogui.scroll(bounded, x=xi, y=yi)
        else:
            pyautogui.scroll(bounded)
        return bounded

    def type_text(
        self,
        text: str,
        *,
        cancellation_token: CancellationToken | None = None,
        max_chars: int = 500,
    ) -> int:
        self._check_not_stopped(cancellation_token)
        if len(text) > max_chars:
            raise SecurityBoundaryError(
                f"Text length {len(text)} exceeds maximum single-action limit ({max_chars})."
            )
        if "\x00" in text:
            raise SecurityBoundaryError("Null byte rejected in typed text.")
        # Chunk typing so cancellation or emergency stop interrupts promptly.
        written = 0
        for start in range(0, len(text), 25):
            self._check_not_stopped(cancellation_token)
            chunk = text[start : start + 25]
            pyautogui.write(chunk, interval=0.005)
            written += len(chunk)
        return written

    def press_shortcut(self, keys: Sequence[str]) -> list[str]:
        self._check_not_stopped()
        normalized = [str(k).strip().lower() for k in keys if str(k).strip()]
        if not normalized or len(normalized) > 4:
            raise SecurityBoundaryError("Shortcut must contain 1 to 4 valid keys.")
        if tuple(normalized) in _BLOCKED_SHORTCUTS:
            raise SecurityBoundaryError(f"Shortcut {'+'.join(normalized)} is blocked.")
        for key in normalized:
            if key not in _ALLOWED_MODIFIERS and key not in _ALLOWED_SHORTCUT_KEYS:
                raise SecurityBoundaryError(f"Key '{key}' is not allowlisted for automated shortcuts.")
        pyautogui.hotkey(*normalized)
        return normalized

    @staticmethod
    def release_held_inputs() -> None:
        """Best-effort release of common modifier keys and mouse buttons on Emergency Stop."""
        for key in ("ctrl", "alt", "shift", "win"):
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass
        for btn in ("left", "right", "middle"):
            try:
                pyautogui.mouseUp(button=btn)
            except Exception:
                pass
        if sys.platform == "win32":
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            KEYEVENTF_KEYUP = 0x0002
            for vk in (0x11, 0x12, 0x10, 0x5B):  # VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN
                try:
                    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
                except Exception:
                    pass
