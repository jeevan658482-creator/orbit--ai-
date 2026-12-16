"""Centralized typed tool registry for permission-controlled Pop actions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Mapping

from app.automation.apps_and_windows import (
    get_active_window,
    list_installed_applications,
    list_running_applications,
    open_application,
    read_accessible_elements,
    switch_to_window,
)
from app.automation.browser import BrowserService
from app.automation.clipboard import ClipboardController
from app.automation.files import ControlledFileManager
from app.automation.input_control import InputController
from app.core.contracts import CancellationToken, Capability
from app.permissions.manager import PermissionPolicy
from app.security.boundaries import SecurityBoundaryError
from app.security.classification import SensitiveOperationType
from app.sensors.screen import ScreenCaptureService

if TYPE_CHECKING:
    from app.integrations.base import ConnectorRegistry


ToolHandler = Callable[[Mapping[str, object], CancellationToken | None], object]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Typed registration metadata and validation contract for a single Pop tool."""

    name: str
    capability: Capability
    operation: str
    description: str
    required_args: tuple[str, ...] = ()
    allowed_args: tuple[str, ...] = ()
    default_target: str = "system"
    timeout_seconds: float = 15.0
    sensitive_override: SensitiveOperationType | None = None
    handler: ToolHandler = field(repr=False, default=lambda _a, _t: None)


