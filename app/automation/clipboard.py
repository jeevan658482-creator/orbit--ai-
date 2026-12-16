"""Permission-controlled Windows clipboard access with untrusted tagging."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys

from app.security.boundaries import TrustSource, UntrustedContent


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class ClipboardError(RuntimeError):
    """Raised when reading or writing the Windows clipboard fails."""


class ClipboardController:
    """Safe Win32 clipboard reader/writer (fallback to in-memory on non-Windows)."""

    def __init__(self) -> None:
        self._fallback_text = ""

    def read_text(self) -> UntrustedContent:
        if sys.platform != "win32":
            return UntrustedContent(
                source=TrustSource.DOCUMENT,
                content=self._fallback_text,
                origin="clipboard",
            )
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        user32.GetClipboardData.restype = ctypes.c_void_p

        if not user32.OpenClipboard(None):
            raise ClipboardError("Could not open Windows clipboard.")
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return UntrustedContent(source=TrustSource.DOCUMENT, content="", origin="clipboard")
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return UntrustedContent(source=TrustSource.DOCUMENT, content="", origin="clipboard")
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return UntrustedContent(source=TrustSource.DOCUMENT, content="", origin="clipboard")
            try:
                text = ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
            return UntrustedContent(
                source=TrustSource.DOCUMENT,
                content=text,
                origin="clipboard",
            )
        finally:
            user32.CloseClipboard()

    def write_text(self, text: str) -> int:
        if sys.platform != "win32":
            self._fallback_text = text
            return len(text)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GlobalAlloc.argtypes = [ctypes.wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [ctypes.wintypes.UINT, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p

        encoded = (text + "\x00").encode("utf-16-le")
        if not user32.OpenClipboard(None):
            raise ClipboardError("Could not open Windows clipboard for writing.")
        try:
            user32.EmptyClipboard()
            h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
            if not h_mem:
                raise ClipboardError("GlobalAlloc failed for clipboard text.")
            ptr = kernel32.GlobalLock(h_mem)
            if not ptr:
                raise ClipboardError("GlobalLock failed for clipboard text.")
            try:
                ctypes.memmove(ptr, encoded, len(encoded))
            finally:
                kernel32.GlobalUnlock(h_mem)
            if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                raise ClipboardError("SetClipboardData failed.")
            return len(text)
        finally:
            user32.CloseClipboard()
