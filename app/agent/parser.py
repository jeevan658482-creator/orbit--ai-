"""Validated structured-output parser for AI-generated task plans and tool calls."""

from __future__ import annotations

import json
import re
from typing import Mapping

from app.agent.contracts import (
    ModelCapabilities,
    PlannedStep,
    StructuredToolCall,
    TaskPlan,
)
from app.automation.registry import ToolRegistry
from app.security.boundaries import PromptInjectionGuard, SecurityBoundaryError


class PlanParseError(ValueError):
    """Raised when AI-generated plan output is invalid, malformed, or unsafe."""


_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_FORBIDDEN_TEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(eval|exec|__import__|os\.system|subprocess\.run)\b"),
    re.compile(r"(?i)\b(raw_shell|powershell\s+-enc|cmd\s+/c)\b"),
)


class StructuredPlanParser:
    """Extracts JSON plans from AI responses and validates every step against ToolRegistry."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    @staticmethod
    def extract_json_object(raw_text: str) -> dict[str, object]:
        text = raw_text.strip()
        if not text:
            raise PlanParseError("AI model returned an empty planning response.")

        match = _JSON_FENCE_RE.search(text)
        candidate = match.group(1).strip() if match else text

        if not candidate.startswith("{"):
            start = candidate.find("{")
            end = candidate.rfind("}")
            if start >= 0 and end > start:
                candidate = candidate[start : end + 1]

        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise PlanParseError(f"AI plan output is not valid JSON: {exc}") from exc

        if not isinstance(parsed, dict):
            raise PlanParseError("AI plan JSON root must be an object.")
        return parsed

    def parse_plan(
        self,
        raw_text: str,
        *,
        goal: str,
        model_capabilities: ModelCapabilities,
        max_steps: int = 12,
    ) -> TaskPlan:
        for pat in _FORBIDDEN_TEXT_PATTERNS:
            if pat.search(raw_text):
                raise PlanParseError("Rejected AI response containing forbidden arbitrary code/shell constructs.")

        data = self.extract_json_object(raw_text)
        reasoning = str(data.get("reasoning_summary") or "Structured AI task plan.").strip()
        raw_steps = data.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise PlanParseError("AI plan must contain a non-empty 'steps' list.")
        if len(raw_steps) > max_steps:
            raise PlanParseError(f"AI plan exceeded maximum step limit ({max_steps}).")

        steps: list[PlannedStep] = []
        for idx, raw_step in enumerate(raw_steps, start=1):
            if not isinstance(raw_step, dict):
                raise PlanParseError(f"Step {idx} must be a JSON object.")
            step = self._parse_step(raw_step, index=idx)
            steps.append(step)

        return TaskPlan(
            goal=goal,
            steps=steps,
            reasoning_summary=reasoning,
            model_capabilities=model_capabilities,
            executable_in_current_phase=True,
        )

    def _parse_step(self, raw_step: Mapping[str, object], *, index: int) -> PlannedStep:
        tool_name = str(raw_step.get("tool_name") or "").strip()
        if not tool_name:
            raise PlanParseError(f"Step {index} is missing 'tool_name'.")

        spec = self._registry.get(tool_name)
        if spec is None:
            raise PlanParseError(
                f"Step {index} requested unknown or unapproved tool '{tool_name}'."
            )

        raw_args = raw_step.get("arguments") or {}
        if not isinstance(raw_args, Mapping):
            raise PlanParseError(f"Step {index} 'arguments' must be an object.")
        args = dict(raw_args)

        try:
            PromptInjectionGuard.validate_action_arguments(args)
            self._registry.validate_arguments(spec, args)
        except SecurityBoundaryError as exc:
            raise PlanParseError(f"Step {index} failed argument validation: {exc}") from exc

        title = str(raw_step.get("title") or spec.operation).strip()
        description = str(raw_step.get("description") or spec.description).strip()
        expected = str(raw_step.get("expected_outcome") or f"{spec.name} succeeds").strip()

        call = StructuredToolCall(
            tool_name=spec.name,
            required_capability=spec.capability,
            arguments=args,
            rationale=description,
        )
        return PlannedStep(
            step_id=f"step_{index}",
            title=title,
            description=description,
            tool_call=call,
            requires_approval=True,
            expected_outcome=expected,
        )
