"""Persistent local settings storage under LocalAppData without secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.settings.models import OrbitSettings


def default_settings_path() -> Path:
    """Return the per-user LocalAppData settings path on Windows."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Orbit" / "settings.json"
    return Path.home() / ".orbit" / "settings.json"


class SettingsStore:
    """Loads and saves OrbitSettings safely to local JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_settings_path()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> OrbitSettings:
        if not self._path.exists():
            return OrbitSettings()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return OrbitSettings()
        if not isinstance(raw, dict):
            return OrbitSettings()
        return OrbitSettings.from_dict(raw)

    def save(self, settings: OrbitSettings) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(settings.to_dict(), indent=2, ensure_ascii=True)
        self._path.write_text(payload + "\n", encoding="utf-8")