class ToolRegistry:
    """Centralized registry rejecting unknown tools and raw code/shell execution."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        clean_name = spec.name.strip()
        if not clean_name:
            raise ValueError("Tool name must not be empty.")
        self._tools[clean_name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name.strip())

    def list_tools(self) -> list[ToolSpec]:
        return [self._tools[name] for name in sorted(self._tools.keys())]

    def validate_arguments(self, spec: ToolSpec, args: Mapping[str, object]) -> None:
        for req in spec.required_args:
            if req not in args or args[req] is None or (isinstance(args[req], str) and not args[req].strip()):
                raise SecurityBoundaryError(f"Tool '{spec.name}' requires argument '{req}'.")
        allowed = set(spec.required_args) | set(spec.allowed_args)
        unknown = [str(k) for k in args.keys() if str(k) not in allowed]
        if unknown:
            raise SecurityBoundaryError(
                f"Tool '{spec.name}' rejected unexpected argument(s): {', '.join(unknown)}."
            )


def build_default_tool_registry(
    *,
    policy: PermissionPolicy,
    input_controller: InputController,
    clipboard: ClipboardController,
    file_manager: ControlledFileManager,
    screen_service: ScreenCaptureService,
    browser_service: BrowserService | None = None,
    connector_registry: ConnectorRegistry | None = None,
) -> ToolRegistry:
    """Construct the centralized Phase 4 tool registry."""
    registry = ToolRegistry()

    # Applications & Windows (UIA / Win32)
    registry.register(
        ToolSpec(
            name="list_running_apps",
            capability=Capability.APP_CONTROL,
            operation="list_running_applications",
            description="List currently open visible Windows applications.",
            allowed_args=("limit",),
            default_target="running_apps",
            handler=lambda args, _t: list_running_applications(limit=int(args.get("limit", 80))),
        )
    )
    registry.register(
        ToolSpec(
            name="list_installed_apps",
            capability=Capability.APP_CONTROL,
            operation="list_installed_applications",
            description="List installed Start Menu applications (read-only).",
            allowed_args=("limit",),
            default_target="installed_apps",
            handler=lambda args, _t: list_installed_applications(limit=int(args.get("limit", 100))),
        )
    )
    registry.register(
        ToolSpec(
            name="open_application",
            capability=Capability.APP_CONTROL,
            operation="open_application",
            description="Launch an authorized non-protected Windows application.",
            required_args=("target",),
            handler=lambda args, _t: open_application(
                str(args["target"]),
                authorized_apps=policy.authorized_apps,
                extra_protected_apps=policy.protected_apps,
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="get_active_window",
            capability=Capability.APP_CONTROL,
            operation="get_active_window",
            description="Identify the currently active foreground window.",
            default_target="active_window",
            handler=lambda _a, _t: get_active_window(),
        )
    )
    registry.register(
        ToolSpec(
            name="switch_window",
            capability=Capability.APP_CONTROL,
            operation="switch_to_window",
            description="Switch focus to an open non-protected window by title.",
            required_args=("title_query",),
            handler=lambda args, _t: switch_to_window(
                str(args["title_query"]),
                extra_protected_apps=policy.protected_apps,
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="read_accessible_elements",
            capability=Capability.APP_CONTROL,
            operation="read_accessible_elements",
            description="Read UI Automation elements from the active or matching window.",
            allowed_args=("title_query", "max_elements"),
            default_target="active_window",
            handler=lambda args, _t: read_accessible_elements(
                str(args["title_query"]) if args.get("title_query") else None,
                max_elements=int(args.get("max_elements", 50)),
                extra_protected_apps=policy.protected_apps,
            ),
        )
    )

    # Screen Capture (MSS)
    registry.register(
        ToolSpec(
            name="capture_screen",
            capability=Capability.SCREEN_CAPTURE,
            operation="capture_full_screen",
            description="Capture a single screenshot of the primary display.",
            allowed_args=("monitor_index",),
            default_target="primary_screen",
            handler=lambda args, _t: screen_service.capture_full_screen(
                monitor_index=int(args.get("monitor_index", 1))
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="capture_active_window",
            capability=Capability.SCREEN_CAPTURE,
            operation="capture_active_window",
            description="Capture a screenshot of the currently active window.",
            default_target="active_window",
            handler=lambda _a, _t: screen_service.capture_active_window(),
        )
    )
    registry.register(
        ToolSpec(
            name="capture_region",
            capability=Capability.SCREEN_CAPTURE,
            operation="capture_region",
            description="Capture a screenshot of a specified screen rectangle.",
            required_args=("left", "top", "width", "height"),
            default_target="screen_region",
            handler=lambda args, _t: screen_service.capture_region(
                int(args["left"]),
                int(args["top"]),
                int(args["width"]),
                int(args["height"]),
            ),
        )
    )

    # Mouse & Keyboard (PyAutoGUI)
    registry.register(
        ToolSpec(
            name="move_mouse",
            capability=Capability.MOUSE_CONTROL,
            operation="move_mouse",
            description="Move the mouse pointer to screen coordinates (x, y).",
            required_args=("x", "y"),
            allowed_args=("duration",),
            default_target="mouse_cursor",
            handler=lambda args, _t: input_controller.move_mouse(
                int(args["x"]),
                int(args["y"]),
                duration=float(args.get("duration", 0.1)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="click_mouse",
            capability=Capability.MOUSE_CONTROL,
            operation="click_mouse",
            description="Click mouse button at current or specified screen coordinates.",
            allowed_args=("x", "y", "button", "clicks"),
            default_target="mouse_cursor",
            handler=lambda args, _t: input_controller.click_mouse(
                int(args["x"]) if "x" in args and args["x"] is not None else None,
                int(args["y"]) if "y" in args and args["y"] is not None else None,
                button=str(args.get("button", "left")),
                clicks=int(args.get("clicks", 1)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="scroll_mouse",
            capability=Capability.MOUSE_CONTROL,
            operation="scroll_mouse",
            description="Scroll vertically by a bounded click count.",
            required_args=("clicks",),
            allowed_args=("x", "y"),
            default_target="mouse_wheel",
            handler=lambda args, _t: input_controller.scroll_mouse(
                int(args["clicks"]),
                x=int(args["x"]) if "x" in args and args["x"] is not None else None,
                y=int(args["y"]) if "y" in args and args["y"] is not None else None,
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="type_text",
            capability=Capability.KEYBOARD_CONTROL,
            operation="type_text",
            description="Type bounded text into the focused window.",
            required_args=("text",),
            default_target="focused_window_input",
            handler=lambda args, token: input_controller.type_text(
                str(args["text"]),
                cancellation_token=token,
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="press_shortcut",
            capability=Capability.KEYBOARD_CONTROL,
            operation="press_shortcut",
            description="Press an allowlisted keyboard shortcut.",
            required_args=("keys",),
            default_target="keyboard_shortcut",
            handler=lambda args, _t: input_controller.press_shortcut(
                list(args["keys"])
                if isinstance(args["keys"], (list, tuple))
                else [part.strip() for part in str(args["keys"]).split("+") if part.strip()]
            ),
        )
    )

    # Clipboard
    registry.register(
        ToolSpec(
            name="read_clipboard",
            capability=Capability.CLIPBOARD_READ,
            operation="read_clipboard",
            description="Read text from the Windows clipboard.",
            default_target="windows_clipboard",
            handler=lambda _a, _t: clipboard.read_text(),
        )
    )
    registry.register(
        ToolSpec(
            name="write_clipboard",
            capability=Capability.CLIPBOARD_WRITE,
            operation="write_clipboard",
            description="Write text to the Windows clipboard.",
            required_args=("text",),
            default_target="windows_clipboard",
            handler=lambda args, _t: clipboard.write_text(str(args["text"])),
        )
    )

    # Controlled File Management
    registry.register(
        ToolSpec(
            name="list_directory",
            capability=Capability.FILES_READ,
            operation="list_directory",
            description="List files and folders inside an authorized directory.",
            required_args=("path",),
            allowed_args=("limit",),
            handler=lambda args, _t: file_manager.list_directory(
                str(args["path"]),
                limit=int(args.get("limit", 200)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="search_files",
            capability=Capability.FILES_READ,
            operation="search_files",
            description="Search files inside an authorized directory by glob pattern.",
            required_args=("path",),
            allowed_args=("pattern", "max_results"),
            handler=lambda args, _t: file_manager.search_files(
                str(args["path"]),
                pattern=str(args.get("pattern", "*")),
                max_results=int(args.get("max_results", 100)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="read_file",
            capability=Capability.FILES_READ,
            operation="read_file",
            description="Read a supported text file inside an authorized directory.",
            required_args=("path",),
            allowed_args=("max_bytes",),
            handler=lambda args, _t: file_manager.read_file(
                str(args["path"]),
                max_bytes=int(args.get("max_bytes", 262144)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="create_file_or_folder",
            capability=Capability.FILES_WRITE,
            operation="create_file_or_folder",
            description="Create a new file or folder inside an authorized directory.",
            required_args=("path",),
            allowed_args=("is_dir", "content", "overwrite"),
            handler=lambda args, _t: file_manager.create_entry(
                str(args["path"]),
                is_dir=bool(args.get("is_dir", False)),
                content=str(args.get("content", "")),
                overwrite=bool(args.get("overwrite", False)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="edit_file",
            capability=Capability.FILES_WRITE,
            operation="edit_file",
            description="Edit an existing authorized text file (requires explicit confirmation).",
            required_args=("path", "content"),
            sensitive_override=SensitiveOperationType.DESTRUCTIVE_FILE,
            handler=lambda args, _t: file_manager.edit_file(
                str(args["path"]),
                content=str(args["content"]),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="rename_or_move_file",
            capability=Capability.FILES_WRITE,
            operation="rename_or_move_file",
            description="Rename or move a file/folder between authorized directories.",
            required_args=("source_path", "dest_path"),
            allowed_args=("overwrite",),
            sensitive_override=SensitiveOperationType.DESTRUCTIVE_FILE,
            handler=lambda args, _t: file_manager.rename_or_move(
                str(args["source_path"]),
                str(args["dest_path"]),
                overwrite=bool(args.get("overwrite", False)),
            ),
        )
    )
    registry.register(
        ToolSpec(
            name="delete_to_recycle_bin",
            capability=Capability.FILES_DELETE,
            operation="delete_to_recycle_bin",
            description="Move an authorized file or folder to the Windows Recycle Bin (explicit confirmation).",
            required_args=("path",),
            sensitive_override=SensitiveOperationType.DESTRUCTIVE_FILE,
            handler=lambda args, _t: file_manager.delete_to_recycle_bin(str(args["path"])),
        )
    )

    if browser_service is not None:
        registry.register(
            ToolSpec(
                name="browser_open_url",
                capability=Capability.BROWSER_AUTOMATION,
                operation="browser_open_url",
                description="Open an HTTP/HTTPS website in an isolated browser session.",
                required_args=("url",),
                handler=lambda args, _t: browser_service.open_url(str(args["url"])),
            )
        )
        registry.register(
            ToolSpec(
                name="browser_get_page_info",
                capability=Capability.BROWSER_AUTOMATION,
                operation="browser_get_page_info",
                description="Read structured title, links, inputs, and text from the active isolated browser page.",
                default_target="browser_page",
                handler=lambda _a, _t: browser_service.get_page_info(),
            )
        )
        registry.register(
            ToolSpec(
                name="browser_click_element",
                capability=Capability.BROWSER_AUTOMATION,
                operation="browser_click_element",
                description="Click an element on the active isolated browser page by selector.",
                required_args=("selector",),
                default_target="browser_page",
                handler=lambda args, _t: browser_service.click_element(str(args["selector"])),
            )
        )
        registry.register(
            ToolSpec(
                name="browser_fill_input",
                capability=Capability.BROWSER_AUTOMATION,
                operation="browser_fill_input",
                description="Fill a form input on the active isolated browser page.",
                required_args=("selector", "value"),
                default_target="browser_page",
                handler=lambda args, _t: browser_service.fill_input(
                    str(args["selector"]), str(args["value"])
                ),
            )
        )
        registry.register(
            ToolSpec(
                name="browser_close",
                capability=Capability.BROWSER_AUTOMATION,
                operation="browser_close",
                description="Close the isolated browser session.",
                default_target="browser_session",
                handler=lambda _a, _t: browser_service.close(),
            )
        )

    if connector_registry is not None:
        register_connector_tools(registry, connector_registry)

    return registry


def register_connector_tools(
    registry: ToolRegistry,
    connector_registry: ConnectorRegistry,
) -> None:
    """Register every application connector action cleanly inside the Pop tool registry."""
    for connector in connector_registry.all():
        for action_spec in connector.supported_actions:
            tool_name = action_spec.action_id
            if registry.get(tool_name) is not None:
                tool_name = f"{connector.connector_id}_{action_spec.action_id}"
            sensitive = action_spec.sensitive_override
            if sensitive is None and action_spec.requires_explicit_confirmation:
                sensitive = SensitiveOperationType.EXTERNAL_MESSAGE

            def _make_handler(conn_ref=connector, act_id=action_spec.action_id):
                return lambda args, _t: conn_ref.execute_action(act_id, args)

            registry.register(
                ToolSpec(
                    name=tool_name,
                    capability=action_spec.required_capability,
                    operation=action_spec.action_id,
                    description=f"[{connector.app_name}] {action_spec.description}",
                    required_args=action_spec.required_args,
                    allowed_args=action_spec.allowed_args,
                    default_target=connector.connector_id,
                    timeout_seconds=action_spec.timeout_seconds,
                    sensitive_override=sensitive,
                    handler=_make_handler(),
                )
            )


def register_phase7_tools(
    registry: ToolRegistry,
    *,
    memory_service: object | None = None,
    universal_search: object | None = None,
    workflow_engine: object | None = None,
    scheduler_service: object | None = None,
) -> None:
    """Register permission-controlled Phase 7 tools for Pop integration."""
    if memory_service is not None:
        registry.register(
            ToolSpec(
                name="memory_retrieve",
                capability=Capability.FILES_READ,
                operation="memory_retrieve",
                description="Retrieve relevant approved local personal memories.",
                required_args=("query",),
                allowed_args=("limit",),
                default_target="personal_memory",
                handler=lambda args, _t: [
                    {
                        "memory_id": m.record.memory_id,
                        "category": m.record.category.value,
                        "title": m.record.title,
                        "content": m.record.content,
                        "score": m.score,
                    }
                    for m in memory_service.retrieve_relevant(  # type: ignore[attr-defined]
                        str(args["query"]), limit=int(args.get("limit", 5))
                    )
                ],
            )
        )
    if universal_search is not None:
        registry.register(
            ToolSpec(
                name="universal_search",
                capability=Capability.FILES_READ,
                operation="universal_search",
                description="Search authorized folders, conversations, task history, workflows, and apps.",
                required_args=("query",),
                allowed_args=("limit", "include_connected_remote"),
                default_target="universal_search",
                handler=lambda args, _t: [
                    {
                        "source": hit.source.value,
                        "title": hit.title,
                        "preview": hit.preview,
                        "location": hit.location,
                    }
                    for hit in universal_search.search(  # type: ignore[attr-defined]
                        str(args["query"]),
                        limit=int(args.get("limit", 15)),
                        include_connected_remote=bool(args.get("include_connected_remote", False)),
                    )
                ],
            )
        )
    if workflow_engine is not None:
        registry.register(
            ToolSpec(
                name="list_saved_workflows",
                capability=Capability.APP_CONTROL,
                operation="list_saved_workflows",
                description="List reusable saved workflows and approval status.",
                default_target="workflows",
                handler=lambda _a, _t: [
                    {
                        "workflow_id": wf.workflow_id,
                        "name": wf.name,
                        "approved": wf.approved,
                        "steps": len(wf.steps),
                    }
                    for wf in workflow_engine.list_workflows()  # type: ignore[attr-defined]
                ],
            )
        )
        registry.register(
            ToolSpec(
                name="run_approved_workflow",
                capability=Capability.APP_CONTROL,
                operation="run_approved_workflow",
                description="Execute a previously approved reusable workflow.",
                required_args=("workflow_id",),
                allowed_args=("variables", "dry_run"),
                handler=lambda args, token: workflow_engine.run_workflow(  # type: ignore[attr-defined]
                    str(args["workflow_id"]),
                    variables=args.get("variables") if isinstance(args.get("variables"), dict) else None,
                    dry_run=bool(args.get("dry_run", False)),
                    cancellation_token=token,
                ),
            )
        )
    if scheduler_service is not None:
        from app.workflows.scheduler import ScheduleFrequency

        registry.register(
            ToolSpec(
                name="request_scheduled_task",
                capability=Capability.SYSTEM_SETTINGS,
                operation="request_scheduled_task",
                description="Create an unapproved schedule draft requiring explicit user authorization in Settings.",
                required_args=("name", "frequency", "run_spec", "action_type"),
                allowed_args=("payload",),
                default_target="scheduler",
                sensitive_override=SensitiveOperationType.SECURITY_SETTING,
                handler=lambda args, _t: scheduler_service.create_schedule(  # type: ignore[attr-defined]
                    name=str(args["name"]),
                    frequency=ScheduleFrequency(str(args["frequency"])),
                    run_spec=str(args["run_spec"]),
                    action_type=str(args["action_type"]),
                    payload=args.get("payload") if isinstance(args.get("payload"), dict) else {},
                    approved=False,
                    enabled=False,
                ),
            )
        )
