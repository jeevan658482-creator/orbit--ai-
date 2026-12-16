"""Windows application discovery, window switching, and UI Automation element reading."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from app.security.boundaries import (
    ProtectedAppGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)


@dataclass(frozen=True, slots=True)
class RunningAppInfo:
    """Metadata for a visible top-level Windows application window."""

    hwnd: int
    title: str
    pid: int
    process_name: str
    executable_path: str = ""


@dataclass(frozen=True, slots=True)
class InstalledAppInfo:
    """Discovered installed Windows application shortcut."""

    name: str
    target_path: str
    source: str = "start_menu"


@dataclass(frozen=True, slots=True)
class UIElementInfo:
    """Accessibility UI element read via Windows UI Automation."""

    control_type: str
    name: str
    automation_id: str
    is_enabled: bool


def _query_process_path(pid: int) -> tuple[str, str]:
    if sys.platform != "win32" or pid <= 0:
        return "", ""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return "", ""
    try:
        buf_size = ctypes.wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_size)):
            exe_path = buf.value
            return Path(exe_path).name, exe_path
    finally:
        kernel32.CloseHandle(handle)
    return "", ""


def list_running_applications(*, limit: int = 80) -> list[RunningAppInfo]:
    """Enumerate visible top-level windows using native Win32 APIs."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    results: list[RunningAppInfo] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if len(results) >= limit:
            return False
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        title = title_buf.value.strip()
        if not title:
            return True
        pid = ctypes.wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name, exe_path = _query_process_path(int(pid.value))
        results.append(
            RunningAppInfo(
                hwnd=int(hwnd),
                title=title,
                pid=int(pid.value),
                process_name=proc_name,
                executable_path=exe_path,
            )
        )
        return True

    user32.EnumWindows(EnumWindowsProc(_callback), 0)
    return results


def list_installed_applications(*, limit: int = 100) -> list[InstalledAppInfo]:
    """List installed applications from Windows Start Menu shortcuts (read-only)."""
    if sys.platform != "win32":
        return []
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    apps: list[InstalledAppInfo] = []
    seen: set[str] = set()
    for root in roots:
        if not root.exists():
            continue
        try:
            for item in root.rglob("*.lnk"):
                if len(apps) >= limit:
                    return apps
                name = item.stem.strip()
                key = name.lower()
                if not name or key in seen or "uninstall" in key:
                    continue
                seen.add(key)
                apps.append(InstalledAppInfo(name=name, target_path=str(item), source="start_menu"))
        except OSError:
            continue
    return apps


def get_active_window() -> RunningAppInfo | None:
    """Return metadata for the currently focused foreground window."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    hwnd = int(user32.GetForegroundWindow())
    if not hwnd:
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    title = ""
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
    pid = ctypes.wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc_name, exe_path = _query_process_path(int(pid.value))
    return RunningAppInfo(
        hwnd=hwnd,
        title=title,
        pid=int(pid.value),
        process_name=proc_name,
        executable_path=exe_path,
    )


def open_application(
    app_target: str,
    *,
    authorized_apps: Sequence[str],
    extra_protected_apps: Sequence[str] = (),
) -> tuple[int, str]:
    """Launch an authorized non-protected Windows application without shell execution."""
    clean = ProtectedAppGuard.validate_app_target(
        app_target,
        authorized_apps=authorized_apps,
        extra_protected_apps=extra_protected_apps,
    )
    resolved = shutil.which(clean)
    if resolved is None:
        candidate = Path(clean)
        if candidate.is_file():
            resolved = str(candidate.resolve())
        else:
            raise FileNotFoundError(f"Authorized application '{clean}' was not found on PATH.")

    # Double-check resolved executable filename against ProtectedAppGuard.
    ProtectedAppGuard.validate_app_target(
        resolved,
        authorized_apps=authorized_apps,
        extra_protected_apps=extra_protected_apps,
    )
    proc = subprocess.Popen([resolved], shell=False)  # noqa: S603 - explicit validated executable, shell=False
    return int(proc.pid), resolved


def switch_to_window(
    title_query: str,
    *,
    extra_protected_apps: Sequence[str] = (),
) -> RunningAppInfo:
    """Switch focus to a visible non-protected window matching title_query (UIA preferred)."""
    query = title_query.strip().lower()
    if not query:
        raise ValueError("Window title query must not be empty.")

    matches = [w for w in list_running_applications() if query in w.title.lower()]
    if not matches:
        raise LookupError(f"No visible window matching '{title_query}' found.")

    target = matches[0]
    if target.process_name:
        ProtectedAppGuard.validate_app_target(
            target.process_name,
            authorized_apps=None,
            extra_protected_apps=extra_protected_apps,
        )

    try:
        from pywinauto import Application

        app = Application(backend="uia").connect(handle=target.hwnd)
        win = app.top_window()
        win.set_focus()
    except Exception:
        if sys.platform == "win32":
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            SW_RESTORE = 9
            user32.ShowWindow(target.hwnd, SW_RESTORE)
            user32.SetForegroundWindow(target.hwnd)
    return target


def read_accessible_elements(
    title_query: str | None = None,
    *,
    max_elements: int = 50,
    extra_protected_apps: Sequence[str] = (),
) -> tuple[RunningAppInfo, list[UIElementInfo], UntrustedContent]:
    """Read accessible UI elements via Windows UI Automation (pywinauto uia backend)."""
    if title_query and title_query.strip():
        matches = [
            w for w in list_running_applications() if title_query.strip().lower() in w.title.lower()
        ]
        if not matches:
            raise LookupError(f"No visible window matching '{title_query}' found.")
        win_info = matches[0]
    else:
        active = get_active_window()
        if active is None:
            raise LookupError("No active foreground window found.")
        win_info = active

    if win_info.process_name:
        ProtectedAppGuard.validate_app_target(
            win_info.process_name,
            authorized_apps=None,
            extra_protected_apps=extra_protected_apps,
        )

    from pywinauto import Application

    app = Application(backend="uia").connect(handle=win_info.hwnd)
    top = app.top_window()
    elements: list[UIElementInfo] = []
    descendants = top.descendants()
    for ctrl in descendants[: max(1, min(120, int(max_elements)))]:
        info = ctrl.element_info
        elements.append(
            UIElementInfo(
                control_type=str(getattr(info, "control_type", "") or ""),
                name=str(getattr(info, "name", "") or "")[:160],
                automation_id=str(getattr(info, "automation_id", "") or "")[:120],
                is_enabled=bool(ctrl.is_enabled()),
            )
        )

    summary = "\n".join(
        f"[{el.control_type}] {el.name} (id={el.automation_id})"
        for el in elements
        if el.name or el.automation_id
    )
    untrusted = UntrustedContent(
        source=TrustSource.DOCUMENT,
        content=summary,
        origin=f"uia:{win_info.process_name or win_info.title}",
    )
    return win_info, elements, untrusted
