"""Installed application discovery and connector status orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from app.automation.apps_and_windows import (
    InstalledAppInfo,
    RunningAppInfo,
    list_installed_applications,
    list_running_applications,
)
from app.core.contracts import Capability
from app.integrations.base import ConnectorRegistry, ConnectorSummary, IntegrationStatus
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel


@dataclass(frozen=True, slots=True)
class DiscoveredAppEntry:
    """Installed or running application correlated with Orbit connector support."""

    name: str
    executable_or_target: str
    is_running: bool
    connector_id: str | None
    integration_status: IntegrationStatus
    granted_permissions: tuple[str, ...]
    uia_fallback_available: bool


class InstalledAppDiscoveryService:
    """Manual on-demand application discovery without continuous background scanning."""

    def __init__(
        self,
        *,
        connector_registry: ConnectorRegistry,
        policy: PermissionPolicy,
        installed_lister: Callable[[], list[InstalledAppInfo]] = list_installed_applications,
        running_lister: Callable[[], list[RunningAppInfo]] = list_running_applications,
    ) -> None:
        self._connectors = connector_registry
        self._policy = policy
        self._installed_lister = installed_lister
        self._running_lister = running_lister
        self._last_refreshed: datetime | None = None
        self._cached_apps: list[DiscoveredAppEntry] = []

    @property
    def last_refreshed(self) -> datetime | None:
        return self._last_refreshed

    @property
    def cached_entries(self) -> list[DiscoveredAppEntry]:
        return list(self._cached_apps)

    def connector_summaries(self) -> list[ConnectorSummary]:
        return self._connectors.summaries()

    def set_connector_enabled(self, connector_id: str, enabled: bool) -> bool:
        connector = self._connectors.get(connector_id)
        if connector is None:
            return False
        connector.set_enabled(enabled)
        return True

    def refresh(self) -> list[DiscoveredAppEntry]:
        """Manually refresh installed and running Windows applications."""
        installed = self._installed_lister()
        running = self._running_lister()
        summaries = {s.connector_id: s for s in self._connectors.summaries()}

        running_names = {r.title.lower(): r for r in running}
        running_procs = {r.process_name.lower(): r for r in running if r.process_name}

        entries: list[DiscoveredAppEntry] = []
        seen_names: set[str] = set()
        app_ctrl_level = self._policy.get_level(Capability.APP_CONTROL)
        uia_ok = app_ctrl_level != PermissionLevel.DENIED

        for item in installed:
            key = item.name.lower()
            if key in seen_names:
                continue
            seen_names.add(key)
            cid = _match_connector_id(key)
            summary = summaries.get(cid) if cid else None
            is_running = any(key in title for title in running_names)
            status = summary.status if summary else (
                IntegrationStatus.PERMISSION_REQUIRED if not uia_ok else IntegrationStatus.UNSUPPORTED
            )
            granted = _format_granted_permissions(
                self._policy,
                summary.required_permissions if summary else (Capability.APP_CONTROL,),
            )
            entries.append(
                DiscoveredAppEntry(
                    name=item.name,
                    executable_or_target=item.target_path,
                    is_running=is_running,
                    connector_id=cid,
                    integration_status=status,
                    granted_permissions=granted,
                    uia_fallback_available=uia_ok,
                )
            )

        for r in running:
            rkey = r.title.lower()
            if rkey in seen_names:
                continue
            seen_names.add(rkey)
            cid = _match_connector_id(f"{rkey} {r.process_name.lower()}")
            summary = summaries.get(cid) if cid else None
            status = summary.status if summary else (
                IntegrationStatus.PERMISSION_REQUIRED if not uia_ok else IntegrationStatus.UNSUPPORTED
            )
            granted = _format_granted_permissions(
                self._policy,
                summary.required_permissions if summary else (Capability.APP_CONTROL,),
            )
            entries.append(
                DiscoveredAppEntry(
                    name=r.title,
                    executable_or_target=r.executable_path or r.process_name,
                    is_running=True,
                    connector_id=cid,
                    integration_status=status,
                    granted_permissions=granted,
                    uia_fallback_available=uia_ok,
                )
            )

        self._cached_apps = entries
        self._last_refreshed = datetime.now(timezone.utc)
        return list(entries)


def _match_connector_id(text: str) -> str | None:
    if any(k in text for k in ("chrome", "edge", "msedge", "brave", "firefox")):
        return "browsers"
    if any(k in text for k in ("word", "excel", "powerpoint", "winword", "powerpnt", "office")):
        return "microsoft_office"
    if any(
        k in text
        for k in ("visual studio code", "vscode", "code.exe", "git", "docker", "windows terminal", "lm studio", "ollama", "python")
    ):
        return "dev_tools"
    if any(k in text for k in ("google drive", "gmail", "google docs", "google sheets")):
        return "google_workspace"
    return None


def _format_granted_permissions(policy: PermissionPolicy, caps: tuple[Capability, ...]) -> tuple[str, ...]:
    out: list[str] = []
    for cap in caps:
        lvl = policy.get_level(cap)
        if lvl != PermissionLevel.DENIED:
            out.append(f"{cap.value}:{lvl.value}")
    return tuple(out)
