"""Application composition root for Orbit Chat, Pop, storage, and AI providers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.agent.contracts import Phase3PlanningFoundation
from app.chat.interface import ChatService, NullChatProvider
from app.core.contracts import AppIdentity, Capability
from app.core.lifecycle import EmergencyStopController, TaskLifecycleManager
from app.memory.storage import LocalStorage
from app.models.http_transport import HttpTransport
from app.models.providers import ProviderRegistry
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import AutonomyLevel, PermissionLevel
from app.security.audit import AuditLogger, InMemoryAuditSink
from app.security.credentials import CredentialStore, create_default_credential_store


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
            "phase": "Phase 3 (AI Provider Integration & Functional Orbit Chat)",
            "autonomy_level": self.policy.autonomy_level.value,
            "capabilities_total": len(Capability),
            "capabilities_denied_by_default": denied_count,
            "emergency_stop_engaged": self.emergency_stop.is_engaged,
            "chat_has_computer_control": self.chat_service.has_computer_control,
            "runtime_active": False,
        }


def create_application_context(
    *,
    db_path: Path | None = None,
    credential_store: CredentialStore | None = None,
    transport: HttpTransport | None = None,
) -> OrbitContext:
    """Assemble the Phase 3 service graph with fail-closed permissions."""
    identity = AppIdentity()
    policy = PermissionPolicy(autonomy_level=AutonomyLevel.MANUAL, dry_run=False)
    emergency_stop = EmergencyStopController()
    audit_sink = InMemoryAuditSink()
    audit_logger = AuditLogger(audit_sink)
    permission_manager = PermissionManager(
        policy=policy,
        audit_logger=audit_logger,
        emergency_stop=emergency_stop,
        approval_prompt=None,
    )
    lifecycle = TaskLifecycleManager(emergency_stop)
    cred_store = credential_store or create_default_credential_store()
    provider_registry = ProviderRegistry(credential_store=cred_store, transport=transport)
    storage = LocalStorage(db_path=db_path)
    planner_foundation = Phase3PlanningFoundation()
    chat_service = ChatService(provider=NullChatProvider())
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
    )
