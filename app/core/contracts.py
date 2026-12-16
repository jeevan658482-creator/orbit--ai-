"""Core domain contracts, identifiers, and cancellation primitives for Orbit."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from threading import Lock
from typing import Callable
from uuid import uuid4


class AssistantMode(str, Enum):
    """Top-level assistant operating modes with strict privilege separation."""

    CHAT = "orbit_chat"
    POP = "pop_agent"


class TaskState(str, Enum):
    """Lifecycle states for a Pop or Chat task."""

    CREATED = "created"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    EMERGENCY_STOPPED = "emergency_stopped"
    COMPLETED = "completed"
    FAILED = "failed"


class Capability(str, Enum):
    """Capabilities governed by the centralized permission manager."""

    SCREEN_CAPTURE = "screen_capture"
    MICROPHONE = "microphone"
    CAMERA = "camera"
    MOUSE_CONTROL = "mouse_control"
    KEYBOARD_CONTROL = "keyboard_control"
    CLIPBOARD_READ = "clipboard_read"
    CLIPBOARD_WRITE = "clipboard_write"
    FILES_READ = "files_read"
    FILES_WRITE = "files_write"
    FILES_DELETE = "files_delete"
    APP_CONTROL = "app_control"
    BROWSER_AUTOMATION = "browser_automation"
    SHELL_COMMAND = "shell_command"
    SYSTEM_SETTINGS = "system_settings"
    NETWORK_REQUEST = "network_request"
    EXTERNAL_INTEGRATIONS = "external_integrations"
    EXTERNAL_SEND = "external_send"
    SOFTWARE_INSTALL = "software_install"
    PAYMENT_ACTION = "payment_action"


TERMINAL_TASK_STATES: frozenset[TaskState] = frozenset(
    {
        TaskState.CANCELLED,
        TaskState.EMERGENCY_STOPPED,
        TaskState.COMPLETED,
        TaskState.FAILED,
    }
)


@dataclass(frozen=True, slots=True)
class AppIdentity:
    """Static product identity for Orbit."""

    name: str = "Orbit"
    agent_name: str = "Pop"
    chat_name: str = "Orbit Chat"
    tagline: str = "Think with Orbit. Act with Pop."
    version: str = "0.1.0"
    repository_url: str = "https://github.com/jeevan658482-creator/orbit--ai-"


class CancellationToken:
    """Thread-safe cooperative and immediate cancellation signal."""

    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        self._lock = Lock()
        self._cancelled = False
        self._reason: str | None = None
        self._callbacks: list[Callable[[str], None]] = []

    @property
    def is_cancelled(self) -> bool:
        with self._lock:
            return self._cancelled

    @property
    def reason(self) -> str | None:
        with self._lock:
            return self._reason

    def register_callback(self, callback: Callable[[str], None]) -> None:
        """Register a cleanup hook invoked immediately upon cancellation."""
        should_invoke = False
        reason_text = ""
        with self._lock:
            if self._cancelled:
                should_invoke = True
                reason_text = self._reason or "cancelled"
            else:
                self._callbacks.append(callback)
        if should_invoke:
            callback(reason_text)

    def cancel(self, reason: str = "Cancelled by user") -> None:
        """Mark the token cancelled and notify registered cleanup callbacks."""
        callbacks: list[Callable[[str], None]] = []
        with self._lock:
            if self._cancelled:
                return
            self._cancelled = True
            self._reason = reason.strip() or "Cancelled by user"
            callbacks = list(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            callback(self._reason or "Cancelled by user")


@dataclass(slots=True)
class TaskContract:
    """Immutable-identity task record tracked through lifecycle and auditing."""

    mode: AssistantMode
    goal: str
    task_id: str = field(default_factory=lambda: f"task_{uuid4().hex[:12]}")
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    state: TaskState = TaskState.CREATED
    cancellation: CancellationToken = field(init=False)

    def __post_init__(self) -> None:
        self.goal = self.goal.strip()
        if not self.goal:
            raise ValueError("Task goal must not be empty.")
        self.cancellation = CancellationToken(self.task_id)
