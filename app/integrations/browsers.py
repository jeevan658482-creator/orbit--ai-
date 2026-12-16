"""Browser integration for Chrome, Edge, Brave, and Firefox without profile/cookie access."""

from __future__ import annotations

import os
import shutil
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from app.automation.browser import BrowserPageSnapshot, BrowserService, validate_browser_url
from app.core.contracts import Capability
from app.integrations.base import (
    ApplicationConnector,
    ConnectorActionSpec,
    IntegrationMethod,
    IntegrationStatus,
)
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import ProtectedPathGuard, SecurityBoundaryError
from app.security.classification import SensitiveOperationType


_CAPTCHA_OR_AUTH_MARKERS: tuple[str, ...] = (
    "verify you are human",
    "captcha",
    "recaptcha",
    "hcaptcha",
    "cloudflare turnstile",
    "i am not a robot",
    "two-factor authentication",
    "one-time passcode",
)


@dataclass(frozen=True, slots=True)
class DetectedBrowser:
    """Installed browser summary without reading user profile data."""

    browser_id: str
    display_name: str
    installed: bool
    executable_path: str = ""
    playwright_supported: bool = False


def detect_installed_browsers() -> list[DetectedBrowser]:
    """Detect Chrome, Edge, Brave, and Firefox via Windows registry or standard binary paths."""
    candidates: tuple[tuple[str, str, str, tuple[str, ...], bool], ...] = (
        (
            "chrome",
            "Google Chrome",
            "chrome.exe",
            (
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            ),
            True,
        ),
        (
            "edge",
            "Microsoft Edge",
            "msedge.exe",
            (
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ),
            True,
        ),
        (
            "brave",
            "Brave",
            "brave.exe",
            (
                r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
            ),
            True,
        ),
        (
            "firefox",
            "Mozilla Firefox",
            "firefox.exe",
            (
                r"C:\Program Files\Mozilla Firefox\firefox.exe",
                r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
            ),
            True,
        ),
    )
    results: list[DetectedBrowser] = []
    for bid, name, exe_name, paths, pw_ok in candidates:
        found_path = _find_browser_executable(exe_name, paths)
        results.append(
            DetectedBrowser(
                browser_id=bid,
                display_name=name,
                installed=bool(found_path),
                executable_path=found_path,
                playwright_supported=pw_ok,
            )
        )
    return results


