"""Application composition root for Orbit Chat, Pop, storage, AI, and brokered tools."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.agent.contracts import Phase3PlanningFoundation
from app.automation.clipboard import ClipboardController
from app.automation.executor import BrokeredToolExecutor
from app.automation.files import ControlledFileManager
from app.automation.input_control import InputController
from app.automation.registry import ToolRegistry, build_default_tool_registry
from app.chat.interface import ChatService, NullChatProvider
from app.core.contracts import AppIdentity, Capability
from app.core.lifecycle import EmergencyStopController, TaskLifecycleManager
from app.memory.storage import LocalStorage
from app.models.http_transport import HttpTransport
from app.models.providers import ProviderRegistry
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import AutonomyLevel, PermissionLevel
from app.security.audit import (
    AuditLogger,
    CompositeAuditSink,
    InMemoryAuditSink,
    SqliteAuditSink,
)
from app.security.credentials import CredentialStore, create_default_credential_store
from app.sensors.screen import ScreenCaptureService


@dataclass(slots=True)
class OrbitContext:
    """Composed core services in safe default-deny posture."""

    identity: AppIdentity
    policy: PermissionPolicy
    emergency_stop: EmergencyStopController
    audit_sink: InMemoryAuditSink
    audit_logger: AuditLogger
    permission_manager: PermissionManager
    lifecycle: TaskLifecycleManager
    credential_store: CredentialStore
    provider_registry: ProviderRegistry
    storage: LocalStorage
    planner_foundation: Phase3PlanningFoundation
    chat_service: ChatService
    input_controller: InputController
    clipboard: ClipboardController
    file_manager: ControlledFileManager
    screen_service: ScreenCaptureService
    tool_registry: ToolRegistry
    tool_executor: BrokeredToolExecutor

    def status_summary(self) -> dict[str, object]:
        denied_count = sum(
            1
            for cap in Capability
            if self.policy.get_level(cap) == PermissionLevel.DENIED
        )
        return {
            "application": self.identity.name,
            "agent": self.identity.agent_name,
            "chat": self.identity.chat_name,
            "tagline": self.identity.tagline,
            "version": self.identity.version,
            "phase": "Phase 4 (Computer Control & Permission Security Foundation)",
            "autonomy_level": self.policy.autonomy_level.value,
            "capabilities_total": len(Capability),
            "capabilities_denied_by_default": denied_count,
            "emergency_stop_engaged": self.emergency_stop.is_engaged,
            "chat_has_computer_control": self.chat_service.has_computer_control,
            "registered_tools": len(self.tool_registry.list_tools()),
            "runtime_active": False,
        }


def create_application_context(
    *,
    db_path: Path | None = None,
    credential_store: CredentialStore | None = None,
    transport: HttpTransport | None = None,
) -> OrbitContext:
    """Assemble the Phase 4 service graph with fail-closed permissions."""
    identity = AppIdentity()
    policy = PermissionPolicy(autonomy_level=AutonomyLevel.MANUAL, dry_run=False)
    emergency_stop = EmergencyStopController()
    storage = LocalStorage(db_path=db_path)
    audit_sink = InMemoryAuditSink()
    composite_sink = CompositeAuditSink(audit_sink, SqliteAuditSink(storage))
    audit_logger = AuditLogger(composite_sink)
    permission_manager = PermissionManager(
        policy=policy,
        audit_logger=audit_logger,
        emergency_stop=emergency_stop,
        approval_prompt=None,
    )
    lifecycle = TaskLifecycleManager(emergency_stop)
    cred_store = credential_store or create_default_credential_store()
    provider_registry = ProviderRegistry(credential_store=cred_store, transport=transport)
    planner_foundation = Phase3PlanningFoundation()
    chat_service = ChatService(provider=NullChatProvider())

    input_controller = InputController(emergency_stop)
    clipboard = ClipboardController()
    file_manager = ControlledFileManager(policy)
    screen_service = ScreenCaptureService()

    emergency_stop.register_cleanup_hook(input_controller.release_held_inputs)
    emergency_stop.register_cleanup_hook(screen_service.stop_capture_session)

    tool_registry = build_default_tool_registry(
        policy=policy,
        input_controller=input_controller,
        clipboard=clipboard,
        file_manager=file_manager,
        screen_service=screen_service,
    )
    tool_executor = BrokeredToolExecutor(
        registry=tool_registry,
        permission_manager=permission_manager,
        emergency_stop=emergency_stop,
        audit_logger=audit_logger,
    )

    return OrbitContext(
        identity=identity,
        policy=policy,
        emergency_stop=emergency_stop,
        audit_sink=audit_sink,
        audit_logger=audit_logger,
        permission_manager=permission_manager,
        lifecycle=lifecycle,
        credential_store=cred_store,
        provider_registry=provider_registry,
        storage=storage,
        planner_foundation=planner_foundation,
        chat_service=chat_service,
        input_controller=input_controller,
        clipboard=clipboard,
        file_manager=file_manager,
        screen_service=screen_service,
        tool_registry=tool_registry,
        tool_executor=tool_executor,
    )
