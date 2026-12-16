"""Universal application connector contracts and registry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping

from app.core.contracts import Capability
from app.security.boundaries import PromptInjectionGuard, SecurityBoundaryError
from app.security.classification import SensitiveOperationType


class IntegrationStatus(str, Enum):
    """Accurate live status for each connector or integration."""

    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    PERMISSION_REQUIRED = "permission_required"
    NOT_INSTALLED = "not_installed"
    CONFIGURATION_REQUIRED = "configuration_required"
    UNSUPPORTED = "unsupported"
    ERROR = "error"


class IntegrationMethod(str, Enum):
    """Supported interaction mechanisms in preference order."""

    OFFICIAL_API = "official_api"
    WINDOWS_UIA = "windows_uia"
    APPROVED_GUI = "approved_gui"


@dataclass(frozen=True, slots=True)
class ConnectorActionSpec:
    """Schema for a single action exposed by an application connector."""

    action_id: str
    name: str
    description: str
    required_capability: Capability
    requires_explicit_confirmation: bool = False
    sensitive_override: SensitiveOperationType | None = None
    required_args: tuple[str, ...] = ()
    allowed_args: tuple[str, ...] = ()
    timeout_seconds: float = 20.0


@dataclass(frozen=True, slots=True)
class ConnectorSummary:
    """Snapshot displayed in the Integrations Dashboard and discovery view."""

    connector_id: str
    app_name: str
    category: str
    status: IntegrationStatus
    enabled: bool
    methods: tuple[IntegrationMethod, ...]
    required_permissions: tuple[Capability, ...]
    auth_requirements: str
    status_detail: str
    actions_count: int


class ApplicationConnector(ABC):
    """Base interface that every Orbit application integration implements."""

    connector_id: str
    app_name: str
    category: str
    capabilities: tuple[str, ...]
    integration_methods: tuple[IntegrationMethod, ...]
    required_permissions: tuple[Capability, ...]
    auth_requirements: str
    enabled: bool = True

    @property
    @abstractmethod
    def supported_actions(self) -> tuple[ConnectorActionSpec, ...]:
        """Return typed actions exposed by this connector."""

    @abstractmethod
    def get_status(self) -> tuple[IntegrationStatus, str]:
        """Return current accurate status and human-readable detail."""

    def test_connection(self) -> tuple[IntegrationStatus, str]:
        """Actively test connectivity or local availability."""
        return self.get_status()

    def disconnect(self) -> None:
        """Revoke or clear local connector session/credentials if applicable."""

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def get_action_spec(self, action_id: str) -> ConnectorActionSpec | None:
        for spec in self.supported_actions:
            if spec.action_id == action_id:
                return spec
        return None

    def validate_action(self, action_id: str, arguments: Mapping[str, object]) -> ConnectorActionSpec:
        if not self.enabled:
            raise SecurityBoundaryError(f"Integration '{self.app_name}' is disabled by user.")
        spec = self.get_action_spec(action_id)
        if spec is None:
            raise SecurityBoundaryError(
                f"Unsupported action '{action_id}' for connector '{self.app_name}'."
            )
        PromptInjectionGuard.validate_action_arguments(arguments)
        for req in spec.required_args:
            if req not in arguments or arguments[req] is None or (
                isinstance(arguments[req], str) and not arguments[req].strip()
            ):
                raise SecurityBoundaryError(
                    f"Action '{action_id}' requires argument '{req}'."
                )
        allowed = set(spec.required_args) | set(spec.allowed_args)
        unknown = [str(k) for k in arguments.keys() if str(k) not in allowed]
        if unknown:
            raise SecurityBoundaryError(
                f"Action '{action_id}' rejected unexpected argument(s): {', '.join(unknown)}."
            )
        return spec

    @abstractmethod
    def execute_action(self, action_id: str, arguments: Mapping[str, object]) -> object:
        """Execute a validated action."""

    def summary(self) -> ConnectorSummary:
        status, detail = self.get_status()
        if not self.enabled and status == IntegrationStatus.CONNECTED:
            status = IntegrationStatus.DISCONNECTED
            detail = "Disabled by user in Integrations Dashboard."
        return ConnectorSummary(
            connector_id=self.connector_id,
            app_name=self.app_name,
            category=self.category,
            status=status,
            enabled=self.enabled,
            methods=self.integration_methods,
            required_permissions=self.required_permissions,
            auth_requirements=self.auth_requirements,
            status_detail=detail,
            actions_count=len(self.supported_actions),
        )


class ConnectorRegistry:
    """Manages registered application connectors and revocation."""

    def __init__(self) -> None:
        self._connectors: dict[str, ApplicationConnector] = {}

    def register(self, connector: ApplicationConnector) -> None:
        self._connectors[connector.connector_id] = connector

    def get(self, connector_id: str) -> ApplicationConnector | None:
        return self._connectors.get(connector_id)

    def all(self) -> list[ApplicationConnector]:
        return list(self._connectors.values())

    def summaries(self) -> list[ConnectorSummary]:
        return [conn.summary() for conn in self._connectors.values()]

    def revoke_all(self) -> None:
        for conn in self._connectors.values():
            try:
                conn.disconnect()
            except Exception:
                pass
