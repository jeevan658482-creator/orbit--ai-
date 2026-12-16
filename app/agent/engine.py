"""Autonomous Pop Agent execution engine coordinating planning, permissions, observation, and recovery."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from threading import Event
from typing import Callable

from app.agent.capabilities import DetailedModelCapabilities, detect_detailed_capabilities
from app.agent.contracts import AgentExecutionLimits, PlannedStep, StepStatus, TaskPlan
from app.agent.evaluator import PermissionEvaluator
from app.agent.observation import EnvironmentObservation, EnvironmentObserver
from app.agent.planner import AITaskPlanner, PlanningTelemetry
from app.agent.profiles import AgentProfile, AgentProfileRegistry
from app.agent.recovery import ErrorRecoveryManager, RecoveryAction, TaskCheckpoint
from app.agent.selector import ToolSelectionError, ToolSelector
from app.agent.understanding import ObjectiveAnalyzer, TaskObjective
from app.agent.verifier import ResultVerifier
from app.automation.executor import BrokeredToolExecutor
from app.core.contracts import AssistantMode, CancellationToken, TaskContract, TaskState
from app.core.lifecycle import EmergencyStopController, TaskLifecycleManager
from app.memory.personal_memory import PersonalMemoryService
from app.memory.storage import LocalStorage
from app.models.contracts import ModelDescriptor, ModelGenerationConfig
from app.models.http_transport import is_loopback_url
from app.permissions.manager import PermissionManager
from app.permissions.models import PermissionLevel
from app.security.boundaries import TrustSource, UntrustedContent


@dataclass(slots=True)
class AgentRunReport:
    """Complete execution outcome persisted to SQLite task_runs and shown in Pop UI."""

    task_id: str
    instruction: str
    status: TaskState
    autonomy_mode: str
    model_id: str
    plan: TaskPlan | None
    completed_steps: list[str] = field(default_factory=list)
    approved_actions: list[str] = field(default_factory=list)
    error_summary: str = ""
    duration_seconds: float = 0.0
    final_summary: str = ""
    checkpoints: list[TaskCheckpoint] = field(default_factory=list)
    ai_requests_used: int = 0
    tokens_used: int = 0


@dataclass(slots=True)
class AgentCallbacks:
    """Optional progress and state callbacks for UI or test observers."""

    on_status: Callable[[str], None] | None = None
    on_plan_ready: Callable[[TaskPlan], None] | None = None
    on_step_started: Callable[[int, PlannedStep], None] | None = None
    on_step_finished: Callable[[int, PlannedStep], None] | None = None


class PopAgentEngine:
    """Executes the full Pop reasoning, permissioned execution, observation, and recovery loop."""

    def __init__(
        self,
        *,
        lifecycle: TaskLifecycleManager,
        emergency_stop: EmergencyStopController,
        permission_manager: PermissionManager,
        tool_executor: BrokeredToolExecutor,
        planner: AITaskPlanner,
        storage: LocalStorage | None = None,
        limits: AgentExecutionLimits | None = None,
        memory_service: PersonalMemoryService | None = None,
        profile_registry: AgentProfileRegistry | None = None,
    ) -> None:
        self._lifecycle = lifecycle
        self._emergency_stop = emergency_stop
        self._permissions = permission_manager
        self._executor = tool_executor
        self._planner = planner
        self._storage = storage
        self._limits = limits or AgentExecutionLimits()
        self._memory = memory_service
        self._profiles = profile_registry or AgentProfileRegistry()
        self._active_profile_id: str = "general"

        self._analyzer = ObjectiveAnalyzer()
        self._observer = EnvironmentObserver(tool_executor)
        self._selector = ToolSelector(tool_executor.registry)
        self._evaluator = PermissionEvaluator(permission_manager)
        self._verifier = ResultVerifier()
        self._recovery = ErrorRecoveryManager(max_retries_per_step=self._limits.max_retries_per_step)

    @property
    def limits(self) -> AgentExecutionLimits:
        return self._limits

    @property
    def active_profile_id(self) -> str:
        return self._active_profile_id

    def set_active_profile(self, profile_id: str) -> AgentProfile:
        profile = self._profiles.get(profile_id)
        self._active_profile_id = profile.profile_id
        return profile

    def current_profile(self) -> AgentProfile:
        return self._profiles.get(self._active_profile_id)

    def prepare_plan(
        self,
        instruction: str,
        *,
        task: TaskContract,
        session_id: str,
        model_config: ModelGenerationConfig,
        model_descriptor: ModelDescriptor | None = None,
        external_context: tuple[UntrustedContent, ...] = (),
        observe_environment: bool = False,
        telemetry: PlanningTelemetry | None = None,
        profile_id: str | None = None,
    ) -> tuple[TaskObjective, TaskPlan, DetailedModelCapabilities]:
        """Step 1-3: Understand objective, inject approved memory/profile context, and generate plan."""
        profile = self._profiles.get(profile_id or self._active_profile_id)
        merged_context = list(external_context)
        if self._memory is not None and self._memory.enabled:
            is_cloud = not is_loopback_url(model_config.endpoint)
            mem_block = self._memory.format_context_block(
                instruction,
                limit=5,
                is_cloud_provider=is_cloud,
            )
            if mem_block:
                merged_context.append(
                    UntrustedContent(
                        source=TrustSource.DOCUMENT,
                        content=mem_block,
                        origin="personal_memory",
                    )
                )

        effective_instruction = (
            f"{instruction.strip()}\n[Active Pop Profile: {profile.name} — {profile.system_instructions}]"
            if profile.profile_id != "general"
            else instruction
        )
        objective = self._analyzer.analyze(effective_instruction, external_context=tuple(merged_context))
        caps = detect_detailed_capabilities(
            provider_id=model_config.provider_id,
            model_id=model_config.model,
            descriptor=model_descriptor,
        )
        obs: EnvironmentObservation | None = None
        if observe_environment:
            obs = self._observer.observe(
                task_id=task.task_id,
                session_id=session_id,
                include_accessibility=False,
                include_browser=False,
                include_screen=False,
                cancellation_token=task.cancellation,
            )

        plan = self._planner.create_plan(
            objective,
            capabilities=caps,
            observation=obs,
            telemetry=telemetry,
            cancellation_token=task.cancellation,
        )
        return objective, plan, caps

    def run_plan(
        self,
        *,
        task: TaskContract,
        objective: TaskObjective,
        plan: TaskPlan,
        capabilities: DetailedModelCapabilities,
        session_id: str,
        pause_event: Event | None = None,
        telemetry: PlanningTelemetry | None = None,
        callbacks: AgentCallbacks | None = None,
        start_step_index: int = 0,
    ) -> AgentRunReport:
        """Execute a reviewed/generated TaskPlan through centralized security and recovery."""
        started_at = time.monotonic()
        tel = telemetry or PlanningTelemetry()
        cb = callbacks or AgentCallbacks()
        checkpoints: list[TaskCheckpoint] = []
        completed_steps: list[str] = []
        approved_actions: list[str] = []
        previous_results: list[dict[str, object]] = []
        actions_executed = 0
        error_summary = ""
        final_status = TaskState.COMPLETED

        if cb.on_plan_ready is not None:
            cb.on_plan_ready(plan)

        try:
            self._lifecycle.transition(task.task_id, TaskState.RUNNING)
        except Exception:
            pass

        steps = list(plan.steps)
        idx = max(0, int(start_step_index))
        while idx < len(steps):
            step = steps[idx]

            # Pause gate (cooperative wait while paused, interrupted immediately on cancel/emergency stop)
            while pause_event is not None and not pause_event.is_set():
                if self._emergency_stop.is_engaged or task.cancellation.is_cancelled:
                    break
                time.sleep(0.05)

            if self._emergency_stop.is_engaged:
                final_status = TaskState.EMERGENCY_STOPPED
                error_summary = "Emergency stop engaged during execution."
                step.status = StepStatus.CANCELLED
                break

            if task.cancellation.is_cancelled:
                final_status = TaskState.CANCELLED
                error_summary = task.cancellation.reason or "Task cancelled by user."
                step.status = StepStatus.CANCELLED
                break

            elapsed = time.monotonic() - started_at
            if elapsed > self._limits.max_task_duration_seconds:
                final_status = TaskState.FAILED
                error_summary = (
                    f"Task duration limit ({self._limits.max_task_duration_seconds:.0f}s) exceeded."
                )
                step.status = StepStatus.BLOCKED
                break

            if actions_executed >= self._limits.max_actions_per_task:
                final_status = TaskState.FAILED
                error_summary = (
                    f"Maximum actions per task limit ({self._limits.max_actions_per_task}) reached."
                )
                step.status = StepStatus.BLOCKED
                break

            if tel.ai_requests > self._limits.max_ai_requests:
                final_status = TaskState.FAILED
                error_summary = f"Maximum AI requests limit ({self._limits.max_ai_requests}) reached."
                step.status = StepStatus.BLOCKED
                break

            if tel.estimated_tokens > self._limits.max_tokens_budget:
                final_status = TaskState.FAILED
                error_summary = f"Maximum token budget ({self._limits.max_tokens_budget}) reached."
                step.status = StepStatus.BLOCKED
                break

            step.status = StepStatus.RUNNING
            if cb.on_step_started is not None:
                cb.on_step_started(idx, step)
            if cb.on_status is not None:
                cb.on_status(f"Step {idx + 1}/{len(steps)}: {step.title}")

            # Tool Selection & Schema Validation
            try:
                selected = self._selector.select_for_step(step, model_capabilities=capabilities)
            except ToolSelectionError as exc:
                step.status = StepStatus.BLOCKED
                step.result_summary = str(exc)
                final_status = TaskState.FAILED
                error_summary = str(exc)
                if cb.on_step_finished is not None:
                    cb.on_step_finished(idx, step)
                break

            # Autonomy & Permission Evaluation
            perm_eval = self._evaluator.evaluate(step, selected.spec)
            if not perm_eval.allowed_to_attempt:
                step.status = StepStatus.BLOCKED
                step.result_summary = perm_eval.reason
                final_status = TaskState.FAILED
                error_summary = perm_eval.reason
                if cb.on_step_finished is not None:
                    cb.on_step_finished(idx, step)
                break

            # In Manual mode, ensure one-use prompt even if policy was broader.
            restore_level: PermissionLevel | None = None
            if perm_eval.requires_confirmation and self._permissions.policy.get_level(selected.spec.capability) != PermissionLevel.ASK_EVERY_TIME:
                restore_level = self._permissions.policy.get_level(selected.spec.capability)
                self._permissions.policy.set_level(selected.spec.capability, PermissionLevel.ASK_EVERY_TIME)

            pre_obs: EnvironmentObservation | None = None
            if selected.spec.name in {"type_text", "click_mouse", "press_shortcut"}:
                pre_obs = self._observer.observe(
                    task_id=task.task_id,
                    session_id=session_id,
                    include_accessibility=False,
                    include_browser=False,
                    include_screen=False,
                    cancellation_token=task.cancellation,
                )

            try:
                exec_res = self._executor.execute(
                    mode=AssistantMode.POP,
                    tool_name=selected.spec.name,
                    arguments=selected.arguments,
                    task_id=task.task_id,
                    session_id=session_id,
                    cancellation_token=task.cancellation,
                )
            finally:
                if restore_level is not None and self._permissions.policy.get_level(selected.spec.capability) == PermissionLevel.ASK_EVERY_TIME:
                    self._permissions.policy.set_level(selected.spec.capability, restore_level)

            actions_executed += 1

            post_obs: EnvironmentObservation | None = None
            if exec_res.ok and selected.spec.name in {"type_text", "click_mouse", "press_shortcut", "switch_window"}:
                post_obs = self._observer.observe(
                    task_id=task.task_id,
                    session_id=session_id,
                    include_accessibility=False,
                    include_browser=False,
                    include_screen=False,
                    cancellation_token=task.cancellation,
                )

            verification = self._verifier.verify(
                step=step,
                execution_result=exec_res,
                pre_observation=pre_obs,
                post_observation=post_obs,
            )

            if verification.passed:
                step.status = StepStatus.COMPLETED
                step.result_summary = verification.summary
                completed_steps.append(f"{step.step_id}: {step.title}")
                approved_actions.append(f"{selected.spec.name} ({selected.spec.capability.value})")
                previous_results.append(
                    {"step": step.step_id, "tool": selected.spec.name, "ok": True, "summary": verification.summary}
                )
                checkpoints.append(
                    TaskCheckpoint(
                        step_index=idx,
                        completed_step_ids=tuple(completed_steps),
                        observation_summary=verification.summary,
                    )
                )
                if cb.on_step_finished is not None:
                    cb.on_step_finished(idx, step)
                idx += 1
                continue

            # Step failed verification -> attempt bounded recovery
            step.result_summary = verification.summary
            previous_results.append(
                {"step": step.step_id, "tool": selected.spec.name, "ok": False, "error": verification.summary}
            )
            rec = self._recovery.decide(
                step=step,
                verification=verification,
                objective=objective,
                planner=self._planner,
                capabilities=capabilities,
                observation=post_obs or pre_obs,
                telemetry=tel,
                max_ai_requests=self._limits.max_ai_requests,
                max_tokens=self._limits.max_tokens_budget,
                cancellation_token=task.cancellation,
            )

            if rec.action == RecoveryAction.RETRY:
                step.retries += 1
                if cb.on_status is not None:
                    cb.on_status(rec.reason)
                continue

            if rec.action == RecoveryAction.REPLAN and rec.replacement_step is not None:
                steps[idx] = rec.replacement_step
                plan.steps = list(steps)
                if cb.on_plan_ready is not None:
                    cb.on_plan_ready(plan)
                if cb.on_status is not None:
                    cb.on_status(rec.reason)
                continue

            step.status = StepStatus.FAILED
            final_status = (
                TaskState.EMERGENCY_STOPPED
                if self._emergency_stop.is_engaged
                else (TaskState.CANCELLED if task.cancellation.is_cancelled else TaskState.FAILED)
            )
            error_summary = rec.reason
            if cb.on_step_finished is not None:
                cb.on_step_finished(idx, step)
            break

        duration = round(time.monotonic() - started_at, 3)
        if final_status == TaskState.COMPLETED:
            summary = f"Completed {len(completed_steps)}/{len(steps)} step(s) in {duration:.2f}s."
        else:
            summary = f"Stopped ({final_status.value}) after {len(completed_steps)}/{len(steps)} step(s): {error_summary}"

        try:
            self._lifecycle.transition(task.task_id, final_status)
        except Exception:
            pass

        report = AgentRunReport(
            task_id=task.task_id,
            instruction=objective.raw_instruction,
            status=final_status,
            autonomy_mode=self._permissions.policy.autonomy_level.value,
            model_id=capabilities.model_id or "none",
            plan=plan,
            completed_steps=completed_steps,
            approved_actions=approved_actions,
            error_summary=error_summary,
            duration_seconds=duration,
            final_summary=summary,
            checkpoints=checkpoints,
            ai_requests_used=tel.ai_requests,
            tokens_used=tel.estimated_tokens,
        )
        self._persist_report(report)
        return report

    def _persist_report(self, report: AgentRunReport) -> None:
        if self._storage is None:
            return
        plan_payload: list[dict[str, object]] = []
        if report.plan is not None:
            for s in report.plan.steps:
                plan_payload.append(
                    {
                        "step_id": s.step_id,
                        "title": s.title,
                        "tool": s.tool_call.tool_name if s.tool_call else None,
                        "status": s.status.value,
                        "result_summary": s.result_summary,
                    }
                )
        self._storage.save_task_run(
            task_id=report.task_id,
            instruction=report.instruction,
            plan_steps=plan_payload,
            status=report.status.value,
            autonomy_mode=report.autonomy_mode,
            model_id=report.model_id,
            approved_actions=report.approved_actions,
            completed_actions=report.completed_steps,
            error_summary=report.error_summary,
            duration_seconds=report.duration_seconds,
            final_result=report.final_summary,
        )
