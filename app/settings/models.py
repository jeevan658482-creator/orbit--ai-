"""Typed settings schema for Orbit and Pop without storing secrets."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.core.contracts import Capability
from app.models.contracts import ProviderId
from app.models.providers import PROVIDER_METADATA_LIST
from app.permissions.models import AutonomyLevel, PermissionLevel


class ThemeMode(str, Enum):
    """Supported desktop UI themes."""

    DARK = "dark"
    LIGHT = "light"


DEFAULT_CHAT_SHORTCUT = "Alt+Space"
DEFAULT_POP_SHORTCUT = "Alt+Shift+Space"
DEFAULT_EMERGENCY_STOP_SHORTCUT = "Ctrl+Alt+Esc"


def default_authorized_apps() -> list[str]:
    """Return safe, non-privileged default Windows demo applications."""
    return ["notepad.exe", "calc.exe"]


def default_capability_settings() -> dict[str, str]:
    """Return all sensitive capabilities defaulted to denied."""
    return {cap.value: PermissionLevel.DENIED.value for cap in Capability}


def default_provider_endpoints() -> dict[str, str]:
    """Return official default endpoints per AI provider."""
    return {meta.provider_id.value: meta.default_endpoint for meta in PROVIDER_METADATA_LIST}


def _normalize_provider_id(raw: str) -> str:
    cleaned = raw.strip().lower()
    valid = {pid.value for pid in ProviderId}
    if cleaned in valid:
        return cleaned
    if "ollama" in cleaned:
        return ProviderId.OLLAMA.value
    if "openai-compatible" in cleaned or "custom" in cleaned:
        return ProviderId.CUSTOM_OPENAI.value
    if "gemini" in cleaned:
        return ProviderId.GEMINI.value
    if "anthropic" in cleaned or "claude" in cleaned:
        return ProviderId.ANTHROPIC.value
    if "groq" in cleaned:
        return ProviderId.GROQ.value
    if "openrouter" in cleaned:
        return ProviderId.OPENROUTER.value
    if "openai" in cleaned:
        return ProviderId.OPENAI.value
    return ProviderId.LM_STUDIO.value


@dataclass(slots=True)
class OrbitSettings:
    """User preferences persisted locally without secrets or credentials."""

    # Appearance
    theme: ThemeMode = ThemeMode.DARK
    always_on_top: bool = True
    show_floating_dot: bool = True
    animations_enabled: bool = True

    # Keyboard shortcuts
    chat_shortcut: str = DEFAULT_CHAT_SHORTCUT
    pop_shortcut: str = DEFAULT_POP_SHORTCUT
    emergency_stop_shortcut: str = DEFAULT_EMERGENCY_STOP_SHORTCUT

    # AI providers (Phase 3; BYOK secrets stored in Windows Credential Manager)
    selected_provider: str = ProviderId.LM_STUDIO.value
    selected_model: str = ""
    provider_endpoints: dict[str, str] = field(default_factory=default_provider_endpoints)
    temperature: float = 0.7
    max_tokens: int = 1024
    request_timeout_seconds: int = 60
    offline_mode: bool = False

    # Permissions & Security Boundaries
    autonomy_level: str = AutonomyLevel.ASSISTED.value
    capability_levels: dict[str, str] = field(default_factory=default_capability_settings)
    authorized_apps: list[str] = field(default_factory=default_authorized_apps)
    allowed_directories: list[str] = field(default_factory=list)
    protected_folders: list[str] = field(default_factory=list)
    session_ttl_seconds: int = 1800

    # Integrations & Startup (Windows startup opt-in handled carefully in later phase)
    start_on_windows_login: bool = False
    disabled_connectors: list[str] = field(default_factory=list)

    # Voice, Speech & Camera (Phase 6; all sensor permissions denied by default)
    mic_device_id: str = ""
    stt_mode: str = "local_whisper_http"
    stt_endpoint: str = "http://127.0.0.1:8000/v1/audio/transcriptions"
    stt_local_model_path: str = ""
    tts_voice: str = ""
    tts_rate: float = 0.0
    tts_volume: float = 0.85
    tts_auto_speak: bool = False
    camera_device_id: str = ""

    # Memory & Search (Phase 7)
    memory_enabled: bool = False
    memory_allow_cloud: bool = False
    memory_context_limit: int = 5
    history_retention_days: int = 30
    embedding_enabled: bool = False
    embedding_endpoint: str = "http://127.0.0.1:1234/v1/embeddings"
    embedding_model: str = ""
    search_include_remote: bool = False
    active_agent_profile: str = "general"

    # Privacy
    telemetry_enabled: bool = False
    audit_logging_enabled: bool = True
    camera_indicator_required: bool = True
    mic_indicator_required: bool = True

    @property
    def local_endpoint(self) -> str:
        return self.endpoint_for_provider(self.selected_provider)

    @local_endpoint.setter
    def local_endpoint(self, value: str) -> None:
        self.set_endpoint_for_provider(self.selected_provider, value)

    def endpoint_for_provider(self, provider_id: str) -> str:
        defaults = default_provider_endpoints()
        pid = _normalize_provider_id(provider_id)
        return self.provider_endpoints.get(pid, defaults.get(pid, "http://127.0.0.1:1234/v1"))

    def set_endpoint_for_provider(self, provider_id: str, endpoint: str) -> None:
        pid = _normalize_provider_id(provider_id)
        clean = endpoint.strip()
        if clean:
            self.provider_endpoints[pid] = clean

    def to_dict(self) -> dict[str, object]:
        return {
            "theme": self.theme.value,
            "always_on_top": self.always_on_top,
            "show_floating_dot": self.show_floating_dot,
            "animations_enabled": self.animations_enabled,
            "chat_shortcut": self.chat_shortcut,
            "pop_shortcut": self.pop_shortcut,
            "emergency_stop_shortcut": self.emergency_stop_shortcut,
            "selected_provider": self.selected_provider,
            "selected_model": self.selected_model,
            "provider_endpoints": dict(self.provider_endpoints),
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "request_timeout_seconds": self.request_timeout_seconds,
            "offline_mode": self.offline_mode,
            "autonomy_level": self.autonomy_level,
            "capability_levels": dict(self.capability_levels),
            "authorized_apps": list(self.authorized_apps),
            "allowed_directories": list(self.allowed_directories),
            "protected_folders": list(self.protected_folders),
            "session_ttl_seconds": self.session_ttl_seconds,
            "start_on_windows_login": self.start_on_windows_login,
            "disabled_connectors": list(self.disabled_connectors),
            "mic_device_id": self.mic_device_id,
            "stt_mode": self.stt_mode,
            "stt_endpoint": self.stt_endpoint,
            "stt_local_model_path": self.stt_local_model_path,
            "tts_voice": self.tts_voice,
            "tts_rate": self.tts_rate,
            "tts_volume": self.tts_volume,
            "tts_auto_speak": self.tts_auto_speak,
            "camera_device_id": self.camera_device_id,
            "memory_enabled": self.memory_enabled,
            "memory_allow_cloud": self.memory_allow_cloud,
            "memory_context_limit": self.memory_context_limit,
            "history_retention_days": self.history_retention_days,
            "embedding_enabled": self.embedding_enabled,
            "embedding_endpoint": self.embedding_endpoint,
            "embedding_model": self.embedding_model,
            "search_include_remote": self.search_include_remote,
            "active_agent_profile": self.active_agent_profile,
            "telemetry_enabled": self.telemetry_enabled,
            "audit_logging_enabled": self.audit_logging_enabled,
            "camera_indicator_required": self.camera_indicator_required,
            "mic_indicator_required": self.mic_indicator_required,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> OrbitSettings:
        settings = cls()
        raw_theme = str(data.get("theme", ThemeMode.DARK.value)).lower()
        settings.theme = ThemeMode.LIGHT if raw_theme == ThemeMode.LIGHT.value else ThemeMode.DARK

        settings.always_on_top = bool(data.get("always_on_top", True))
        settings.show_floating_dot = bool(data.get("show_floating_dot", True))
        settings.animations_enabled = bool(data.get("animations_enabled", True))

        chat_sc = str(data.get("chat_shortcut", DEFAULT_CHAT_SHORTCUT)).strip()
        pop_sc = str(data.get("pop_shortcut", DEFAULT_POP_SHORTCUT)).strip()
        stop_sc = str(data.get("emergency_stop_shortcut", DEFAULT_EMERGENCY_STOP_SHORTCUT)).strip()
        settings.chat_shortcut = chat_sc or DEFAULT_CHAT_SHORTCUT
        settings.pop_shortcut = pop_sc or DEFAULT_POP_SHORTCUT
        settings.emergency_stop_shortcut = stop_sc or DEFAULT_EMERGENCY_STOP_SHORTCUT

        raw_provider = str(data.get("selected_provider", ProviderId.LM_STUDIO.value))
        settings.selected_provider = _normalize_provider_id(raw_provider)

        raw_model = str(data.get("selected_model", "")).strip()
        settings.selected_model = "" if raw_model.startswith("No model connected") else raw_model

        endpoints = default_provider_endpoints()
        raw_endpoints = data.get("provider_endpoints")
        if isinstance(raw_endpoints, dict):
            for pid, val in raw_endpoints.items():
                norm = _normalize_provider_id(str(pid))
                if isinstance(val, str) and val.strip():
                    endpoints[norm] = val.strip()
        legacy_local = data.get("local_endpoint")
        if isinstance(legacy_local, str) and legacy_local.strip():
            # Upgrade legacy localhost:1234 -> 127.0.0.1:1234 default while respecting custom URLs
            if legacy_local.strip() != "http://localhost:1234/v1":
                endpoints[settings.selected_provider] = legacy_local.strip()
        settings.provider_endpoints = endpoints

        try:
            settings.temperature = max(0.0, min(2.0, float(data.get("temperature", 0.7))))
        except (TypeError, ValueError):
            settings.temperature = 0.7

        try:
            settings.max_tokens = max(64, min(32768, int(data.get("max_tokens", 1024))))
        except (TypeError, ValueError):
            settings.max_tokens = 1024

        try:
            settings.request_timeout_seconds = max(
                5, min(300, int(data.get("request_timeout_seconds", 60)))
            )
        except (TypeError, ValueError):
            settings.request_timeout_seconds = 60

        settings.offline_mode = bool(data.get("offline_mode", False))

        raw_autonomy = str(data.get("autonomy_level", AutonomyLevel.ASSISTED.value))
        valid_autonomies = {lvl.value for lvl in AutonomyLevel}
        settings.autonomy_level = (
            raw_autonomy if raw_autonomy in valid_autonomies else AutonomyLevel.ASSISTED.value
        )

        raw_caps = data.get("capability_levels")
        caps = default_capability_settings()
        valid_levels = {lvl.value for lvl in PermissionLevel}
        if isinstance(raw_caps, dict):
            for cap in Capability:
                val = str(raw_caps.get(cap.value, PermissionLevel.DENIED.value))
                if val in valid_levels:
                    caps[cap.value] = val
        settings.capability_levels = caps

        raw_apps = data.get("authorized_apps")
        if isinstance(raw_apps, list):
            settings.authorized_apps = [str(a).strip() for a in raw_apps if str(a).strip()]
        else:
            settings.authorized_apps = default_authorized_apps()

        raw_allowed = data.get("allowed_directories")
        if isinstance(raw_allowed, list):
            settings.allowed_directories = [str(p).strip() for p in raw_allowed if str(p).strip()]

        raw_protected = data.get("protected_folders")
        if isinstance(raw_protected, list):
            settings.protected_folders = [str(p).strip() for p in raw_protected if str(p).strip()]

        try:
            settings.session_ttl_seconds = max(30, min(86400, int(data.get("session_ttl_seconds", 1800))))
        except (TypeError, ValueError):
            settings.session_ttl_seconds = 1800

        settings.start_on_windows_login = bool(data.get("start_on_windows_login", False))
        raw_disabled = data.get("disabled_connectors")
        if isinstance(raw_disabled, list):
            settings.disabled_connectors = [str(x).strip() for x in raw_disabled if str(x).strip()]
        settings.mic_device_id = str(data.get("mic_device_id", "")).strip()
        settings.stt_mode = str(data.get("stt_mode", "local_whisper_http")).strip() or "local_whisper_http"
        settings.stt_endpoint = (
            str(data.get("stt_endpoint", "http://127.0.0.1:8000/v1/audio/transcriptions")).strip()
            or "http://127.0.0.1:8000/v1/audio/transcriptions"
        )
        settings.stt_local_model_path = str(data.get("stt_local_model_path", "")).strip()
        settings.tts_voice = str(data.get("tts_voice", "")).strip()
        try:
            settings.tts_rate = max(-1.0, min(1.0, float(data.get("tts_rate", 0.0))))
        except (TypeError, ValueError):
            settings.tts_rate = 0.0
        try:
            settings.tts_volume = max(0.0, min(1.0, float(data.get("tts_volume", 0.85))))
        except (TypeError, ValueError):
            settings.tts_volume = 0.85
        settings.tts_auto_speak = bool(data.get("tts_auto_speak", False))
        settings.camera_device_id = str(data.get("camera_device_id", "")).strip()
        settings.memory_enabled = bool(data.get("memory_enabled", False))
        settings.memory_allow_cloud = bool(data.get("memory_allow_cloud", False))
        try:
            settings.memory_context_limit = max(1, min(20, int(data.get("memory_context_limit", 5))))
        except (TypeError, ValueError):
            settings.memory_context_limit = 5
        settings.embedding_enabled = bool(data.get("embedding_enabled", False))
        settings.embedding_endpoint = (
            str(data.get("embedding_endpoint", "http://127.0.0.1:1234/v1/embeddings")).strip()
            or "http://127.0.0.1:1234/v1/embeddings"
        )
        settings.embedding_model = str(data.get("embedding_model", "")).strip()
        settings.search_include_remote = bool(data.get("search_include_remote", False))
        settings.active_agent_profile = str(data.get("active_agent_profile", "general")).strip() or "general"
        raw_days = data.get("history_retention_days", 30)
        try:
            settings.history_retention_days = max(1, min(365, int(raw_days)))
        except (TypeError, ValueError):
            settings.history_retention_days = 30

        settings.telemetry_enabled = bool(data.get("telemetry_enabled", False))
        settings.audit_logging_enabled = True
        settings.camera_indicator_required = True
        settings.mic_indicator_required = True
        return settings
