"""Secure credential storage using Windows Credential Manager (never plaintext files)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
from threading import Lock
from typing import Protocol


CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class CredentialStoreError(RuntimeError):
    """Raised when reading or writing a credential fails."""


class CredentialStore(Protocol):
    """Abstract interface for storing and retrieving API keys securely."""

    def set_secret(self, target: str, secret: str) -> None:
        """Persist a secret under target name."""

    def get_secret(self, target: str) -> str | None:
        """Retrieve a secret by target name or return None if absent."""

    def delete_secret(self, target: str) -> None:
        """Delete a secret if present."""

    def has_secret(self, target: str) -> bool:
        """Return True if a non-empty secret exists for target."""


def credential_target_for_provider(provider_id: str) -> str:
    """Return canonical Windows Credential Manager target key for an AI provider."""
    clean = provider_id.strip().lower()
    if not clean:
        raise ValueError("provider_id must not be empty.")
    return f"Orbit/ai/{clean}"


class InMemoryCredentialStore:
    """Ephemeral in-memory CredentialStore for isolated tests."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}
        self._lock = Lock()

    def set_secret(self, target: str, secret: str) -> None:
        clean = secret.strip()
        if not clean:
            raise CredentialStoreError("Secret must not be empty.")
        with self._lock:
            self._items[target] = clean

    def get_secret(self, target: str) -> str | None:
        with self._lock:
            return self._items.get(target)

    def delete_secret(self, target: str) -> None:
        with self._lock:
            self._items.pop(target, None)

    def has_secret(self, target: str) -> bool:
        return bool(self.get_secret(target))


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.wintypes.DWORD),
        ("Type", ctypes.wintypes.DWORD),
        ("TargetName", ctypes.wintypes.LPWSTR),
        ("Comment", ctypes.wintypes.LPWSTR),
        ("LastWritten", ctypes.wintypes.FILETIME),
        ("CredentialBlobSize", ctypes.wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", ctypes.wintypes.DWORD),
        ("AttributeCount", ctypes.wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.wintypes.LPWSTR),
        ("UserName", ctypes.wintypes.LPWSTR),
    ]


class WindowsCredentialManagerStore:
    """Native Windows Credential Manager adapter via advapi32.dll."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise CredentialStoreError("WindowsCredentialManagerStore requires Windows.")
        self._advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

        self._advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), ctypes.wintypes.DWORD]
        self._advapi32.CredWriteW.restype = ctypes.wintypes.BOOL

        self._advapi32.CredReadW.argtypes = [
            ctypes.wintypes.LPCWSTR,
            ctypes.wintypes.DWORD,
            ctypes.wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
        ]
        self._advapi32.CredReadW.restype = ctypes.wintypes.BOOL

        self._advapi32.CredDeleteW.argtypes = [
            ctypes.wintypes.LPCWSTR,
            ctypes.wintypes.DWORD,
            ctypes.wintypes.DWORD,
        ]
        self._advapi32.CredDeleteW.restype = ctypes.wintypes.BOOL

        self._advapi32.CredFree.argtypes = [ctypes.c_void_p]
        self._advapi32.CredFree.restype = None

    def set_secret(self, target: str, secret: str) -> None:
        clean = secret.strip()
        if not clean:
            raise CredentialStoreError("API key must not be empty.")
        blob = clean.encode("utf-16-le")
        blob_buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIALW()
        cred.Flags = 0
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = target
        cred.Comment = "Orbit AI Provider API Key"
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(blob_buf, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.AttributeCount = 0
        cred.Attributes = None
        cred.TargetAlias = None
        cred.UserName = "orbit-byok"

        ctypes.set_last_error(0)
        if not self._advapi32.CredWriteW(ctypes.byref(cred), 0):
            err = ctypes.get_last_error()
            raise CredentialStoreError(f"CredWriteW failed with Windows error {err}.")

    def get_secret(self, target: str) -> str | None:
        cred_ptr = ctypes.POINTER(_CREDENTIALW)()
        ctypes.set_last_error(0)
        ok = self._advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(cred_ptr))
        if not ok:
            err = ctypes.get_last_error()
            if err == ERROR_NOT_FOUND:
                return None
            raise CredentialStoreError(f"CredReadW failed with Windows error {err}.")
        try:
            cred = cred_ptr.contents
            size = int(cred.CredentialBlobSize)
            if size <= 0 or not cred.CredentialBlob:
                return None
            raw_bytes = ctypes.string_at(cred.CredentialBlob, size)
            try:
                return raw_bytes.decode("utf-16-le")
            except UnicodeDecodeError:
                return raw_bytes.decode("utf-8", errors="replace")
        finally:
            self._advapi32.CredFree(cred_ptr)

    def delete_secret(self, target: str) -> None:
        ctypes.set_last_error(0)
        ok = self._advapi32.CredDeleteW(target, CRED_TYPE_GENERIC, 0)
        if not ok:
            err = ctypes.get_last_error()
            if err != ERROR_NOT_FOUND:
                raise CredentialStoreError(f"CredDeleteW failed with Windows error {err}.")

    def has_secret(self, target: str) -> bool:
        return bool(self.get_secret(target))


def create_default_credential_store() -> CredentialStore:
    """Return Windows Credential Manager on Windows, falling back to in-memory elsewhere."""
    if sys.platform == "win32":
        return WindowsCredentialManagerStore()
    return InMemoryCredentialStore()
