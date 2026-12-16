"""Task lifecycle, cancellation, and emergency stop controls."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Callable

from app.core.contracts import (
    TERMINAL_TASK_STATES,
    AssistantMode,
    CancellationToken,
    TaskContract,
    TaskState,
)


class LifecycleError(RuntimeError):
    """Raised on invalid task state transitions or blocked lifecycle operations."""


@dataclass(frozen=True, slots=True)
class EmergencyStopState:
    """Snapshot of the emergency stop latch."""

    engaged: bool
    reason: str | None
    engaged_at: datetime | None


class EmergencyStopController:
    """Independent kill switch that halts active work and requires deliberate reset."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._engaged = False
        self._reason: str | None = None
        self._engaged_at: datetime | None = None
        self._tokens: list[CancellationToken] = []
        self._cleanup_hooks: list[Callable[[], None]] = []

    @property
    def is_engaged(self) -> bool:
        with self._lock:
            return self._engaged

    def snapshot(self) -> EmergencyStopState:
        with self._lock:
            return EmergencyStopState(
                engaged=self._engaged,
                reason=self._reason,
                engaged_at=self._engaged_at,
            )

    def register_token(self, token: CancellationToken) -> None:
        """Bind a task cancellation token to the emergency stop controller."""
        engage_reason: str | None = None
        with self._lock:
            if self._engaged:
                engage_reason = self._reason or "Emergency stop engaged"
            else:
                self._tokens.append(token)
        if engage_reason is not None:
            token.cancel(engage_reason)

    def register_cleanup_hook(self, hook: Callable[[], None]) -> None:
        """Register an idempotent hardware/input release hook (e.g., release keys, close streams)."""
        with self._lock:
            self._cleanup_hooks.append(hook)

    def engage(self, reason: str = "User triggered emergency stop") -> None:
        """Engage emergency stop, cancel all registered tasks, and run cleanup hooks."""
        clean_reason = reason.strip() or "User triggered emergency stop"
        with self._lock:
            self._engaged = True
            self._reason = clean_reason
            self._engaged_at = datetime.now(timezone.utc)
            tokens = list(self._tokens)
            self._tokens.clear()
            hooks = list(self._cleanup_hooks)

        errors: list[Exception] = []
        for token in tokens:
            try:
                token.cancel(f"EMERGENCY STOP: {clean_reason}")
            except Exception as exc:  # pragma: no cover - defensive isolation
                errors.append(exc)
        for hook in hooks:
            try:
                hook()
            except Exception as exc:  # pragma: no cover - defensive isolation
                errors.append(exc)
        if errors:
            raise LifecycleError(f"Emergency stop engaged with {len(errors)} cleanup error(s).")

    def reset(self, *, confirmed_by_user: bool) -> None:
        """Require explicit user confirmation to clear an engaged emergency stop."""
        if not confirmed_by_user:
            raise LifecycleError("Emergency stop reset requires explicit user confirmation.")
        with self._lock:
            self._engaged = False
            self._reason = None
            self._engaged_at = None


class TaskLifecycleManager:
    """Coordinates task registration, state transitions, and emergency stop enforcement."""

    def __init__(self, emergency_stop: EmergencyStopController) -> None:
        self._emergency_stop = emergency_stop
        self._tasks: dict[str, TaskContract] = {}
        self._lock = Lock()

    def create_task(self, mode: AssistantMode, goal: str) -> TaskContract:
        if self._emergency_stop.is_engaged:
            raise LifecycleError("Cannot create task while emergency stop is engaged.")
        task = TaskContract(mode=mode, goal=goal)
        with self._lock:
            self._tasks[task.task_id] = task
        self._emergency_stop.register_token(task.cancellation)
        return task

    def get_task(self, task_id: str) -> TaskContract | None:
        with self._lock:
            return self._tasks.get(task_id)

    def transition(self, task_id: str, new_state: TaskState) -> TaskContract:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise LifecycleError(f"Unknown task_id: {task_id}")
            if task.state in TERMINAL_TASK_STATES:
                raise LifecycleError(
                    f"Task {task_id} is in terminal state {task.state.value} and cannot transition."
                )
            if self._emergency_stop.is_engaged and new_state != TaskState.EMERGENCY_STOPPED:
                raise LifecycleError("Emergency stop is engaged; only EMERGENCY_STOPPED allowed.")
            task.state = new_state
            return task

    def cancel_task(self, task_id: str, reason: str = "Cancelled by user") -> TaskContract:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise LifecycleError(f"Unknown task_id: {task_id}")
            if task.state not in TERMINAL_TASK_STATES:
                task.state = TaskState.CANCELLED
        task.cancellation.cancel(reason)
        return task

    def trigger_emergency_stop(self, reason: str = "User triggered emergency stop") -> None:
        with self._lock:
            for task in self._tasks.values():
                if task.state not in TERMINAL_TASK_STATES:
                    task.state = TaskState.EMERGENCY_STOPPED
        self._emergency_stop.engage(reason)
