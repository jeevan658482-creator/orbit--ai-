"""Post-action result verification and anomaly detection for Pop."""

from __future__ import annotations

from dataclasses import dataclass

from app.agent.contracts import PlannedStep
from app.agent.observation import EnvironmentObservation
from app.automation.executor import ToolExecutionResult


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """Outcome of verifying an executed step against expected effects and desktop state."""

    passed: bool
    summary: str
    recoverable: bool = True
    permission_failure: bool = False
    missing_application: bool = False
    unexpected_window: bool = False


class ResultVerifier:
    """Verifies real tool execution results and checks for desktop anomalies."""

    def verify(
        self,
        *,
        step: PlannedStep,
        execution_result: ToolExecutionResult,
        pre_observation: EnvironmentObservation | None = None,
        post_observation: EnvironmentObservation | None = None,
    ) -> VerificationResult:
        if execution_result.dry_run:
            return VerificationResult(
                passed=False,
                summary=f"Dry-run simulated '{execution_result.tool_name}' (no action executed).",
                recoverable=False,
            )

        if not execution_result.ok:
            err = execution_result.error or "Unknown execution error."
            lowered = err.lower()
            perm_fail = any(
                k in lowered
                for k in ("denied", "not approved", "emergency stop", "protected", "outside authorized", "allowlist", "blocked")
            )
            missing_app = any(
                k in lowered
                for k in ("not found on path", "no visible window matching", "no active foreground window")
            )
            return VerificationResult(
                passed=False,
                summary=err,
                recoverable=not perm_fail and "emergency stop" not in lowered and "cancelled" not in lowered,
                permission_failure=perm_fail,
                missing_application=missing_app,
            )

        # Detect unexpected window focus switches if switching or inspecting a window
        unexpected_window = False
        if (
            pre_observation is not None
            and post_observation is not None
            and pre_observation.active_window is not None
            and post_observation.active_window is not None
            and execution_result.tool_name in {"type_text", "click_mouse", "press_shortcut"}
        ):
            before_proc = pre_observation.active_window.process_name.lower()
            after_proc = post_observation.active_window.process_name.lower()
            if before_proc and after_proc and before_proc != after_proc:
                unexpected_window = True

        if unexpected_window and post_observation is not None and post_observation.active_window is not None:
            return VerificationResult(
                passed=False,
                summary=(
                    f"Unexpected window focus change detected to "
                    f"'{post_observation.active_window.title}' ({post_observation.active_window.process_name})."
                ),
                recoverable=True,
                unexpected_window=True,
            )

        return VerificationResult(
            passed=True,
            summary=f"Verified '{execution_result.tool_name}' ({step.expected_outcome or 'completed'}).",
        )
