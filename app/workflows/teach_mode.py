"""Pop Teach Mode: deliberate, non-hidden workflow demonstration with sensitive-field protection."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from threading import Lock
from typing import Callable
from uuid import uuid4

from app.core.contracts import Capability
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import ProtectedAppGuard, ProtectedPathGuard, SecurityBoundaryError
from app.workflows.models import WorkflowDefinition, WorkflowSource, WorkflowStep


class TeachScope(str, Enum):
    """Permitted demonstration recording scopes."""

    APP_OPEN = "app_open"
    WINDOW_NAV = "window_nav"
    UI_INTERACTIONS = "ui_interactions"
    MOUSE_CLICKS = "mouse_clicks"
    SAFE_SHORTCUTS = "safe_shortcuts"
    FILE_OPERATIONS = "file_operations"
    BROWSER_NAVIGATION = "browser_navigation"
    CONNECTOR_OPERATIONS = "connector_operations"


@dataclass(slots=True)
class TeachRecordedAction:
    """Single user-demonstrated step awaiting review/edit before saving."""

    action_id: str
    scope: TeachScope
    tool_name: str
    arguments: dict[str, object]
    summary: str
    semantic: bool = True
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


_SENSITIVE_FIELD_MARKERS: tuple[str, ...] = (
    "password",
    "passcode",
    "pin",
    "secret",
    "token",
    "api key",
    "otp",
    "verification code",
    "2fa",
    "credit card",
    "cvv",
    "private message",
    "sign in",
    "log in",
)

_SENSITIVE_SHORTCUT_KEYS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("ctrl", "alt", "delete"),
        ("ctrl", "shift", "escape"),
    }
)


class TeachModeService:
    """Deliberate Teach Mode session recorder — never acts as a background keylogger."""

    def __init__(self, *, policy: PermissionPolicy) -> None:
        self._policy = policy
        self._lock = Lock()
        self._active = False
        self._paused = False
        self._pause_reason = ""
        self._authorized_app = ""
        self._permitted_scopes: set[TeachScope] = set()
        self._actions: list[TeachRecordedAction] = []
        self._indicator_listeners: list[Callable[[bool, bool, str], None]] = []

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._active

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def pause_reason(self) -> str:
        with self._lock:
            return self._pause_reason

    @property
    def authorized_app(self) -> str:
        with self._lock:
            return self._authorized_app

    def register_indicator_listener(self, cb: Callable[[bool, bool, str], None]) -> None:
        self._indicator_listeners.append(cb)

    def _notify(self, active: bool, paused: bool, reason: str) -> None:
        for cb in self._indicator_listeners:
            try:
                cb(active, paused, reason)
            except Exception:
                pass

    def start_recording(
        self,
        *,
        authorized_app: str,
        scopes: set[TeachScope] | tuple[TeachScope, ...] | list[TeachScope],
    ) -> None:
        """Start deliberate Teach Mode only after verifying APP_CONTROL permission & non-protected app."""
        if self._policy.get_level(Capability.APP_CONTROL) == PermissionLevel.DENIED:
            raise SecurityBoundaryError(
                "Teach Mode requires App Control permission (currently denied by default)."
            )
        clean_app = authorized_app.strip()
        if not clean_app:
            raise SecurityBoundaryError("Select an authorized target application before starting Teach Mode.")
        ProtectedAppGuard.validate_app_target(
            clean_app,
            authorized_apps=self._policy.authorized_apps or [clean_app],
        )
        scope_set = set(scopes)
        if not scope_set:
            raise SecurityBoundaryError("Select at least one permitted recording scope for Teach Mode.")

        with self._lock:
            self._active = True
            self._paused = False
            self._pause_reason = ""
            self._authorized_app = clean_app
            self._permitted_scopes = scope_set
            self._actions.clear()
        self._notify(True, False, f"Teach Mode recording '{clean_app}' (visible indicator active)")

    def record_action(
        self,
        *,
        scope: TeachScope,
        tool_name: str,
        arguments: dict[str, object],
        summary: str = "",
        active_process: str = "",
        window_title: str = "",
        element_name: str = "",
        is_password_field: bool = False,
    ) -> TeachRecordedAction | None:
        """Record a single approved demonstration step, pausing/skipping on sensitive contexts."""
        with self._lock:
            if not self._active:
                raise RuntimeError("Teach Mode is not active.")
            if scope not in self._permitted_scopes:
                raise SecurityBoundaryError(f"Scope '{scope.value}' is not enabled for this Teach session.")

        # 1. Auto-pause & exclude protected applications
        if active_process.strip():
            proc_key = ProtectedAppGuard.normalize_app_key(active_process)
            if proc_key in ProtectedAppGuard.DEFAULT_PROTECTED_APPS:
                self._pause_internal(f"Auto-paused: protected application '{active_process}' focused.")
                return None

        # 2. Never record passwords, OTPs, private messages, or sensitive UI fields
        context_text = f"{window_title} {element_name} {summary}".lower()
        if is_password_field or any(marker in context_text for marker in _SENSITIVE_FIELD_MARKERS):
            self._pause_internal("Auto-paused: sensitive/credential field excluded from recording.")
            return None

        # 3. Validate shortcuts & file paths
        if scope == TeachScope.SAFE_SHORTCUTS:
            raw_keys = arguments.get("keys") or []
            norm_keys = tuple(str(k).strip().lower() for k in raw_keys) if isinstance(raw_keys, (list, tuple)) else ()
            if norm_keys in _SENSITIVE_SHORTCUT_KEYS:
                self._pause_internal("Auto-paused: sensitive OS shortcut excluded.")
                return None

        if scope == TeachScope.FILE_OPERATIONS and "path" in arguments:
            ProtectedPathGuard.validate_allowed_path(
                str(arguments["path"]),
                allowed_directories=self._policy.allowed_directories,
                extra_protected_folders=self._policy.protected_folders,
            )

        # 4. Prefer semantic actions over raw mouse coordinates whenever UI element info exists
        final_tool = tool_name.strip()
        final_args = dict(arguments)
        semantic = True
        if final_tool == "click_mouse":
            if element_name.strip():
                final_tool = "read_accessible_elements"
                final_args = {"title_query": window_title.strip() or self._authorized_app}
                summary = summary or f"Interact with accessible element '{element_name.strip()}'"
                semantic = True
            else:
                semantic = False

        rec = TeachRecordedAction(
            action_id=f"act_{uuid4().hex[:8]}",
            scope=scope,
            tool_name=final_tool,
            arguments=final_args,
            summary=summary or f"{final_tool}({', '.join(sorted(final_args.keys()))})",
            semantic=semantic,
        )
        with self._lock:
            if self._paused:
                self._paused = False
                self._pause_reason = ""
            self._actions.append(rec)
        self._notify(True, False, f"Recorded {len(self._actions)} step(s)")
        return rec

    def _pause_internal(self, reason: str) -> None:
        with self._lock:
            self._paused = True
            self._pause_reason = reason
        self._notify(True, True, reason)

    def resume_recording(self) -> None:
        with self._lock:
            if not self._active:
                return
            self._paused = False
            self._pause_reason = ""
        self._notify(True, False, f"Resumed Teach Mode for '{self._authorized_app}'")

    def list_actions(self) -> list[TeachRecordedAction]:
        with self._lock:
            return list(self._actions)

    def edit_action(self, action_id: str, *, summary: str | None = None, arguments: dict[str, object] | None = None) -> bool:
        with self._lock:
            for item in self._actions:
                if item.action_id == action_id:
                    if summary is not None:
                        item.summary = summary.strip()
                    if arguments is not None:
                        item.arguments = dict(arguments)
                    return True
        return False

    def delete_action(self, action_id: str) -> bool:
        with self._lock:
            before = len(self._actions)
            self._actions = [a for a in self._actions if a.action_id != action_id]
            return len(self._actions) < before

    def stop_recording(self) -> list[TeachRecordedAction]:
        with self._lock:
            self._active = False
            self._paused = False
            self._pause_reason = ""
            captured = list(self._actions)
        self._notify(False, False, f"Teach Mode stopped ({len(captured)} step(s) captured)")
        return captured

    def build_workflow(
        self,
        *,
        name: str,
        description: str = "",
    ) -> WorkflowDefinition:
        actions = self.list_actions()
        if not actions:
            raise ValueError("Cannot save workflow: no recorded Teach Mode actions exist.")
        steps = tuple(
            WorkflowStep(
                step_id=f"s{idx}",
                title=act.summary[:70],
                tool_name=act.tool_name,
                arguments=dict(act.arguments),
                expected_outcome=act.summary,
            )
            for idx, act in enumerate(actions, start=1)
        )
        return WorkflowDefinition(
            workflow_id=f"wf_{uuid4().hex[:10]}",
            name=name.strip(),
            description=description.strip() or f"Taught workflow for {self._authorized_app or 'Orbit'}",
            source=WorkflowSource.TEACH_MODE,
            approved=False,
            trusted=True,
            steps=steps,
        )
