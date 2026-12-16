"""Orbit Extensions (modular manifest-driven plugins with isolation and permission review)."""

from __future__ import annotations

from app.plugins.manager import (
    InstalledPlugin,
    PluginManager,
    PluginManifest,
    PluginToolDeclaration,
    is_version_compatible,
)

__all__ = [
    "InstalledPlugin",
    "PluginManager",
    "PluginManifest",
    "PluginToolDeclaration",
    "is_version_compatible",
]
