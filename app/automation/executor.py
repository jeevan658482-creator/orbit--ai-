"""Brokered tool execution enforcing permissions, boundaries, timeouts, and limits."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from threading import Lock
from typing import Mapping

from app.automation.registry import ToolRegistry, ToolSpec
from app.core.contracts import AssistantMode, CancellationToken
from app.core.lifecycle import EmergencyStopController
from app.permissions.manager import PermissionManager
from app.permissions.models import PermissionDecision, PermissionRequest
from app.security.audit import AuditDecision, AuditLogger
from app.security.boundaries import SecurityBoundaryError
from app.security.classification import ActionPreview, SensitiveOperationType, classify_action


@dataclass(frozen=True, slots=True)
class ExecutionLimits:
    """Session-level safeguards against runaway tool loops."""

    max_actions_per_session: int = 60
    default_timeout_seconds: float = 15.0


@dataclass(frozen=True, slots=True)
class ToolExecutionResult:
    """Structured result returned by BrokeredToolExecutor."""

    ok: bool
    tool_name: str
    dry_run: bool = False
    data: object = None
    error: str = ""
    decision: PermissionDecision | None = None
    action_preview: ActionPreview | None = None


class BrokeredToolExecutor:
    """Single enforcement gate for all Phase 4 computer-control and file tools."""

    def __init__(
        self,
        *,
        registry: ToolRegistry,
        permission_manager: PermissionManager,
        emergency_stop: EmergencyStopController,
        audit_logger: AuditLogger,
        limits: ExecutionLimits | None = None,
    ) -> None:
        self._registry = registry
        self._permissions = permission_manager
        self._emergency_stop = emergency_stop
        self._audit = audit_logger
        self._limits = limits or ExecutionLimits()
        self._session_counts: dict[str, int] = {}
        self._lock = Lock()

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    def _resolve_target(self, spec: ToolSpec, args: Mapping[str, object]) -> str:
        for key in (
            "path",
            "local_path",
            "project_path",
            "destination_path",
            "file_path",
            "workflow_id",
            "query",
            "document_id",
            "spreadsheet_id",
            "presentation_id",
            "to",
            "target",
            "source_path",
            "title_query",
            "url",
            "selector",
        ):
            if key in args and args[key] is not None and str(args[key]).strip():
                return str(args[key]).strip()
        if "x" in args and "y" in args:
            return f"({args['x']}, {args['y']})"
        return spec.default_target

    def preview_action(
        self,
        tool_name: str,
        arguments: Mapping[str, object] | None = None,
    ) -> tuple[ToolSpec, ActionPreview]:
        spec = self._registry.get(tool_name)
        if spec is None:
            raise SecurityBoundaryError(f"Unknown or unapproved tool: '{tool_name}'.")
        args = dict(arguments or {})
        self._registry.validate_arguments(spec, args)
        target = self._resolve_target(spec, args)

        sensitive = spec.sensitive_override
        if spec.name == "create_file_or_folder" and bool(args.get("overwrite", False)):
            sensitive = SensitiveOperationType.DESTRUCTIVE_FILE

        preview = classify_action(
            capability=spec.capability,
            operation=spec.operation,
            target=target,
            data_summary=f"tool={spec.name}, args={sorted(args.keys())}",
            destination="local",
            consequences=spec.description,
            sensitive_override=sensitive,
        )
        return spec, preview

    def execute(
        self,
        *,
        mode: AssistantMode,
        tool_name: str,
        arguments: Mapping[str, object] | None = None,
        task_id: str = "manual_action",
        session_id: str = "pop_session",
        cancellation_token: CancellationToken | None = None,
    ) -> ToolExecutionResult:
        if mode != AssistantMode.POP:
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error="Orbit Chat has no computer-control privileges.",
            )

        if self._emergency_stop.is_engaged:
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error="Emergency stop is engaged; explicit user reset is required.",
            )

        if cancellation_token is not None and cancellation_token.is_cancelled:
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error=f"Action cancelled: {cancellation_token.reason or 'cancelled'}",
            )

        args = dict(arguments or {})
        try:
            spec, preview = self.preview_action(tool_name, args)
        except SecurityBoundaryError as exc:
            return ToolExecutionResult(ok=False, tool_name=tool_name, error=str(exc))

        with self._lock:
            used = self._session_counts.get(session_id, 0)
            if used >= self._limits.max_actions_per_session:
                return ToolExecutionResult(
                    ok=False,
                    tool_name=tool_name,
                    error=(
                        f"Session execution limit reached ({self._limits.max_actions_per_session})."
                    ),
                    action_preview=preview,
                )

        request = PermissionRequest(
            task_id=task_id,
            mode=mode,
            capability=spec.capability,
            action_preview=preview,
            session_id=session_id,
            arguments=args,
        )
        decision = self._permissions.authorize(request, cancellation_token=cancellation_token)
        if decision.dry_run:
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                dry_run=True,
                error=decision.reason,
                decision=decision,
                action_preview=preview,
            )
        if not decision.allowed:
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error=decision.reason,
                decision=decision,
                action_preview=preview,
            )

        recheck = self._permissions.verify_before_execution(
            grant_id=decision.grant_id,
            task_id=task_id,
            capability=spec.capability,
            target=preview.target,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if not recheck.allowed:
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error=recheck.reason,
                decision=recheck,
                action_preview=preview,
            )

        with self._lock:
            self._session_counts[session_id] = self._session_counts.get(session_id, 0) + 1

        timeout = min(spec.timeout_seconds, self._limits.default_timeout_seconds)
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(spec.handler, args, cancellation_token)
            output = future.result(timeout=timeout)
            return ToolExecutionResult(
                ok=True,
                tool_name=tool_name,
                data=output,
                decision=recheck,
                action_preview=preview,
            )
        except FutureTimeoutError:
            if cancellation_token is not None:
                cancellation_token.cancel(f"Tool '{tool_name}' timed out after {timeout}s")
            self._audit.record(
                task_id=task_id,
                capability=spec.capability,
                target=preview.target,
                decision=AuditDecision.FAILED,
                result=f"Tool '{tool_name}' timed out after {timeout}s",
                actor=AssistantMode.POP.value,
            )
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error=f"Tool '{tool_name}' timed out after {timeout:.1f}s.",
                decision=recheck,
                action_preview=preview,
            )
        except Exception as exc:
            self._audit.record(
                task_id=task_id,
                capability=spec.capability,
                target=preview.target,
                decision=AuditDecision.FAILED,
                result=f"Tool '{tool_name}' error: {exc}",
                actor=AssistantMode.POP.value,
            )
            return ToolExecutionResult(
                ok=False,
                tool_name=tool_name,
                error=str(exc),
                decision=recheck,
                action_preview=preview,
            )
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