def _find_browser_executable(exe_name: str, fallback_paths: tuple[str, ...]) -> str:
    which = shutil.which(exe_name)
    if which:
        return which
    if sys.platform == "win32":
        try:
            import winreg

            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
                try:
                    with winreg.OpenKey(root, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, None)
                        if val and Path(str(val)).exists():
                            return str(val)
                except OSError:
                    continue
        except Exception:
            pass
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    extra = []
    if local_app_data and exe_name == "brave.exe":
        extra.append(str(Path(local_app_data) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"))
    if local_app_data and exe_name == "chrome.exe":
        extra.append(str(Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    for candidate in (*fallback_paths, *extra):
        if Path(candidate).exists():
            return candidate
    return ""


def _snapshot_has_security_gate(snapshot: BrowserPageSnapshot) -> str | None:
    text = f"{snapshot.title} {snapshot.text_excerpt.content}".lower()
    for marker in _CAPTCHA_OR_AUTH_MARKERS:
        if marker in text:
            return marker
    return None


class BrowserConnector(ApplicationConnector):
    """Browser integration connector enforcing isolated sessions and explicit sensitive gates."""

    connector_id = "browsers"
    app_name = "Web Browsers"
    category = "browsers"
    capabilities = (
        "Detect Chrome, Edge, Brave, and Firefox installations",
        "Navigate approved http/https websites in ephemeral sessions",
        "Read structured page titles, links, inputs, and visible text",
        "Search the web, download to allowed folders, and upload approved files",
    )
    integration_methods = (IntegrationMethod.WINDOWS_UIA, IntegrationMethod.APPROVED_GUI)
    required_permissions = (Capability.BROWSER_AUTOMATION,)
    auth_requirements = (
        "Uses ephemeral Playwright/isolated sessions. Never reads Chrome/Edge/Brave/Firefox "
        "profiles, passwords, cookies, or session tokens, and never bypasses CAPTCHA or login."
    )

    def __init__(
        self,
        *,
        policy: PermissionPolicy,
        browser_service: BrowserService,
        detector: Callable[[], list[DetectedBrowser]] | None = None,
        download_transport: Callable[[str], tuple[bytes, str]] | None = None,
    ) -> None:
        self._policy = policy
        self._browser = browser_service
        self._detector = detector or detect_installed_browsers
        self._download_transport = download_transport

    @property
    def supported_actions(self) -> tuple[ConnectorActionSpec, ...]:
        return (
            ConnectorActionSpec(
                action_id="browser_detect",
                name="Detect Installed Browsers",
                description="List Chrome, Edge, Brave, and Firefox installation status.",
                required_capability=Capability.APP_CONTROL,
            ),
            ConnectorActionSpec(
                action_id="browser_navigate",
                name="Navigate Website",
                description="Open an http/https URL in an isolated browser session.",
                required_capability=Capability.BROWSER_AUTOMATION,
                required_args=("url",),
            ),
            ConnectorActionSpec(
                action_id="browser_read_page",
                name="Read Page Content",
                description="Read visible text, links, inputs, and buttons from the active isolated page.",
                required_capability=Capability.BROWSER_AUTOMATION,
            ),
            ConnectorActionSpec(
                action_id="browser_search",
                name="Search Web Information",
                description="Navigate to a web search results page for a query.",
                required_capability=Capability.BROWSER_AUTOMATION,
                required_args=("query",),
                allowed_args=("engine",),
            ),
            ConnectorActionSpec(
                action_id="browser_open_link",
                name="Open Link / Click Element",
                description="Click an authorized link or element selector on the current page.",
                required_capability=Capability.BROWSER_AUTOMATION,
                required_args=("selector",),
            ),
            ConnectorActionSpec(
                action_id="browser_fill_form",
                name="Fill Form Field",
                description="Enter text into an approved form field.",
                required_capability=Capability.BROWSER_AUTOMATION,
                required_args=("selector", "value"),
            ),
            ConnectorActionSpec(
                action_id="browser_submit_sensitive_form",
                name="Submit Sensitive Form",
                description="Submit a form that publishes content or sends an external message.",
                required_capability=Capability.EXTERNAL_SEND,
                requires_explicit_confirmation=True,
                sensitive_override=SensitiveOperationType.EXTERNAL_MESSAGE,
                required_args=("selector",),
            ),
            ConnectorActionSpec(
                action_id="browser_download_file",
                name="Download Approved File",
                description="Download an http/https file into an allowed directory.",
                required_capability=Capability.FILES_WRITE,
                required_args=("url", "destination_path"),
                allowed_args=("max_bytes",),
            ),
            ConnectorActionSpec(
                action_id="browser_upload_file",
                name="Upload Selected File",
                description="Attach an allowed local file after explicit user confirmation.",
                required_capability=Capability.BROWSER_AUTOMATION,
                requires_explicit_confirmation=True,
                sensitive_override=SensitiveOperationType.EXTERNAL_PUBLISH,
                required_args=("selector", "file_path"),
            ),
        )

    def get_status(self) -> tuple[IntegrationStatus, str]:
        if not self.enabled:
            return IntegrationStatus.DISCONNECTED, "Disabled in Integrations settings."
        installed = [b for b in self._detector() if b.installed]
        if not installed:
            return IntegrationStatus.NOT_INSTALLED, "No supported browser (Chrome/Edge/Brave/Firefox) detected."
        lvl = self._policy.get_level(Capability.BROWSER_AUTOMATION)
        if lvl == PermissionLevel.DENIED:
            return (
                IntegrationStatus.PERMISSION_REQUIRED,
                f"Detected {', '.join(b.display_name for b in installed)}; Browser Automation permission denied.",
            )
        return (
            IntegrationStatus.CONNECTED,
            f"Ready ({', '.join(b.display_name for b in installed)}; isolated ephemeral session).",
        )

    def disconnect(self) -> None:
        self._browser.close()

    def execute_action(self, action_id: str, arguments: Mapping[str, object]) -> object:
        self.validate_action(action_id, arguments)

        if action_id == "browser_detect":
            return [
                {
                    "browser_id": b.browser_id,
                    "display_name": b.display_name,
                    "installed": b.installed,
                    "executable_path": b.executable_path,
                }
                for b in self._detector()
            ]

        if action_id == "browser_navigate":
            url = validate_browser_url(str(arguments["url"]))
            snap = self._browser.open_url(url)
            self._enforce_no_security_gate(snap)
            return snap

        if action_id == "browser_read_page":
            snap = self._browser.get_page_info()
            self._enforce_no_security_gate(snap)
            return snap

        if action_id == "browser_search":
            query = str(arguments["query"]).strip()
            engine = str(arguments.get("engine", "duckduckgo")).strip().lower()
            encoded = urllib.parse.quote_plus(query)
            if engine == "bing":
                url = f"https://www.bing.com/search?q={encoded}"
            elif engine == "google":
                url = f"https://www.google.com/search?q={encoded}"
            else:
                url = f"https://duckduckgo.com/?q={encoded}"
            snap = self._browser.open_url(url)
            self._enforce_no_security_gate(snap)
            return snap

        if action_id == "browser_open_link":
            snap = self._browser.click_element(str(arguments["selector"]))
            self._enforce_no_security_gate(snap)
            return snap

        if action_id == "browser_fill_form":
            return self._browser.fill_input(str(arguments["selector"]), str(arguments["value"]))

        if action_id == "browser_submit_sensitive_form":
            snap = self._browser.click_element(str(arguments["selector"]))
            self._enforce_no_security_gate(snap)
            return snap

        if action_id == "browser_download_file":
            url = validate_browser_url(str(arguments["url"]))
            dest = ProtectedPathGuard.validate_allowed_path(
                str(arguments["destination_path"]),
                allowed_directories=self._policy.allowed_directories,
                extra_protected_folders=self._policy.protected_folders,
            )
            max_bytes = max(1, min(int(arguments.get("max_bytes", 10_000_000)), 50_000_000))
            payload, content_type = self._fetch_download(url, max_bytes=max_bytes)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payload)
            return {
                "status": "downloaded",
                "url": url,
                "path": str(dest),
                "bytes_written": len(payload),
                "content_type": content_type,
            }

        if action_id == "browser_upload_file":
            file_path = ProtectedPathGuard.validate_allowed_path(
                str(arguments["file_path"]),
                allowed_directories=self._policy.allowed_directories,
                extra_protected_folders=self._policy.protected_folders,
            )
            if not file_path.exists() or not file_path.is_file():
                raise FileNotFoundError(f"Upload file not found: {file_path}")
            return self._browser.fill_input(str(arguments["selector"]), str(file_path))

        raise SecurityBoundaryError(f"Unhandled browser action '{action_id}'.")

    def _enforce_no_security_gate(self, snapshot: BrowserPageSnapshot) -> None:
        gate = _snapshot_has_security_gate(snapshot)
        if gate is not None:
            raise SecurityBoundaryError(
                f"Blocked automated browser continuation: detected '{gate}'. "
                "Orbit never bypasses website authentication, CAPTCHA, or anti-bot restrictions."
            )

    def _fetch_download(self, url: str, *, max_bytes: int) -> tuple[bytes, str]:
        if self._download_transport is not None:
            data, content_type = self._download_transport(url)
            if len(data) > max_bytes:
                raise SecurityBoundaryError("Downloaded payload exceeded max_bytes limit.")
            return data, content_type
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "OrbitDesktop/0.1.0"})
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            content_type = str(resp.headers.get("Content-Type", "application/octet-stream"))
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise SecurityBoundaryError("Downloaded file exceeded max_bytes limit.")
            return data, content_type
