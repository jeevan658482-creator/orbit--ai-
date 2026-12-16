"""Application connector registry, Google Workspace, Office, Browsers, Dev Tools, and discovery."""

from __future__ import annotations

from app.integrations.base import (
    ApplicationConnector,
    ConnectorActionSpec,
    ConnectorRegistry,
    ConnectorSummary,
    IntegrationMethod,
    IntegrationStatus,
)
from app.integrations.browsers import BrowserConnector, DetectedBrowser, detect_installed_browsers
from app.integrations.dev_tools import DetectedDevTool, DevToolsConnector, detect_dev_tools
from app.integrations.discovery import DiscoveredAppEntry, InstalledAppDiscoveryService
from app.integrations.google_workspace import GoogleOAuthClientConfig, GoogleWorkspaceConnector
from app.integrations.mcp_client import (
    MCPClientManager,
    MCPResourceDescriptor,
    MCPServerConfig,
    MCPToolDescriptor,
)
from app.integrations.microsoft_office import (
    MicrosoftOfficeConnector,
    OfficeDetectionStatus,
    detect_microsoft_office,
)

__all__ = [
    "ApplicationConnector",
    "BrowserConnector",
    "ConnectorActionSpec",
    "ConnectorRegistry",
    "ConnectorSummary",
    "DetectedBrowser",
    "DetectedDevTool",
    "DevToolsConnector",
    "DiscoveredAppEntry",
    "GoogleOAuthClientConfig",
    "GoogleWorkspaceConnector",
    "InstalledAppDiscoveryService",
    "IntegrationMethod",
    "IntegrationStatus",
    "MCPClientManager",
    "MCPResourceDescriptor",
    "MCPServerConfig",
    "MCPToolDescriptor",
    "MicrosoftOfficeConnector",
    "OfficeDetectionStatus",
    "detect_dev_tools",
    "detect_installed_browsers",
    "detect_microsoft_office",
]
