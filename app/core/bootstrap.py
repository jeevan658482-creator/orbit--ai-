"""Application composition root for Orbit Chat, Pop Agent, storage, AI, and brokered tools."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.agent.contracts import Phase3PlanningFoundation
from app.agent.engine import PopAgentEngine
from app.agent.planner import AITaskPlanner
from app.automation.browser import BrowserBackend, BrowserService
from app.automation.clipboard import ClipboardController
from app.automation.executor import BrokeredToolExecutor
from app.automation.files import ControlledFileManager
from app.automation.input_control import InputController
from app.automation.registry import ToolRegistry, build_default_tool_registry
from app.chat.interface import ChatService, NullChatProvider
from app.core.contracts import AppIdentity, Capability
from app.core.lifecycle import EmergencyStopController, TaskLifecycleManager
from app.integrations.base import ConnectorRegistry
from app.integrations.browsers import BrowserConnector
from app.integrations.dev_tools import DevToolsConnector
from app.integrations.discovery import InstalledAppDiscoveryService
from app.integrations.google_workspace import GoogleWorkspaceConnector
from app.integrations.microsoft_office import MicrosoftOfficeConnector
from app.memory.storage import LocalStorage
from app.models.contracts import ModelGenerationConfig, ProviderId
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
from app.sensors.audio import MicrophoneBackend, MicrophoneService
from app.sensors.camera import CameraBackend, CameraService
from app.sensors.screen import ScreenCaptureService
from app.sensors.speech import SpeechRecognizerService
from app.sensors.tts import TTSBackend, TextToSpeechService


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
    browser_service: BrowserService
    tool_registry: ToolRegistry
    tool_executor: BrokeredToolExecutor
    ai_planner: AITaskPlanner
    agent_engine: PopAgentEngine
    microphone_service: MicrophoneService
    speech_service: SpeechRecognizerService
    tts_service: TextToSpeechService
    camera_service: CameraService
    connector_registry: ConnectorRegistry
    app_discovery: InstalledAppDiscoveryService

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
            "phase": "Phase 6 (Voice, Camera and Application Integrations)",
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
    browser_backend: BrowserBackend | None = None,
    mic_backend: MicrophoneBackend | None = None,
    camera_backend: CameraBackend | None = None,
    tts_backend: TTSBackend | None = None,
    config_supplier: Callable[[], ModelGenerationConfig] | None = None,
) -> OrbitContext:
    """Assemble the Phase 6 service graph with fail-closed permissions."""
    identity = AppIdentity()
    policy = PermissionPolicy(autonomy_level=AutonomyLevel.ASSISTED, dry_run=False)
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
    browser_service = BrowserService(backend=browser_backend)
    microphone_service = MicrophoneService(
        permission_manager=permission_manager,
        emergency_stop=emergency_stop,
        backend=mic_backend,
    )
    speech_service = SpeechRecognizerService(
        permission_manager=permission_manager,
        credential_store=cred_store,
    )
    tts_service = TextToSpeechService(backend=tts_backend)
    camera_service = CameraService(
        permission_manager=permission_manager,
        emergency_stop=emergency_stop,
        backend=camera_backend,
    )

    connector_registry = ConnectorRegistry()
    connector_registry.register(
        GoogleWorkspaceConnector(
            credential_store=cred_store,
            policy=policy,
            transport=transport,
        )
    )
    connector_registry.register(MicrosoftOfficeConnector(policy=policy))
    connector_registry.register(
        BrowserConnector(policy=policy, browser_service=browser_service)
    )
    connector_registry.register(DevToolsConnector(policy=policy))
    app_discovery = InstalledAppDiscoveryService(
        connector_registry=connector_registry,
        policy=policy,
    )

    emergency_stop.register_cleanup_hook(input_controller.release_held_inputs)
    emergency_stop.register_cleanup_hook(screen_service.stop_capture_session)
    emergency_stop.register_cleanup_hook(browser_service.close)
    emergency_stop.register_cleanup_hook(tts_service.stop)

    tool_registry = build_default_tool_registry(
        policy=policy,
        input_controller=input_controller,
        clipboard=clipboard,
        file_manager=file_manager,
        screen_service=screen_service,
        browser_service=browser_service,
        connector_registry=connector_registry,
    )
    tool_executor = BrokeredToolExecutor(
        registry=tool_registry,
        permission_manager=permission_manager,
        emergency_stop=emergency_stop,
        audit_logger=audit_logger,
    )

    supplier = config_supplier or (
        lambda: ModelGenerationConfig(
            provider_id=ProviderId.LM_STUDIO,
            model="",
            endpoint="http://127.0.0.1:1234/v1",
        )
    )
    ai_planner = AITaskPlanner(
        registry=tool_registry,
        provider_registry=provider_registry,
        config_supplier=supplier,
    )
    agent_engine = PopAgentEngine(
        lifecycle=lifecycle,
        emergency_stop=emergency_stop,
        permission_manager=permission_manager,
        tool_executor=tool_executor,
        planner=ai_planner,
        storage=storage,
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
        browser_service=browser_service,
        tool_registry=tool_registry,
        tool_executor=tool_executor,
        ai_planner=ai_planner,
        agent_engine=agent_engine,
        microphone_service=microphone_service,
        speech_service=speech_service,
        tts_service=tts_service,
        camera_service=camera_service,
        connector_registry=connector_registry,
        app_discovery=app_discovery,
    )
