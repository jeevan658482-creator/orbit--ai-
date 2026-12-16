"""Controlled file and directory operations with allowlists and Recycle Bin support."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from send2trash import send2trash

from app.permissions.manager import PermissionPolicy
from app.security.boundaries import (
    ProtectedPathGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)


@dataclass(frozen=True, slots=True)
class FileEntryInfo:
    """Safe file or directory listing entry."""

    name: str
    path: str
    is_dir: bool
    size_bytes: int


class ControlledFileManager:
    """Enforces canonical directory allowlists, protected paths, and Recycle Bin deletion."""

    SUPPORTED_TEXT_EXTENSIONS: frozenset[str] = frozenset(
        {
            ".txt",
            ".md",
            ".json",
            ".yaml",
            ".yml",
            ".toml",
            ".csv",
            ".log",
            ".py",
            ".js",
            ".ts",
            ".html",
            ".css",
            ".xml",
            ".ini",
        }
    )

    def __init__(self, policy: PermissionPolicy) -> None:
        self._policy = policy

    def _resolve_allowed(self, raw_path: str) -> Path:
        return ProtectedPathGuard.validate_allowed_path(
            raw_path,
            allowed_directories=self._policy.allowed_directories,
            extra_protected_folders=self._policy.protected_folders,
        )

    def list_directory(self, directory: str, *, limit: int = 200) -> list[FileEntryInfo]:
        root = self._resolve_allowed(directory)
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"Directory not found: {root}")
        entries: list[FileEntryInfo] = []
        for child in sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if len(entries) >= limit:
                break
            try:
                ProtectedPathGuard.validate_path(
                    str(child),
                    extra_protected_folders=self._policy.protected_folders,
                )
            except SecurityBoundaryError:
                continue
            size = child.stat().st_size if child.is_file() else 0
            entries.append(
                FileEntryInfo(
                    name=child.name,
                    path=str(child),
                    is_dir=child.is_dir(),
                    size_bytes=int(size),
                )
            )
        return entries

    def search_files(
        self,
        directory: str,
        pattern: str = "*",
        *,
        max_results: int = 100,
    ) -> list[FileEntryInfo]:
        root = self._resolve_allowed(directory)
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"Directory not found: {root}")
        clean_pattern = pattern.strip() or "*"
        matches: list[FileEntryInfo] = []
        for candidate in root.rglob(clean_pattern):
            if len(matches) >= max_results:
                break
            try:
                resolved = self._resolve_allowed(str(candidate))
            except SecurityBoundaryError:
                continue
            size = resolved.stat().st_size if resolved.is_file() else 0
            matches.append(
                FileEntryInfo(
                    name=resolved.name,
                    path=str(resolved),
                    is_dir=resolved.is_dir(),
                    size_bytes=int(size),
                )
            )
        return matches

    def read_file(self, file_path: str, *, max_bytes: int = 262144) -> UntrustedContent:
        resolved = self._resolve_allowed(file_path)
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"File not found: {resolved}")
        suffix = resolved.suffix.lower()
        if suffix and suffix not in self.SUPPORTED_TEXT_EXTENSIONS:
            raise SecurityBoundaryError(
                f"File extension '{suffix}' is not in supported text formats."
            )
        data = resolved.read_bytes()[: max(1, int(max_bytes))]
        text = data.decode("utf-8", errors="replace")
        return UntrustedContent(
            source=TrustSource.DOCUMENT,
            content=text,
            origin=str(resolved),
        )

    def create_entry(
        self,
        target_path: str,
        *,
        is_dir: bool = False,
        content: str = "",
        overwrite: bool = False,
    ) -> str:
        resolved = self._resolve_allowed(target_path)
        if is_dir:
            resolved.mkdir(parents=True, exist_ok=True)
            return str(resolved)
        if resolved.exists() and not overwrite:
            raise FileExistsError(
                f"File '{resolved}' already exists; explicit overwrite confirmation is required."
            )
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")
        return str(resolved)

    def edit_file(self, file_path: str, *, content: str) -> str:
        resolved = self._resolve_allowed(file_path)
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"File to edit does not exist: {resolved}")
        resolved.write_text(content, encoding="utf-8")
        return str(resolved)

    def rename_or_move(self, source_path: str, dest_path: str, *, overwrite: bool = False) -> str:
        src = self._resolve_allowed(source_path)
        dst = self._resolve_allowed(dest_path)
        if not src.exists():
            raise FileNotFoundError(f"Source path not found: {src}")
        if dst.exists() and not overwrite:
            raise FileExistsError(
                f"Destination '{dst}' already exists; explicit overwrite confirmation is required."
            )
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return str(dst)

    def delete_to_recycle_bin(self, target_path: str) -> str:
        resolved = self._resolve_allowed(target_path)
        if not resolved.exists():
            raise FileNotFoundError(f"Path not found for deletion: {resolved}")
        send2trash(str(resolved))
        return str(resolved)
