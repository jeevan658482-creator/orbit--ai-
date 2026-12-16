"""Centralized fail-closed permission manager for Orbit and Pop."""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Protocol

from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.core.lifecycle import EmergencyStopController
from app.permissions.models import (
    ApprovalResponse,
    AutonomyLevel,
    PermissionDecision,
    PermissionGrant,
    PermissionLevel,
    PermissionRequest,
)
from app.security.audit import AuditDecision, AuditLogger, AuditStorageError
from app.security.boundaries import (
    ProtectedPathGuard,
    PromptInjectionGuard,
    SecurityBoundaryError,
)


class ApprovalPrompt(Protocol):
    """Trusted UI approval prompt boundary. Missing or failing prompts deny access."""

    def request_approval(self, request: PermissionRequest) -> ApprovalResponse:
        """Present action preview to the user and return an explicit approval decision."""


def default_capability_policy() -> dict[Capability, PermissionLevel]:
    """Return a default-deny policy for every sensitive capability."""
    return {capability: PermissionLevel.DENIED for capability in Capability}


class PermissionPolicy:
    """Mutable policy configuration with safe default-deny initialization."""

    def __init__(
        self,
        *,
        autonomy_level: AutonomyLevel = AutonomyLevel.MANUAL,
        dry_run: bool = False,
        capability_levels: dict[Capability, PermissionLevel] | None = None,
    ) -> None:
        self.autonomy_level = autonomy_level
        self.dry_run = dry_run
        self._levels = default_capability_policy()
        if capability_levels:
            for cap, level in capability_levels.items():
                if isinstance(cap, Capability) and isinstance(level, PermissionLevel):
                    self._levels[cap] = level

    def get_level(self, capability: Capability | object) -> PermissionLevel:
        if not isinstance(capability, Capability):
            return PermissionLevel.DENIED
        return self._levels.get(capability, PermissionLevel.DENIED)

    def set_level(self, capability: Capability, level: PermissionLevel) -> None:
        if not isinstance(capability, Capability) or not isinstance(level, PermissionLevel):
            raise ValueError("Invalid capability or permission level.")
        self._levels[capability] = level


_PATH_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.FILES_READ,
        Capability.FILES_WRITE,
        Capability.FILES_DELETE,
    }
)


