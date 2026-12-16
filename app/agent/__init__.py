"""Pop Agent reasoning, planning, observation, verification, recovery, and execution."""

from app.agent.capabilities import DetailedModelCapabilities, detect_detailed_capabilities
from app.agent.contracts import (
    AgentPlanner,
    ModelCapabilities,
    Phase3PlanningFoundation,
    PlannedStep,
    StepStatus,
    StructuredToolCall,
    TaskPlan,
    ToolDefinition,
    detect_model_capabilities,
)
from app.agent.engine import AgentCallbacks, AgentExecutionLimits, AgentRunReport, PopAgentEngine
from app.agent.evaluator import EvaluatedStepPermission, PermissionEvaluator
from app.agent.observation import EnvironmentObservation, EnvironmentObserver
from app.agent.parser import PlanParseError, StructuredPlanParser
from app.agent.planner import AITaskPlanner, PlanningTelemetry
from app.agent.profiles import BUILTIN_AGENT_PROFILES, AgentProfile, AgentProfileRegistry
from app.agent.recovery import ErrorRecoveryManager, RecoveryAction, RecoveryDecision, TaskCheckpoint
from app.agent.selector import SelectedTool, ToolSelectionError, ToolSelector
from app.agent.understanding import ObjectiveAnalyzer, TaskObjective
from app.agent.verifier import ResultVerifier, VerificationResult

__all__ = [
    "AITaskPlanner",
    "AgentCallbacks",
    "AgentExecutionLimits",
    "AgentPlanner",
    "AgentProfile",
    "AgentProfileRegistry",
    "AgentRunReport",
    "BUILTIN_AGENT_PROFILES",
    "DetailedModelCapabilities",
    "EnvironmentObservation",
    "EnvironmentObserver",
    "ErrorRecoveryManager",
    "EvaluatedStepPermission",
    "ModelCapabilities",
    "ObjectiveAnalyzer",
    "PermissionEvaluator",
    "Phase3PlanningFoundation",
    "PlanParseError",
    "PlannedStep",
    "PlanningTelemetry",
    "PopAgentEngine",
    "RecoveryAction",
    "RecoveryDecision",
    "ResultVerifier",
    "SelectedTool",
    "StepStatus",
    "StructuredPlanParser",
    "StructuredToolCall",
    "TaskCheckpoint",
    "TaskObjective",
    "TaskPlan",
    "ToolDefinition",
    "ToolSelectionError",
    "ToolSelector",
    "VerificationResult",
    "detect_detailed_capabilities",
    "detect_model_capabilities",
]
