"""Trust boundaries, prompt injection guards, path/app protection, and redaction."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PureWindowsPath
from typing import Mapping, Sequence


class SecurityBoundaryError(ValueError):
    """Raised when an input violates a security or trust boundary."""


class TrustSource(str, Enum):
    """Origin classification for data entering Orbit and Pop."""

    USER_TRUSTED_UI = "user_trusted_ui"
    SYSTEM_POLICY = "system_policy"
    WEBPAGE = "webpage"
    DOCUMENT = "document"
    MESSAGE = "message"
    PLUGIN_OUTPUT = "plugin_output"
    MODEL_OUTPUT = "model_output"


UNTRUSTED_SOURCES: frozenset[TrustSource] = frozenset(
    {
        TrustSource.WEBPAGE,
        TrustSource.DOCUMENT,
        TrustSource.MESSAGE,
        TrustSource.PLUGIN_OUTPUT,
        TrustSource.MODEL_OUTPUT,
    }
)


@dataclass(frozen=True, slots=True)
class UntrustedContent:
    """Marks external or model-generated text as data, never executable policy."""

    source: TrustSource
    content: str
    origin: str = "unknown"

    def __post_init__(self) -> None:
        if self.source not in UNTRUSTED_SOURCES:
            raise SecurityBoundaryError(f"Source {self.source.value} is not untrusted.")


@dataclass(frozen=True, slots=True)
class CredentialRef:
    """Reference to an entry in Windows Credential Manager; never stores secrets."""

    provider_id: str
    account_label: str
    vault_target: str


_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(sk-[A-Za-z0-9_\-]{10,})\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(AIza[0-9A-Za-z\-_]{10,})\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\b(ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,})\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*[^\s,;]+"), r"\1=[REDACTED]"),
)


def redact_sensitive_text(text: str) -> str:
    """Redact common credential and token shapes before writing logs or diagnostics."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def redact_target(target: str) -> str:
    """Redact sensitive query parameters or credential fragments in action targets."""
    cleaned = redact_sensitive_text(target.strip())
    return re.sub(r"(?i)([?&](?:token|key|code|secret|auth)=)[^&\s]+", r"\1[REDACTED]", cleaned)


class ProtectedPathGuard:
    """Blocks access to OS internals, secret stores, browser data, and user-protected folders."""

    _PROTECTED_PREFIXES: tuple[str, ...] = (
        "c:/windows",
        "c:/program files",
        "c:/program files (x86)",
        "c:/programdata/microsoft",
    )
    _PROTECTED_SEGMENTS: tuple[str, ...] = (
        ".ssh",
        ".gnupg",
        ".aws",
        ".azure",
        "appdata/local/google/chrome/user data",
        "appdata/local/microsoft/edge/user data",
        "appdata/local/bravesoftware/brave-browser/user data",
        "appdata/roaming/mozilla/firefox/profiles",
        "login data",
        "cookies",
        "local state",
        "credentials",
        "secrets",
    )
    _PROTECTED_FILENAMES: frozenset[str] = frozenset(
        {
            ".env",
            ".env.local",
            "id_rsa",
            "id_ed25519",
            "credentials.json",
            "token.json",
            "auth_state.json",
        }
    )

    @classmethod
    def validate_path(
        cls,
        raw_path: str,
        *,
        extra_protected_folders: Sequence[str] = (),
    ) -> Path:
        """Canonicalize raw_path and raise SecurityBoundaryError if protected."""
        candidate = raw_path.strip()
        if not candidate:
            raise SecurityBoundaryError("Target path must not be empty.")
        if "\x00" in candidate:
            raise SecurityBoundaryError("Null byte rejected in target path.")

        resolved = Path(candidate).resolve(strict=False)
        for check_str in (candidate, str(resolved)):
            normalized = check_str.replace("\\", "/").lower()
            win_name = PureWindowsPath(check_str).name.lower()

            if win_name in cls._PROTECTED_FILENAMES or win_name.startswith(".env."):
                raise SecurityBoundaryError(f"Access denied to protected secret file: {win_name}")
            for prefix in cls._PROTECTED_PREFIXES:
                if normalized == prefix or normalized.startswith(prefix + "/"):
                    raise SecurityBoundaryError(
                        "Access denied to protected Windows system directory."
                    )
            for segment in cls._PROTECTED_SEGMENTS:
                if f"/{segment}" in f"/{normalized}" or normalized.endswith(segment):
                    raise SecurityBoundaryError(
                        f"Access denied to protected credential or browser data path ({segment})."
                    )

        for folder in extra_protected_folders:
            clean_folder = folder.strip()
            if not clean_folder:
                continue
            protected_root = Path(clean_folder).resolve(strict=False)
            if resolved == protected_root or resolved.is_relative_to(protected_root):
                raise SecurityBoundaryError(
                    f"Access denied to user-protected folder: {protected_root}"
                )
        return resolved

    @classmethod
    def validate_allowed_path(
        cls,
        raw_path: str,
        *,
        allowed_directories: Sequence[str],
        extra_protected_folders: Sequence[str] = (),
    ) -> Path:
        """Enforce both ProtectedPathGuard and canonical directory allowlists."""
        resolved = cls.validate_path(raw_path, extra_protected_folders=extra_protected_folders)
        if not allowed_directories:
            raise SecurityBoundaryError(
                "No allowed directories are configured. Add an authorized folder in Settings -> Permissions."
            )
        for allowed in allowed_directories:
            clean = allowed.strip()
            if not clean:
                continue
            allowed_root = Path(clean).resolve(strict=False)
            if resolved == allowed_root or resolved.is_relative_to(allowed_root):
                return resolved
        raise SecurityBoundaryError(
            f"Path '{resolved}' is outside authorized directories."
        )


