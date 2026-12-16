"""Typed contracts for Pop Agent reasoning, planning, tool calls, and checkpoints."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping, Protocol, Sequence
from uuid import uuid4

from app.core.contracts import CancellationToken, Capability
from app.models.contracts import ModelDescriptor
from app.security.boundaries import PromptInjectionGuard


class StepStatus(str, Enum):
    """Execution status of an individual planned step."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class ModelCapabilities:
    """Detected model capabilities for Pop reasoning and multimodal routing."""

    supports_tools: bool = False
    supports_vision: bool = False
    supports_structured_output: bool = False
    context_window: int | None = None


def detect_model_capabilities(model: ModelDescriptor | None) -> ModelCapabilities:
    """Inspect a ModelDescriptor and report detected Pop readiness flags."""
    if model is None:
        return ModelCapabilities()
    return ModelCapabilities(
        supports_tools=model.supports_tools,
        supports_vision=model.supports_vision,
        supports_structured_output=model.supports_tools,
        context_window=model.context_window,
    )


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """Schema describing a permission-gated Pop tool."""

    name: str
    description: str
    required_capability: Capability
    parameters_schema: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StructuredToolCall:
    """Typed, boundary-validated tool invocation proposal."""

    tool_name: str
    required_capability: Capability
    arguments: Mapping[str, object] = field(default_factory=dict)
    rationale: str = ""
    call_id: str = field(default_factory=lambda: f"call_{uuid4().hex[:10]}")

    def __post_init__(self) -> None:
        if not self.tool_name.strip():
            raise ValueError("tool_name must not be empty.")
        PromptInjectionGuard.validate_action_arguments(self.arguments)


@dataclass(slots=True)
class PlannedStep:
    """Single step proposed by a Pop planner with mutable execution tracking."""

    step_id: str
    title: str
    description: str
    tool_call: StructuredToolCall | None = None
    requires_approval: bool = True
    expected_outcome: str = ""
    status: StepStatus = StepStatus.PENDING
    result_summary: str = ""
    retries: int = 0


@dataclass(slots=True)
class TaskPlan:
    """Structured task plan produced for user review and bounded Pop execution."""

    goal: str
    steps: tuple[PlannedStep, ...] | list[PlannedStep]
    reasoning_summary: str
    model_capabilities: ModelCapabilities = field(default_factory=ModelCapabilities)
    plan_id: str = field(default_factory=lambda: f"plan_{uuid4().hex[:10]}")
    executable_in_current_phase: bool = False


class AgentPlanner(Protocol):
    """Protocol for Pop task planners."""

    def create_plan(
        self,
        goal: str,
        *,
        available_tools: Sequence[ToolDefinition],
        model_capabilities: ModelCapabilities,
        cancellation_token: CancellationToken | None = None,
    ) -> TaskPlan:
        """Produce a structured TaskPlan from user intent."""


class Phase3PlanningFoundation:
    """Legacy read-only planning stub retained for Phase 3 compatibility tests."""

    def create_plan(
        self,
        goal: str,
        *,
        available_tools: Sequence[ToolDefinition],
        model_capabilities: ModelCapabilities,
        cancellation_token: CancellationToken | None = None,
    ) -> TaskPlan:
        if cancellation_token is not None and cancellation_token.is_cancelled:
            raise RuntimeError("Planning cancelled.")
        clean_goal = goal.strip()
        if not clean_goal:
            raise ValueError("Goal must not be empty.")

        steps = (
            PlannedStep(
                step_id="step_1",
                title="Analyze goal and model capabilities",
                description=(
                    f"Model tools={model_capabilities.supports_tools}, "
                    f"vision={model_capabilities.supports_vision}; "
                    f"{len(available_tools)} tool schema(s) registered."
                ),
                tool_call=None,
                requires_approval=True,
            ),
            PlannedStep(
                step_id="step_2",
                title="Await Phase 4-5 permissioned execution runtime",
                description="Read-only inspection plan.",
                tool_call=None,
                requires_approval=True,
            ),
        )
        return TaskPlan(
            goal=clean_goal,
            steps=steps,
            reasoning_summary=(
                "Read-only planning stub generated without executing tools or system commands."
            ),
            model_capabilities=model_capabilities,
            executable_in_current_phase=False,
        )


@dataclass(frozen=True, slots=True)
class AgentExecutionLimits:
    """Configurable safety bounds preventing runaway agent execution."""

    max_actions_per_task: int = 20
    max_retries_per_step: int = 2
    max_task_duration_seconds: float = 180.0
    max_ai_requests: int = 15
    max_tokens_budget: int = 16000
