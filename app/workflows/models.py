"""Typed workflow definitions, conditions, and strict validator rejecting untrusted code."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Mapping
from uuid import uuid4

from app.automation.registry import ToolRegistry
from app.security.boundaries import PromptInjectionGuard, SecurityBoundaryError


class WorkflowSource(str, Enum):
    """Origin of a workflow definition."""

    MANUAL = "manual"
    TEACH_MODE = "teach_mode"
    AI_DRAFT = "ai_draft"
    IMPORTED = "imported"


class ConditionOperator(str, Enum):
    """Supported conditional step operators."""

    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    CONTAINS = "contains"
    EXISTS = "exists"


@dataclass(frozen=True, slots=True)
class WorkflowCondition:
    """Optional condition controlling whether a workflow step runs."""

    variable: str
    operator: ConditionOperator = ConditionOperator.EXISTS
    value: str = ""

    def evaluate(self, variables: Mapping[str, object]) -> bool:
        raw = variables.get(self.variable)
        text = "" if raw is None else str(raw)
        if self.operator == ConditionOperator.EXISTS:
            return raw is not None and bool(text.strip())
        if self.operator == ConditionOperator.EQUALS:
            return text == self.value
        if self.operator == ConditionOperator.NOT_EQUALS:
            return text != self.value
        if self.operator == ConditionOperator.CONTAINS:
            return self.value.lower() in text.lower()
        return False

    def to_dict(self) -> dict[str, object]:
        return {
            "variable": self.variable,
            "operator": self.operator.value,
            "value": self.value,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> WorkflowCondition:
        return cls(
            variable=str(data.get("variable") or "").strip(),
            operator=ConditionOperator(str(data.get("operator") or ConditionOperator.EXISTS.value)),
            value=str(data.get("value") or ""),
        )


@dataclass(frozen=True, slots=True)
class WorkflowStep:
    """Single tool-bound step inside a reusable workflow."""

    step_id: str
    title: str
    tool_name: str
    arguments: dict[str, object] = field(default_factory=dict)
    condition: WorkflowCondition | None = None
    max_retries: int = 1
    timeout_seconds: float = 20.0
    capture_var: str = ""
    expected_outcome: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "step_id": self.step_id,
            "title": self.title,
            "tool_name": self.tool_name,
            "arguments": dict(self.arguments),
            "condition": self.condition.to_dict() if self.condition else None,
            "max_retries": self.max_retries,
            "timeout_seconds": self.timeout_seconds,
            "capture_var": self.capture_var,
            "expected_outcome": self.expected_outcome,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> WorkflowStep:
        cond_raw = data.get("condition")
        cond = WorkflowCondition.from_dict(cond_raw) if isinstance(cond_raw, Mapping) else None
        raw_args = data.get("arguments")
        args = dict(raw_args) if isinstance(raw_args, Mapping) else {}
        return cls(
            step_id=str(data.get("step_id") or f"step_{uuid4().hex[:8]}"),
            title=str(data.get("title") or "Workflow Step").strip(),
            tool_name=str(data.get("tool_name") or "").strip(),
            arguments=args,
            condition=cond,
            max_retries=max(0, min(5, int(data.get("max_retries", 1)))),
            timeout_seconds=max(1.0, min(120.0, float(data.get("timeout_seconds", 20.0)))),
            capture_var=str(data.get("capture_var") or "").strip(),
            expected_outcome=str(data.get("expected_outcome") or "").strip(),
        )


@dataclass(frozen=True, slots=True)
class WorkflowDefinition:
    """Reusable JSON-serializable workflow subject to validation and explicit approval."""

    workflow_id: str
    name: str
    description: str
    source: WorkflowSource = WorkflowSource.MANUAL
    approved: bool = False
    trusted: bool = True
    variables: dict[str, str] = field(default_factory=dict)
    steps: tuple[WorkflowStep, ...] = ()
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, object]:
        return {
            "workflow_id": self.workflow_id,
            "name": self.name,
            "description": self.description,
            "source": self.source.value,
            "approved": self.approved,
            "trusted": self.trusted,
            "variables": dict(self.variables),
            "steps": [s.to_dict() for s in self.steps],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=True)

    @classmethod
    def from_dict(cls, data: Mapping[str, object], *, force_untrusted: bool = False) -> WorkflowDefinition:
        raw_vars = data.get("variables")
        variables = (
            {str(k): str(v) for k, v in raw_vars.items()} if isinstance(raw_vars, Mapping) else {}
        )
        raw_steps = data.get("steps")
        steps = (
            tuple(WorkflowStep.from_dict(item) for item in raw_steps if isinstance(item, Mapping))
            if isinstance(raw_steps, list)
            else ()
        )
        src_val = str(data.get("source") or WorkflowSource.MANUAL.value)
        try:
            src = WorkflowSource(src_val)
        except ValueError:
            src = WorkflowSource.IMPORTED
        if force_untrusted:
            src = WorkflowSource.IMPORTED
        approved = False if force_untrusted else bool(data.get("approved", False))
        trusted = False if force_untrusted else bool(data.get("trusted", True))
        return cls(
            workflow_id=str(data.get("workflow_id") or f"wf_{uuid4().hex[:10]}"),
            name=str(data.get("name") or "Untitled Workflow").strip(),
            description=str(data.get("description") or "").strip(),
            source=src,
            approved=approved,
            trusted=trusted,
            variables=variables,
            steps=steps,
            created_at=str(data.get("created_at") or datetime.now(timezone.utc).isoformat()),
            updated_at=str(data.get("updated_at") or datetime.now(timezone.utc).isoformat()),
        )


@dataclass(frozen=True, slots=True)
class WorkflowValidationResult:
    """Outcome of strict static validation before approval or execution."""

    valid: bool
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WorkflowRunResult:
    """Execution summary persisted in SQLite workflow_runs."""

    run_id: str
    workflow_id: str
    workflow_name: str
    status: str
    dry_run: bool
    completed_steps: tuple[str, ...]
    variables: dict[str, object]
    error_summary: str
    duration_seconds: float
    started_at: str
    finished_at: str


_VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)\}")
_FORBIDDEN_CODE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(eval|exec|__import__|os\.system|subprocess\.|powershell|cmd\.exe)\b"),
    re.compile(r"(&&|\|\||`|<\(|>\()"),
)


def substitute_variables(value: object, variables: Mapping[str, object]) -> object:
    """Substitute ${var_name} placeholders safely inside strings, lists, or dicts."""
    if isinstance(value, str):
        return _VAR_PATTERN.sub(
            lambda m: str(variables[m.group(1)]) if m.group(1) in variables else m.group(0),
            value,
        )
    if isinstance(value, list):
        return [substitute_variables(v, variables) for v in value]
    if isinstance(value, dict):
        return {str(k): substitute_variables(v, variables) for k, v in value.items()}
    return value


class WorkflowValidator:
    """Validates workflow schemas strictly against ToolRegistry without arbitrary code execution."""

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def validate(
        self,
        workflow: WorkflowDefinition,
        *,
        runtime_variables: Mapping[str, object] | None = None,
    ) -> WorkflowValidationResult:
        errors: list[str] = []
        if not workflow.name.strip():
            errors.append("Workflow name must not be empty.")
        if not workflow.steps:
            errors.append("Workflow must contain at least one step.")

        serialized = workflow.to_json()
        for rx in _FORBIDDEN_CODE_PATTERNS:
            if rx.search(serialized):
                errors.append("Workflow contains forbidden executable code or shell command syntax.")
                break

        merged_vars: dict[str, object] = dict(workflow.variables)
        if runtime_variables:
            merged_vars.update(runtime_variables)

        for idx, step in enumerate(workflow.steps, start=1):
            spec = self._registry.get(step.tool_name)
            if spec is None:
                errors.append(f"Step {idx} references unknown or unapproved tool '{step.tool_name}'.")
                continue
            resolved_args = substitute_variables(step.arguments, merged_vars)
            if not isinstance(resolved_args, dict):
                errors.append(f"Step {idx} arguments must be a JSON object.")
                continue
            try:
                PromptInjectionGuard.validate_action_arguments(resolved_args)
                self._registry.validate_arguments(spec, resolved_args)
            except SecurityBoundaryError as exc:
                errors.append(f"Step {idx} ({step.tool_name}): {exc}")

        return WorkflowValidationResult(valid=len(errors) == 0, errors=tuple(errors))