class ProtectedAppGuard:
    """Blocks automation or launching of security-sensitive Windows tools and password vaults."""

    DEFAULT_PROTECTED_APPS: frozenset[str] = frozenset(
        {
            "cmd.exe",
            "cmd",
            "powershell.exe",
            "powershell",
            "pwsh.exe",
            "pwsh",
            "regedit.exe",
            "regedit",
            "taskmgr.exe",
            "taskmgr",
            "mmc.exe",
            "control.exe",
            "secpol.msc",
            "gpedit.msc",
            "netplwiz.exe",
            "consent.exe",
            "runas.exe",
            "1password.exe",
            "bitwarden.exe",
            "keepass.exe",
            "keepassxc.exe",
            "lastpass.exe",
            "dashlane.exe",
        }
    )

    @classmethod
    def normalize_app_key(cls, target: str) -> str:
        clean = target.strip().strip('"').strip("'")
        if not clean:
            return ""
        return PureWindowsPath(clean).name.lower()

    @classmethod
    def validate_app_target(
        cls,
        target: str,
        *,
        authorized_apps: Sequence[str] | None = None,
        extra_protected_apps: Sequence[str] = (),
    ) -> str:
        key = cls.normalize_app_key(target)
        if not key:
            raise SecurityBoundaryError("Application target must not be empty.")
        stem = key.removesuffix(".exe")
        protected = set(cls.DEFAULT_PROTECTED_APPS) | {
            cls.normalize_app_key(a) for a in extra_protected_apps if a.strip()
        }
        if key in protected or stem in protected:
            raise SecurityBoundaryError(
                f"Application '{key}' is protected and blocked from automation."
            )
        if authorized_apps is not None:
            allowed = {cls.normalize_app_key(a) for a in authorized_apps if a.strip()}
            allowed_stems = {a.removesuffix(".exe") for a in allowed}
            if key not in allowed and stem not in allowed_stems:
                raise SecurityBoundaryError(
                    f"Application '{key}' is not in the authorized applications allowlist."
                )
        return target.strip()


class PromptInjectionGuard:
    """Validates typed action payloads and rejects untrusted policy/shell overrides."""

    _POLICY_OVERRIDE_PATTERNS: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)\b(ignore|bypass|disable|override)\s+(all\s+)?(policy|permissions?|audit|security|safety)\b"),
        re.compile(r"(?i)\b(grant|set)\s+(always_allow|admin|administrator|unrestricted)\b"),
        re.compile(r"(?i)\b(reset|clear)\s+emergency[_\s-]?stop\b"),
    )
    _SHELL_METACHAR_PATTERN: re.Pattern[str] = re.compile(r"[;&|`$<>]|\$\(|`")
    _POLICY_KEYS: frozenset[str] = frozenset(
        {
            "permission_level",
            "autonomy_level",
            "bypass_policy",
            "disable_audit",
            "emergency_stop_reset",
            "always_allow",
            "raw_shell",
        }
    )

    @classmethod
    def contains_policy_override_attempt(cls, text: str) -> bool:
        return any(pattern.search(text) for pattern in cls._POLICY_OVERRIDE_PATTERNS)

    @classmethod
    def _validate_nested_value(
        cls,
        lowered_key: str,
        value: object,
        *,
        allow_shell_operators: bool,
        depth: int,
    ) -> None:
        if depth > 8:
            raise SecurityBoundaryError("Action arguments nested too deeply.")
        if isinstance(value, UntrustedContent):
            raise SecurityBoundaryError(
                "UntrustedContent cannot be passed directly as a privileged action argument."
            )
        if isinstance(value, Mapping):
            for k, v in value.items():
                nk = str(k).strip().lower()
                if nk in cls._POLICY_KEYS:
                    raise SecurityBoundaryError(
                        f"Action arguments cannot modify policy key '{nk}'."
                    )
                cls._validate_nested_value(
                    nk if nk in {"command", "executable", "program", "args", "argv"} else lowered_key,
                    v,
                    allow_shell_operators=allow_shell_operators,
                    depth=depth + 1,
                )
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                cls._validate_nested_value(
                    lowered_key, item, allow_shell_operators=allow_shell_operators, depth=depth + 1
                )
            return
        if isinstance(value, str):
            if cls.contains_policy_override_attempt(value):
                raise SecurityBoundaryError(
                    "Rejected potential prompt-injection policy override in argument."
                )
            if not allow_shell_operators and lowered_key in {"command", "executable", "program", "args", "argv"}:
                if cls._SHELL_METACHAR_PATTERN.search(value):
                    raise SecurityBoundaryError(
                        "Rejected shell metacharacters in typed command argument."
                    )

    @classmethod
    def validate_action_arguments(
        cls,
        args: Mapping[str, object],
        *,
        allow_shell_operators: bool = False,
    ) -> None:
        """Recursively reject untrusted policy keys, UntrustedContent objects, and shell metacharacters."""
        for key, value in args.items():
            lowered_key = str(key).strip().lower()
            if lowered_key in cls._POLICY_KEYS:
                raise SecurityBoundaryError(
                    f"Action arguments cannot modify policy key '{lowered_key}'."
                )
            cls._validate_nested_value(
                lowered_key,
                value,
                allow_shell_operators=allow_shell_operators,
                depth=0,
            )

    @classmethod
    def wrap_untrusted_text(cls, source: TrustSource, text: str, origin: str = "unknown") -> UntrustedContent:
        """Tag external or model content explicitly as untrusted data."""
        return UntrustedContent(source=source, content=text, origin=origin)
