"""Orbit permission-controlled Windows automation, files, clipboard, and tool broker."""

from app.automation.apps_and_windows import (
    InstalledAppInfo,
    RunningAppInfo,
    UIElementInfo,
    get_active_window,
    list_installed_applications,
    list_running_applications,
    open_application,
    read_accessible_elements,
    switch_to_window,
)
from app.automation.browser import (
    BrowserAutomationError,
    BrowserBackend,
    BrowserPageSnapshot,
    BrowserService,
    PlaywrightBrowserBackend,
    validate_browser_url,
)
from app.automation.clipboard import ClipboardController, ClipboardError
from app.automation.executor import BrokeredToolExecutor, ExecutionLimits, ToolExecutionResult
from app.automation.files import ControlledFileManager, FileEntryInfo
from app.automation.input_control import InputController
from app.automation.registry import ToolRegistry, ToolSpec, build_default_tool_registry

__all__ = [
    "BrokeredToolExecutor",
    "BrowserAutomationError",
    "BrowserBackend",
    "BrowserPageSnapshot",
    "BrowserService",
    "ClipboardController",
    "ClipboardError",
    "ControlledFileManager",
    "ExecutionLimits",
    "FileEntryInfo",
    "InputController",
    "InstalledAppInfo",
    "PlaywrightBrowserBackend",
    "RunningAppInfo",
    "ToolExecutionResult",
    "ToolRegistry",
    "ToolSpec",
    "UIElementInfo",
    "build_default_tool_registry",
    "get_active_window",
    "list_installed_applications",
    "list_running_applications",
    "open_application",
    "read_accessible_elements",
    "switch_to_window",
    "validate_browser_url",
]
