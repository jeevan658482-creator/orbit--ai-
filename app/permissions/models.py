"""Permission levels, autonomy tiers, grants, and request/response models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Mapping
from uuid import uuid4

from app.core.contracts import AssistantMode, Capability
from app.security.classification import ActionPreview


class PermissionLevel(str, Enum):
    """Per-capability authorization policy levels."""

    DENIED = "denied"
    ASK_EVERY_TIME = "ask_every_time"
    ALLOW_FOR_SESSION = "allow_for_session"
    ALWAYS_ALLOW = "always_allow"


class AutonomyLevel(str, Enum):
    """Agent autonomy tiers."""

    MANUAL = "manual"
    ASSISTED = "assisted"
    AUTONOMOUS_BOUNDED = "autonomous_bounded"


@dataclass(frozen=True, slots=True)
class PermissionRequest:
    """Trusted-UI prompt payload describing a single requested capability action."""

    task_id: str
    mode: AssistantMode
    capability: Capability
    action_preview: ActionPreview
    session_id: str
    arguments: Mapping[str, object] = field(default_factory=dict)
    request_id: str = field(default_factory=lambda: f"req_{uuid4().hex[:12]}")
    requested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True, slots=True)
class ApprovalResponse:
    """Decision returned by a trusted UI confirmation prompt."""

    approved: bool
    grant_level: PermissionLevel = PermissionLevel.DENIED
    approved_by_trusted_ui: bool = False
    expires_at: datetime | None = None
    reason: str = ""


@dataclass(slots=True)
class PermissionGrant:
    """Issued authorization token checked immediately before execution."""

    capability: Capability
    level: PermissionLevel
    scope_target: str
    session_id: str
    one_use: bool
    expires_at: datetime | None = None
    grant_id: str = field(default_factory=lambda: f"grant_{uuid4().hex[:12]}")
    used: bool = False
    revoked: bool = False


@dataclass(frozen=True, slots=True)
class PermissionDecision:
    """Result of evaluating or rechecking a permission request."""

    allowed: bool
    reason: str
    grant_id: str | None = None
    requires_confirmation: bool = False
    dry_run: bool = False
