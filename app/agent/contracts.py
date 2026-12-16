"""Foundational Phase 3 interfaces for Pop Agent reasoning, planning, and tool calls.

Tool execution and computer control remain intentionally disabled until Phases 4-5.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Protocol, Sequence
from uuid import uuid4

from app.core.contracts import CancellationToken, Capability
from app.models.contracts import ModelDescriptor
from app.security.boundaries import PromptInjectionGuard


@dataclass(frozen=True, slots=True)
class ModelCapabilities:
    """Detected model capabilities for future Pop reasoning and multimodal routing."""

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
    """Schema describing a future permission-gated Pop tool."""

    name: str
    description: str
    required_capability: Capability
    parameters_schema: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StructuredToolCall:
    """Typed, boundary-validated tool invocation proposal (not executed in Phase 3)."""

    tool_name: str
    required_capability: Capability
    arguments: Mapping[str, object] = field(default_factory=dict)
    rationale: str = ""
    call_id: str = field(default_factory=lambda: f"call_{uuid4().hex[:10]}")

    def __post_init__(self) -> None:
        if not self.tool_name.strip():
            raise ValueError("tool_name must not be empty.")
        PromptInjectionGuard.validate_action_arguments(self.arguments)


@dataclass(frozen=True, slots=True)
class PlannedStep:
    """Single reasoning/planning step proposed by a Pop planner."""

    step_id: str
    title: str
    description: str
    tool_call: StructuredToolCall | None = None
    requires_approval: bool = True


@dataclass(frozen=True, slots=True)
class TaskPlan:
    """Structured task plan produced for user inspection before permission checks."""

    goal: str
    steps: tuple[PlannedStep, ...]
    reasoning_summary: str
    model_capabilities: ModelCapabilities = field(default_factory=ModelCapabilities)
    plan_id: str = field(default_factory=lambda: f"plan_{uuid4().hex[:10]}")
    executable_in_current_phase: bool = False


class AgentPlanner(Protocol):
    """Protocol for Pop task planners (execution deferred to Phases 4-5)."""

    def create_plan(
        self,
        goal: str,
        *,
        available_tools: Sequence[ToolDefinition],
        model_capabilities: ModelCapabilities,
        cancellation_token: CancellationToken | None = None,
    ) -> TaskPlan:
        """Produce a structured non-executing TaskPlan from user intent."""


class Phase3PlanningFoundation:
    """Read-only Phase 3 planning stub: builds inspection plans without tool execution."""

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
                description="Computer control and automated command execution are disabled in Phase 3.",
                tool_call=None,
                requires_approval=True,
            ),
        )
        return TaskPlan(
            goal=clean_goal,
            steps=steps,
            reasoning_summary=(
                "Phase 3 foundation plan generated without executing tools or system commands."
            ),
            model_capabilities=model_capabilities,
            executable_in_current_phase=False,
        )
