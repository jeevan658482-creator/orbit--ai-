"""Autonomy-aware permission evaluation over the centralized PermissionManager."""

from __future__ import annotations

from dataclasses import dataclass

from app.agent.contracts import PlannedStep
from app.automation.registry import ToolSpec
from app.core.contracts import Capability
from app.permissions.manager import PermissionManager
from app.permissions.models import AutonomyLevel, PermissionLevel


_ROUTINE_TOOLS: frozenset[str] = frozenset(
    {
        "list_running_apps",
        "list_installed_apps",
        "get_active_window",
        "switch_window",
        "read_accessible_elements",
        "list_directory",
        "search_files",
        "read_file",
        "browser_get_page_info",
    }
)

_SENSITIVE_WRITE_OR_INPUT_TOOLS: frozenset[str] = frozenset(
    {
        "create_file_or_folder",
        "edit_file",
        "rename_or_move_file",
        "delete_to_recycle_bin",
        "open_application",
        "move_mouse",
        "click_mouse",
        "scroll_mouse",
        "type_text",
        "press_shortcut",
        "write_clipboard",
        "browser_click_element",
        "browser_fill_input",
        "capture_screen",
        "capture_active_window",
        "capture_region",
    }
)


@dataclass(frozen=True, slots=True)
class EvaluatedStepPermission:
    """Outcome of evaluating step capability under the active autonomy mode."""

    allowed_to_attempt: bool
    requires_confirmation: bool
    autonomy_mode: AutonomyLevel
    effective_policy_level: PermissionLevel
    reason: str


class PermissionEvaluator:
    """Applies Manual, Assisted, and Autonomous mode rules on top of PermissionPolicy."""

    def __init__(self, permission_manager: PermissionManager) -> None:
        self._permissions = permission_manager

    def evaluate(self, step: PlannedStep, spec: ToolSpec) -> EvaluatedStepPermission:
        policy = self._permissions.policy
        autonomy = policy.autonomy_level
        cap_level = policy.get_level(spec.capability)

        if cap_level == PermissionLevel.DENIED:
            return EvaluatedStepPermission(
                allowed_to_attempt=False,
                requires_confirmation=False,
                autonomy_mode=autonomy,
                effective_policy_level=cap_level,
                reason=(
                    f"Capability '{spec.capability.value}' is denied by policy. "
                    "Enable or approve it in Settings -> Permissions or review the plan."
                ),
            )

        if autonomy == AutonomyLevel.MANUAL:
            # Manual mode requires confirmation before every computer action.
            return EvaluatedStepPermission(
                allowed_to_attempt=True,
                requires_confirmation=True,
                autonomy_mode=autonomy,
                effective_policy_level=cap_level,
                reason="Manual Mode: user confirmation required before executing this step.",
            )

        if autonomy == AutonomyLevel.ASSISTED:
            is_routine = spec.name in _ROUTINE_TOOLS
            needs_confirm = (
                not is_routine
                or spec.name in _SENSITIVE_WRITE_OR_INPUT_TOOLS
                or cap_level == PermissionLevel.ASK_EVERY_TIME
                or spec.capability == Capability.FILES_DELETE
            )
            return EvaluatedStepPermission(
                allowed_to_attempt=True,
                requires_confirmation=needs_confirm,
                autonomy_mode=autonomy,
                effective_policy_level=cap_level,
                reason=(
                    "Assisted Mode: routine observation allowed within policy."
                    if not needs_confirm
                    else "Assisted Mode: explicit confirmation required for sensitive action."
                ),
            )

        # Autonomous (within approved boundaries): honors policy & limits, still enforces critical prompts.
        return EvaluatedStepPermission(
            allowed_to_attempt=True,
            requires_confirmation=(cap_level == PermissionLevel.ASK_EVERY_TIME),
            autonomy_mode=autonomy,
            effective_policy_level=cap_level,
            reason="Autonomous Mode: executing within approved policy, app/folder allowlists, and limits.",
        )
