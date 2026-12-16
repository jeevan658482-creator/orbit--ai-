"""Orbit core contracts, lifecycle management, and lazy bootstrap exports."""

from __future__ import annotations

from typing import Any

from app.core.contracts import (
    AppIdentity,
    AssistantMode,
    CancellationToken,
    Capability,
    TaskContract,
    TaskState,
)
from app.core.lifecycle import (
    EmergencyStopController,
    EmergencyStopState,
    LifecycleError,
    TaskLifecycleManager,
)

__all__ = [
    "AppIdentity",
    "AssistantMode",
    "CancellationToken",
    "Capability",
    "EmergencyStopController",
    "EmergencyStopState",
    "LifecycleError",
    "OrbitContext",
    "TaskContract",
    "TaskLifecycleManager",
    "TaskState",
    "create_application_context",
]


def __getattr__(name: str) -> Any:
    if name in {"OrbitContext", "create_application_context"}:
        from app.core import bootstrap

        return getattr(bootstrap, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