class PermissionManager:
    """Evaluates, prompts, rechecks, and revokes capabilities fail-closed."""

    def __init__(
        self,
        *,
        policy: PermissionPolicy,
        audit_logger: AuditLogger,
        emergency_stop: EmergencyStopController,
        approval_prompt: ApprovalPrompt | None = None,
    ) -> None:
        self._policy = policy
        self._audit = audit_logger
        self._emergency_stop = emergency_stop
        self._approval_prompt = approval_prompt
        self._grants: dict[str, PermissionGrant] = {}
        self._bound_tokens: dict[str, list[CancellationToken]] = {}
        self._lock = Lock()

    def set_approval_prompt(self, approval_prompt: ApprovalPrompt | None) -> None:
        with self._lock:
            self._approval_prompt = approval_prompt

    def bind_task_token(self, session_id: str, token: CancellationToken) -> None:
        """Associate a task cancellation token with a session so revocation stops work."""
        with self._lock:
            self._bound_tokens.setdefault(session_id, []).append(token)

    def _audit_or_deny(
        self,
        *,
        task_id: str,
        capability: Capability | str,
        target: str,
        decision: AuditDecision,
        result: str,
        actor: str,
    ) -> PermissionDecision | None:
        try:
            self._audit.record(
                task_id=task_id,
                capability=capability,
                target=target,
                decision=decision,
                result=result,
                actor=actor,
            )
            return None
        except AuditStorageError as exc:
            return PermissionDecision(
                allowed=False,
                reason=f"Blocked because required audit logging failed: {exc}",
            )

    def _deny(
        self,
        request: PermissionRequest,
        reason: str,
        *,
        decision: AuditDecision = AuditDecision.DENIED,
        requires_confirmation: bool = False,
    ) -> PermissionDecision:
        audit_fail = self._audit_or_deny(
            task_id=request.task_id,
            capability=request.capability,
            target=request.action_preview.target,
            decision=decision,
            result=reason,
            actor=request.mode.value,
        )
        if audit_fail is not None:
            return audit_fail
        return PermissionDecision(
            allowed=False,
            reason=reason,
            requires_confirmation=requires_confirmation,
            dry_run=self._policy.dry_run,
        )

    def authorize(
        self,
        request: PermissionRequest,
        *,
        cancellation_token: CancellationToken | None = None,
    ) -> PermissionDecision:
        """Evaluate policy, boundaries, and trusted-UI consent for a single request."""
        if request.mode != AssistantMode.POP:
            return self._deny(
                request,
                "Orbit Chat has no autonomous computer-control or capability privileges.",
                decision=AuditDecision.BLOCKED,
            )

        if self._emergency_stop.is_engaged:
            return self._deny(
                request,
                "Emergency stop is engaged.",
                decision=AuditDecision.EMERGENCY_STOPPED,
            )

        if cancellation_token is not None and cancellation_token.is_cancelled:
            return self._deny(
                request,
                f"Task cancelled: {cancellation_token.reason or 'cancelled'}",
                decision=AuditDecision.CANCELLED,
            )

        if not isinstance(request.capability, Capability):
            return self._deny(
                request,
                "Unknown capability denied by default.",
                decision=AuditDecision.BLOCKED,
            )

        try:
            PromptInjectionGuard.validate_action_arguments(request.arguments)
            if request.capability in _PATH_CAPABILITIES:
                ProtectedPathGuard.validate_path(request.action_preview.target)
        except SecurityBoundaryError as exc:
            return self._deny(request, str(exc), decision=AuditDecision.BLOCKED)

        level = self._policy.get_level(request.capability)
        if level == PermissionLevel.DENIED:
            return self._deny(
                request,
                f"Capability '{request.capability.value}' is denied by policy.",
            )

        if self._policy.dry_run:
            reason = f"Dry-run mode simulated check for '{request.capability.value}'."
            audit_fail = self._audit_or_deny(
                task_id=request.task_id,
                capability=request.capability,
                target=request.action_preview.target,
                decision=AuditDecision.BLOCKED,
                result=reason,
                actor=request.mode.value,
            )
            if audit_fail is not None:
                return audit_fail
            return PermissionDecision(allowed=False, reason=reason, dry_run=True)

        needs_prompt = (
            level == PermissionLevel.ASK_EVERY_TIME
            or request.action_preview.requires_explicit_confirmation
        )

        if not needs_prompt:
            existing = self._find_reusable_grant(request)
            if existing is not None:
                audit_fail = self._audit_or_deny(
                    task_id=request.task_id,
                    capability=request.capability,
                    target=request.action_preview.target,
                    decision=AuditDecision.APPROVED,
                    result=f"Reused {existing.level.value} grant {existing.grant_id}",
                    actor=request.mode.value,
                )
                if audit_fail is not None:
                    return audit_fail
                return PermissionDecision(
                    allowed=True,
                    reason="Authorized by active policy grant.",
                    grant_id=existing.grant_id,
                )

        if self._approval_prompt is None:
            return self._deny(
                request,
                "Trusted approval UI is unavailable; failing closed.",
                requires_confirmation=True,
            )

        try:
            response = self._approval_prompt.request_approval(request)
        except Exception as exc:
            return self._deny(
                request,
                f"Approval UI error ({exc}); failing closed.",
                requires_confirmation=True,
            )

        if not response.approved or not response.approved_by_trusted_ui:
            return self._deny(
                request,
                response.reason or "User did not approve the request in trusted UI.",
                requires_confirmation=True,
            )

        if response.expires_at is not None and response.expires_at <= datetime.now(timezone.utc):
            return self._deny(request, "Approval grant already expired.")

        one_use = (
            request.action_preview.requires_explicit_confirmation
            or response.grant_level == PermissionLevel.ASK_EVERY_TIME
            or level == PermissionLevel.ASK_EVERY_TIME
        )
        grant = PermissionGrant(
            capability=request.capability,
            level=PermissionLevel.ASK_EVERY_TIME if one_use else response.grant_level,
            scope_target=request.action_preview.target,
            session_id=request.session_id,
            one_use=one_use,
            expires_at=response.expires_at,
        )
        with self._lock:
            self._grants[grant.grant_id] = grant

        audit_fail = self._audit_or_deny(
            task_id=request.task_id,
            capability=request.capability,
            target=request.action_preview.target,
            decision=AuditDecision.APPROVED,
            result=f"Approved grant {grant.grant_id} (one_use={one_use})",
            actor=request.mode.value,
        )
        if audit_fail is not None:
            self.revoke_grant(grant.grant_id, reason="Audit failure after approval")
            return audit_fail

        return PermissionDecision(
            allowed=True,
            reason="Approved in trusted UI.",
            grant_id=grant.grant_id,
        )

    def _find_reusable_grant(self, request: PermissionRequest) -> PermissionGrant | None:
        now = datetime.now(timezone.utc)
        with self._lock:
            for grant in self._grants.values():
                if grant.revoked or grant.one_use:
                    continue
                if grant.capability != request.capability:
                    continue
                if grant.scope_target != request.action_preview.target:
                    continue
                if grant.level == PermissionLevel.ALLOW_FOR_SESSION and grant.session_id != request.session_id:
                    continue
                if grant.expires_at is not None and grant.expires_at <= now:
                    continue
                return grant
        return None

    def verify_before_execution(
        self,
        *,
        grant_id: str | None,
        task_id: str,
        capability: Capability,
        target: str,
        session_id: str,
        cancellation_token: CancellationToken | None = None,
    ) -> PermissionDecision:
        """Recheck grant validity, scope, cancellation, and emergency stop right before execution."""
        if self._emergency_stop.is_engaged:
            self._audit_or_deny(
                task_id=task_id,
                capability=capability,
                target=target,
                decision=AuditDecision.EMERGENCY_STOPPED,
                result="Blocked immediately before execution due to emergency stop.",
                actor=AssistantMode.POP.value,
            )
            return PermissionDecision(allowed=False, reason="Emergency stop is engaged.")

        if cancellation_token is not None and cancellation_token.is_cancelled:
            self._audit_or_deny(
                task_id=task_id,
                capability=capability,
                target=target,
                decision=AuditDecision.CANCELLED,
                result="Blocked immediately before execution due to task cancellation.",
                actor=AssistantMode.POP.value,
            )
            return PermissionDecision(allowed=False, reason="Task is cancelled.")

        if not grant_id:
            return PermissionDecision(allowed=False, reason="Missing permission grant ID.")

        now = datetime.now(timezone.utc)
        with self._lock:
            grant = self._grants.get(grant_id)
            if grant is None:
                return PermissionDecision(allowed=False, reason="Unknown permission grant.")
            if grant.revoked:
                return PermissionDecision(allowed=False, reason="Permission grant was revoked.")
            if grant.capability != capability:
                return PermissionDecision(allowed=False, reason="Capability mismatch on grant.")
            if grant.scope_target != target:
                return PermissionDecision(allowed=False, reason="Target mismatch on grant.")
            if grant.session_id != session_id and grant.level != PermissionLevel.ALWAYS_ALLOW:
                return PermissionDecision(allowed=False, reason="Session mismatch on grant.")
            if grant.expires_at is not None and grant.expires_at <= now:
                return PermissionDecision(allowed=False, reason="Permission grant expired.")
            if grant.one_use and grant.used:
                return PermissionDecision(allowed=False, reason="One-use grant already consumed.")
            if grant.one_use:
                grant.used = True

        audit_fail = self._audit_or_deny(
            task_id=task_id,
            capability=capability,
            target=target,
            decision=AuditDecision.EXECUTED,
            result=f"Pre-execution check passed for {grant_id}",
            actor=AssistantMode.POP.value,
        )
        if audit_fail is not None:
            return audit_fail
        return PermissionDecision(allowed=True, reason="Pre-execution check passed.", grant_id=grant_id)

    def revoke_grant(self, grant_id: str, *, reason: str = "Revoked by user") -> None:
        with self._lock:
            grant = self._grants.get(grant_id)
            if grant is None:
                return
            grant.revoked = True
        self._audit_or_deny(
            task_id="revocation",
            capability=grant.capability,
            target=grant.scope_target,
            decision=AuditDecision.REVOKED,
            result=reason,
            actor="user",
        )

    def revoke_capability(self, capability: Capability, *, reason: str = "Capability revoked") -> None:
        self._policy.set_level(capability, PermissionLevel.DENIED)
        affected_sessions: set[str] = set()
        with self._lock:
            for grant in self._grants.values():
                if grant.capability == capability and not grant.revoked:
                    grant.revoked = True
                    affected_sessions.add(grant.session_id)
            tokens = [
                token
                for sid in affected_sessions
                for token in self._bound_tokens.get(sid, [])
            ]
        for token in tokens:
            token.cancel(reason)
        self._audit_or_deny(
            task_id="revocation",
            capability=capability,
            target="*",
            decision=AuditDecision.REVOKED,
            result=reason,
            actor="user",
        )

    def revoke_all(self, *, reason: str = "All permissions revoked") -> None:
        for cap in Capability:
            self._policy.set_level(cap, PermissionLevel.DENIED)
        with self._lock:
            for grant in self._grants.values():
                grant.revoked = True
            tokens = [token for items in self._bound_tokens.values() for token in items]
        for token in tokens:
            token.cancel(reason)
        self._audit_or_deny(
            task_id="revocation",
            capability="all",
            target="*",
            decision=AuditDecision.REVOKED,
            result=reason,
            actor="user",
        )
