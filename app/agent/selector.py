"""Tool selection and capability compatibility checking for Pop steps."""

from __future__ import annotations

from dataclasses import dataclass

from app.agent.capabilities import DetailedModelCapabilities
from app.agent.contracts import PlannedStep
from app.automation.registry import ToolRegistry, ToolSpec
from app.security.boundaries import PromptInjectionGuard, SecurityBoundaryError


@dataclass(frozen=True, slots=True)
class SelectedTool:
    """Validated tool selection ready for permission evaluation and execution."""

    spec: ToolSpec
    arguments: dict[str, object]
    notes: str = ""


class ToolSelectionError(ValueError):
    """Raised when a planned step references an invalid, unsafe, or unavailable tool."""


class ToolSelector:
    """Matches planned Pop steps to registered tools and verifies schema & boundaries."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def select_for_step(
        self,
        step: PlannedStep,
        *,
        model_capabilities: DetailedModelCapabilities,
    ) -> SelectedTool:
        if step.tool_call is None:
            raise ToolSelectionError(f"Step '{step.title}' has no structured tool call.")

        tool_name = step.tool_call.tool_name
        spec = self._registry.get(tool_name)
        if spec is None:
            raise ToolSelectionError(
                f"Tool '{tool_name}' is not registered in the centralized ToolRegistry."
            )

        args = dict(step.tool_call.arguments)
        try:
            PromptInjectionGuard.validate_action_arguments(args)
            self._registry.validate_arguments(spec, args)
        except SecurityBoundaryError as exc:
            raise ToolSelectionError(f"Unsafe or invalid arguments for '{tool_name}': {exc}") from exc

        notes = ""
        if tool_name.startswith("capture_") and not model_capabilities.supports_vision:
            notes = "Vision model unavailable; screenshot will be captured locally without vision upload."

        return SelectedTool(spec=spec, arguments=args, notes=notes)
