"""Checkpointing and bounded error recovery for Pop tasks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

from app.agent.contracts import PlannedStep
from app.agent.observation import EnvironmentObservation
from app.agent.planner import AITaskPlanner, PlanningTelemetry
from app.agent.understanding import TaskObjective
from app.agent.capabilities import DetailedModelCapabilities
from app.agent.verifier import VerificationResult
from app.core.contracts import CancellationToken


class RecoveryAction(str, Enum):
    """Recovery decision after a step fails verification."""

    RETRY = "retry"
    REPLAN = "replan"
    STOP_WITH_BLOCKER = "stop_with_blocker"


@dataclass(frozen=True, slots=True)
class TaskCheckpoint:
    """Restorable progress checkpoint saved after each verified step."""

    step_index: int
    completed_step_ids: tuple[str, ...]
    observation_summary: str
    saved_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(frozen=True, slots=True)
class RecoveryDecision:
    """Concrete recovery directive for PopAgentEngine."""

    action: RecoveryAction
    reason: str
    replacement_step: PlannedStep | None = None


class ErrorRecoveryManager:
    """Prevents infinite loops and chooses safe bounded retries or alternative plans."""

    def __init__(self, *, max_retries_per_step: int = 2) -> None:
        self._max_retries = max(0, int(max_retries_per_step))

    def decide(
        self,
        *,
        step: PlannedStep,
        verification: VerificationResult,
        objective: TaskObjective,
        planner: AITaskPlanner | None,
        capabilities: DetailedModelCapabilities,
        observation: EnvironmentObservation | None,
        telemetry: PlanningTelemetry,
        max_ai_requests: int,
        max_tokens: int,
        cancellation_token: CancellationToken | None = None,
    ) -> RecoveryDecision:
        if cancellation_token is not None and cancellation_token.is_cancelled:
            return RecoveryDecision(
                action=RecoveryAction.STOP_WITH_BLOCKER,
                reason=f"Cancelled: {cancellation_token.reason or 'user cancelled'}",
            )

        if verification.permission_failure or not verification.recoverable:
            return RecoveryDecision(
                action=RecoveryAction.STOP_WITH_BLOCKER,
                reason=f"Blocked: {verification.summary}",
            )

        # Retry budget check
        if step.retries < self._max_retries and not verification.missing_application:
            return RecoveryDecision(
                action=RecoveryAction.RETRY,
                reason=f"Retrying step '{step.title}' (attempt {step.retries + 1}/{self._max_retries}) after: {verification.summary}",
            )

        # Try AI replanning if AI provider & budget permit
        if (
            planner is not None
            and capabilities.supports_text_reasoning
            and telemetry.ai_requests < max_ai_requests
            and telemetry.estimated_tokens < max_tokens
        ):
            try:
                alt = planner.replan_after_failure(
                    objective=objective,
                    failed_step=step,
                    error_reason=verification.summary,
                    capabilities=capabilities,
                    observation=observation,
                    telemetry=telemetry,
                    cancellation_token=cancellation_token,
                )
                return RecoveryDecision(
                    action=RecoveryAction.REPLAN,
                    reason=f"Adapted plan with alternative step '{alt.title}' after failure: {verification.summary}",
                    replacement_step=alt,
                )
            except Exception as exc:
                return RecoveryDecision(
                    action=RecoveryAction.STOP_WITH_BLOCKER,
                    reason=f"Step failed ({verification.summary}) and recovery planning failed ({exc}).",
                )

        return RecoveryDecision(
            action=RecoveryAction.STOP_WITH_BLOCKER,
            reason=f"Step failed and retry/recovery limits reached: {verification.summary}",
        )
