"""Independent floating Pop Agent window with autonomous task engine, permissions, and history."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from threading import Event, Lock
from typing import Callable
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.agent.contracts import PlannedStep, StepStatus, TaskPlan
from app.agent.engine import AgentRunReport, PopAgentEngine
from app.agent.profiles import AgentProfileRegistry
from app.automation.executor import BrokeredToolExecutor, ToolExecutionResult
from app.core.contracts import AssistantMode, CancellationToken, Capability, TaskContract, TaskState
from app.core.lifecycle import EmergencyStopController, LifecycleError, TaskLifecycleManager
from app.memory.storage import LocalStorage
from app.models.contracts import ModelGenerationConfig, ProviderId
from app.models.providers import ProviderRegistry
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import ApprovalResponse, AutonomyLevel, PermissionLevel, PermissionRequest
from app.security.classification import EXPLICIT_CONFIRMATION_OPERATIONS, RiskLevel
from app.sensors.audio import MicrophoneService, is_packaged_sensor_disabled
from app.sensors.camera import CameraService, CapturedPhoto
from app.sensors.screen import CapturedScreenshot
from app.sensors.speech import SpeechRecognizerService, SpeechTranscriptionResult, STTBackendMode
from app.settings.models import OrbitSettings
from app.ui.floating_base import FloatingPopupBase
from app.ui.workers import AgentTaskWorker, SpeechTranscribeWorker, ToolExecutionWorker
from app.workflows.engine import WorkflowEngine
from app.workflows.teach_mode import TeachModeService, TeachScope


class TrustedPermissionDialog(QDialog):
    """Modal trusted UI prompt displaying ActionPreview with Allow Once / Allow Session / Deny."""

    def __init__(self, request: PermissionRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Orbit Trusted Permission Request")
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.selected_level = PermissionLevel.DENIED
        self.approved = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        preview = request.action_preview
        header = QLabel(f"Pop requests '{preview.capability.value}' ({preview.risk_level.value.upper()} risk)")
        header.setObjectName("TitleLabel")
        layout.addWidget(header)

        details = QFrame()
        details.setObjectName("PanelBox")
        details_layout = QVBoxLayout(details)
        for label_text in (
            f"Operation: {preview.operation}",
            f"Target: {preview.target}",
            f"Account: {preview.account}",
            f"Destination: {preview.destination}",
            f"Reversible: {'Yes' if preview.reversible else 'No'}",
            f"Consequences: {preview.consequences}",
        ):
            row = QLabel(label_text)
            row.setWordWrap(True)
            details_layout.addWidget(row)
        layout.addWidget(details)

        strict_one_use = (
            preview.risk_level == RiskLevel.CRITICAL
            or preview.sensitive_type in EXPLICIT_CONFIRMATION_OPERATIONS
        )

        btn_row = QHBoxLayout()
        self.deny_btn = QPushButton("Deny")
        self.deny_btn.setDefault(True)
        self.deny_btn.setAutoDefault(True)
        self.deny_btn.clicked.connect(self._choose_deny)

        self.allow_once_btn = QPushButton("Allow Once")
        self.allow_once_btn.setObjectName("PrimaryButton")
        self.allow_once_btn.clicked.connect(self._choose_once)

        self.allow_session_btn = QPushButton("Allow for Session")
        self.allow_session_btn.setEnabled(not strict_one_use)
        if strict_one_use:
            self.allow_session_btn.setToolTip(
                "Critical or destructive operations require explicit one-use confirmation every time."
            )
        self.allow_session_btn.clicked.connect(self._choose_session)

        btn_row.addWidget(self.deny_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.allow_session_btn)
        btn_row.addWidget(self.allow_once_btn)
        layout.addLayout(btn_row)

    def _choose_deny(self) -> None:
        self.approved = False
        self.selected_level = PermissionLevel.DENIED
        self.reject()

    def _choose_once(self) -> None:
        self.approved = True
        self.selected_level = PermissionLevel.ASK_EVERY_TIME
        self.accept()

    def _choose_session(self) -> None:
        self.approved = True
        self.selected_level = PermissionLevel.ALLOW_FOR_SESSION
        self.accept()


class QtApprovalPrompt(QObject):
    """Thread-safe ApprovalPrompt adapter dispatching TrustedPermissionDialog on the UI thread."""

    _prompt_signal = Signal(object, object, object)

    def __init__(self, parent_provider: QWidget | None = None) -> None:
        super().__init__(parent_provider)
        self._parent = parent_provider
        self._lock = Lock()
        self._inline_preapproval: tuple[Capability, str, PermissionLevel] | None = None
        self._active_dialog: TrustedPermissionDialog | None = None
        self._prompt_signal.connect(self._show_on_ui_thread, Qt.ConnectionType.QueuedConnection)

    def queue_inline_approval(
        self,
        capability: Capability,
        target: str,
        grant_level: PermissionLevel,
    ) -> None:
        """Record an explicit approval made in Pop's trusted inline Permission Card."""
        with self._lock:
            self._inline_preapproval = (capability, target, grant_level)

    def cancel_pending(self) -> None:
        with self._lock:
            self._inline_preapproval = None
            dlg = self._active_dialog
        if dlg is not None:
            dlg.reject()

    @Slot(object, object, object)
    def _show_on_ui_thread(
        self,
        request: PermissionRequest,
        done_event: Event,
        holder: dict[str, ApprovalResponse],
    ) -> None:
        try:
            holder["response"] = self._exec_dialog(request)
        finally:
            done_event.set()

    def _exec_dialog(self, request: PermissionRequest) -> ApprovalResponse:
        dialog = TrustedPermissionDialog(request, parent=self._parent)
        with self._lock:
            self._active_dialog = dialog
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            with self._lock:
                self._active_dialog = None
        if not accepted or not dialog.approved:
            return ApprovalResponse(
                approved=False,
                grant_level=PermissionLevel.DENIED,
                approved_by_trusted_ui=True,
                reason="Denied by user in trusted dialog.",
            )
        return ApprovalResponse(
            approved=True,
            grant_level=dialog.selected_level,
            approved_by_trusted_ui=True,
            reason=f"Approved ({dialog.selected_level.value}) in trusted dialog.",
        )

    def request_approval(self, request: PermissionRequest) -> ApprovalResponse:
        with self._lock:
            pre = self._inline_preapproval
            if pre is not None and pre[0] == request.capability and pre[1] == request.action_preview.target:
                self._inline_preapproval = None
                return ApprovalResponse(
                    approved=True,
                    grant_level=pre[2],
                    approved_by_trusted_ui=True,
                    reason=f"Approved ({pre[2].value}) in Pop inline Permission Card.",
                )

        app = QApplication.instance()
        if app is None or QThread.currentThread() == app.thread():
            return self._exec_dialog(request)

        done = Event()
        holder: dict[str, ApprovalResponse] = {}
        self._prompt_signal.emit(request, done, holder)
        if not done.wait(timeout=120.0):
            return ApprovalResponse(
                approved=False,
                grant_level=PermissionLevel.DENIED,
                approved_by_trusted_ui=True,
                reason="Approval prompt timed out; failing closed.",
            )
        return holder.get(
            "response",
            ApprovalResponse(
                approved=False,
                grant_level=PermissionLevel.DENIED,
                approved_by_trusted_ui=True,
                reason="No approval response received; failing closed.",
            ),
        )


class PopAgentWindow(FloatingPopupBase):
    """Independent floating Pop Agent window with autonomous engine, manual tools, and history."""

    open_settings_requested = Signal()
    open_chat_requested = Signal()
    autonomy_mode_changed = Signal(str)
    pin_toggled = Signal(bool)
    activity_changed = Signal(bool)
    emergency_stop_reset = Signal()

    DEFAULT_WIDTH = 620
    DEFAULT_HEIGHT = 590

    def __init__(
        self,
        *,
        lifecycle: TaskLifecycleManager,
        emergency_stop: EmergencyStopController,
        permission_manager: PermissionManager,
        policy: PermissionPolicy,
        tool_executor: BrokeredToolExecutor | None = None,
        agent_engine: PopAgentEngine | None = None,
        storage: LocalStorage | None = None,
        model_config_supplier: Callable[[], ModelGenerationConfig] | None = None,
        microphone_service: MicrophoneService | None = None,
        speech_service: SpeechRecognizerService | None = None,
        camera_service: CameraService | None = None,
        provider_registry: ProviderRegistry | None = None,
        settings: OrbitSettings | None = None,
        teach_mode: TeachModeService | None = None,
        workflow_engine: WorkflowEngine | None = None,
        profile_registry: AgentProfileRegistry | None = None,
        always_on_top: bool = True,
        animations_enabled: bool = True,
        shortcut_label: str = "Alt+Shift+Space",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            always_on_top=always_on_top,
            animations_enabled=animations_enabled,
            parent=parent,
        )
        self._lifecycle = lifecycle
        self._emergency_stop = emergency_stop
        self._permission_manager = permission_manager
        self._policy = policy
        self._tool_executor = tool_executor
        self._agent_engine = agent_engine
        self._storage = storage
        self._model_config_supplier = model_config_supplier
        self._mic_service = microphone_service
        self._speech_service = speech_service
        self._camera_service = camera_service
        self._provider_registry = provider_registry
        self._settings = settings
        self._teach_mode = teach_mode
        self._workflow_engine = workflow_engine
        self._profile_registry = profile_registry or AgentProfileRegistry()
        self._stt_thread: QThread | None = None
        self._stt_worker: SpeechTranscribeWorker | None = None

        self._current_task: TaskContract | None = None
        self._history_tasks: list[TaskContract] = []
        self._selected_provider_id = ProviderId.LM_STUDIO
        self._selected_model_id = ""
        self._session_id = f"pop_ui_{uuid4().hex[:8]}"

        self._pending_request: PermissionRequest | None = None
        self._pending_tool_args: dict[str, object] = {}
        self._pending_tool_name: str = ""

        self._tool_thread: QThread | None = None
        self._tool_worker: ToolExecutionWorker | None = None
        self._tool_token: CancellationToken | None = None

        self._agent_thread: QThread | None = None
        self._agent_worker: AgentTaskWorker | None = None
        self._pause_event = Event()
        self._pause_event.set()
        self._reviewed_bundle: tuple[object, TaskPlan, object] | None = None
        self._run_started_monotonic: float | None = None

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(500)
        self._elapsed_timer.timeout.connect(self._update_elapsed_label)

        self.setObjectName("PopAgentWindow")
        self.setMinimumSize(540, 480)
        self.resize(self.DEFAULT_WIDTH, self.DEFAULT_HEIGHT)

        # Header Row 1 (Controls) + Row 2 (Compact telemetry indicators)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.title_label = QLabel("Pop Agent")
        self.title_label.setObjectName("TitleLabel")

        self.autonomy_combo = QComboBox()
        self.autonomy_combo.addItem("Manual", AutonomyLevel.MANUAL.value)
        self.autonomy_combo.addItem("Assisted", AutonomyLevel.ASSISTED.value)
        self.autonomy_combo.addItem("Autonomous", AutonomyLevel.AUTONOMOUS_BOUNDED.value)
        a_idx = self.autonomy_combo.findData(self._policy.autonomy_level.value)
        if a_idx >= 0:
            self.autonomy_combo.setCurrentIndex(a_idx)
        self.autonomy_combo.currentIndexChanged.connect(self._on_autonomy_combo_changed)

        self.profile_combo = QComboBox()
        for prof in self._profile_registry.list_profiles():
            self.profile_combo.addItem(prof.name, prof.profile_id)
        if self._settings is not None:
            p_idx = self.profile_combo.findData(self._settings.active_agent_profile)
            if p_idx >= 0:
                self.profile_combo.setCurrentIndex(p_idx)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)

        self.model_badge = QLabel("Model: None")
        self.model_badge.setObjectName("HintLabel")

        self.mode_badge = QLabel("Ready")
        self.mode_badge.setObjectName("StatusBadgeSafe")

        self.screen_indicator = QLabel("Screen: Off")
        self.screen_indicator.setObjectName("StatusBadgeSafe")

        self.camera_indicator = QLabel("Cam: Off")
        self.camera_indicator.setObjectName("StatusBadgeSafe")

        self.mic_indicator = QLabel("Mic: Off")
        self.mic_indicator.setObjectName("StatusBadgeSafe")

        self.teach_indicator = QLabel("Teach: Off")
        self.teach_indicator.setObjectName("StatusBadgeSafe")

        self.shortcut_hint = QLabel(shortcut_label)
        self.shortcut_hint.setObjectName("HintLabel")

        self.pin_btn = QPushButton("Pin")
        self.pin_btn.setObjectName("ToolIconButton")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(always_on_top)
        self.pin_btn.setToolTip("Always on top")
        self.pin_btn.toggled.connect(self._on_pin_toggled)

        self.chat_switch_btn = QPushButton("Chat")
        self.chat_switch_btn.setObjectName("ToolIconButton")
        self.chat_switch_btn.clicked.connect(self.open_chat_requested.emit)

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setObjectName("ToolIconButton")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        self.hide_btn = QPushButton("Hide")
        self.hide_btn.setObjectName("ToolIconButton")
        self.hide_btn.setToolTip("Hide Pop Agent (Escape)")
        self.hide_btn.clicked.connect(self.hide_floating)

        for b in (self.pin_btn, self.chat_switch_btn, self.settings_btn, self.hide_btn):
            b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        header.addWidget(self.title_label)
        header.addWidget(self.autonomy_combo)
        header.addWidget(self.profile_combo)
        header.addStretch(1)
        header.addWidget(self.pin_btn)
        header.addWidget(self.chat_switch_btn)
        header.addWidget(self.settings_btn)
        header.addWidget(self.hide_btn)
        self.card_layout.addLayout(header)

        telemetry_row = QHBoxLayout()
        telemetry_row.setSpacing(6)
        telemetry_row.addWidget(self.model_badge)
        telemetry_row.addWidget(self.mode_badge)
        telemetry_row.addWidget(self.screen_indicator)
        telemetry_row.addWidget(self.camera_indicator)
        telemetry_row.addWidget(self.mic_indicator)
        telemetry_row.addWidget(self.teach_indicator)
        telemetry_row.addStretch(1)
        telemetry_row.addWidget(self.shortcut_hint)
        self.card_layout.addLayout(telemetry_row)

        # Task instruction composer
        task_box = QFrame()
        task_box.setObjectName("ComposerBox")
        task_layout = QHBoxLayout(task_box)
        task_layout.setContentsMargins(10, 7, 10, 7)
        task_layout.setSpacing(6)

        self.task_input = QLineEdit()
        self.task_input.setPlaceholderText("Describe a task for Pop… (Plan to review, or Start Task)")
        self.task_input.returnPressed.connect(self.start_task)
        self.task_input.textEdited.connect(self._invalidate_reviewed_plan)

        self.plan_btn = QPushButton("Plan")
        self.plan_btn.setToolTip("Generate and review task plan before execution")
        self.plan_btn.clicked.connect(self.generate_plan_for_review)

        self.voice_btn = QPushButton("Voice")
        self.voice_btn.setObjectName("ToolIconButton")
        self.voice_btn.setToolTip("Push-to-talk voice instruction for Pop (requires Microphone permission)")
        self.voice_btn.clicked.connect(self.toggle_voice_instruction)
        if is_packaged_sensor_disabled():
            self.voice_btn.setEnabled(False)
            self.voice_btn.setToolTip("Microphone capture is unavailable in this packaged preview.")

        self.start_btn = QPushButton("Start Task")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self.start_task)

        task_layout.addWidget(self.task_input, 1)
        task_layout.addWidget(self.voice_btn)
        task_layout.addWidget(self.plan_btn)
        task_layout.addWidget(self.start_btn)
        self.card_layout.addWidget(task_box)

        # Inline Permission Request Card
        self.permission_card = QFrame()
        self.permission_card.setObjectName("PanelBox")
        self.permission_card.setVisible(False)
        pcard_layout = QVBoxLayout(self.permission_card)
        pcard_layout.setContentsMargins(10, 8, 10, 8)
        pcard_layout.setSpacing(6)
        self.perm_card_title = QLabel("Permission Request & Action Preview")
        self.perm_card_title.setObjectName("TitleLabel")
        self.perm_card_details = QLabel()
        self.perm_card_details.setWordWrap(True)
        pcard_btns = QHBoxLayout()
        self.card_deny_btn = QPushButton("Deny")
        self.card_deny_btn.clicked.connect(self._deny_inline_card)
        self.card_allow_session_btn = QPushButton("Allow for Session")
        self.card_allow_session_btn.clicked.connect(self._allow_session_inline_card)
        self.card_allow_once_btn = QPushButton("Allow Once")
        self.card_allow_once_btn.setObjectName("PrimaryButton")
        self.card_allow_once_btn.clicked.connect(self._allow_once_inline_card)
        pcard_btns.addWidget(self.card_deny_btn)
        pcard_btns.addStretch(1)
        pcard_btns.addWidget(self.card_allow_session_btn)
        pcard_btns.addWidget(self.card_allow_once_btn)
        pcard_layout.addWidget(self.perm_card_title)
        pcard_layout.addWidget(self.perm_card_details)
        pcard_layout.addLayout(pcard_btns)
        self.card_layout.addWidget(self.permission_card)

        # Progress + Lifecycle Controls bar
        status_panel = QFrame()
        status_panel.setObjectName("PanelBox")
        status_layout = QVBoxLayout(status_panel)
        status_layout.setContentsMargins(12, 9, 12, 9)
        status_layout.setSpacing(6)

        info_row = QHBoxLayout()
        self.current_task_label = QLabel("Current task: None")
        self.current_action_label = QLabel("Current action: Idle")
        self.current_action_label.setObjectName("HintLabel")
        info_row.addWidget(self.current_task_label, 1)
        info_row.addWidget(self.current_action_label)
        status_layout.addLayout(info_row)

        metrics_row = QHBoxLayout()
        self.steps_count_label = QLabel("Completed: 0 · Remaining: 0")
        self.steps_count_label.setObjectName("HintLabel")
        self.elapsed_label = QLabel("Elapsed: 00:00")
        self.elapsed_label.setObjectName("HintLabel")
        metrics_row.addWidget(self.steps_count_label, 1)
        metrics_row.addWidget(self.elapsed_label)
        status_layout.addLayout(metrics_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Idle — 0%")
        status_layout.addWidget(self.progress_bar)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(self.pause_current_task)
        self.resume_btn = QPushButton("Resume")
        self.resume_btn.clicked.connect(self.resume_current_task)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop_current_task)
        self.emergency_btn = QPushButton("Emergency Stop")
        self.emergency_btn.setObjectName("DangerButton")
        self.emergency_btn.clicked.connect(self.trigger_emergency_stop)
        self.reset_stop_btn = QPushButton("Reset Stop")
        self.reset_stop_btn.setVisible(False)
        self.reset_stop_btn.clicked.connect(self.reset_emergency_stop)

        controls.addWidget(self.pause_btn)
        controls.addWidget(self.resume_btn)
        controls.addWidget(self.stop_btn)
        controls.addStretch(1)
        controls.addWidget(self.reset_stop_btn)
        controls.addWidget(self.emergency_btn)
        status_layout.addLayout(controls)
        self.card_layout.addWidget(status_panel)

        # Tabs: Task Plan / Manual Tool / Activity / Screen / Permissions / History
        self.tabs = QTabWidget()

        # Tab 1: Generated Task Plan & Final Summary
        self.plan_tab = QWidget()
        plan_layout = QVBoxLayout(self.plan_tab)
        self.plan_list = QListWidget()
        self.plan_list.setWordWrap(True)
        self.plan_list.addItem("No task plan generated yet.")
        self.final_summary_label = QLabel("Final summary: Ready.")
        self.final_summary_label.setWordWrap(True)
        self.final_summary_label.setObjectName("HintLabel")
        plan_layout.addWidget(self.plan_list, 1)
        plan_layout.addWidget(self.final_summary_label)
        self.tabs.addTab(self.plan_tab, "Task Plan")

        # Tab 2: Manual Single-Tool Runner (Phase 4)
        self.manual_tab = QWidget()
        tool_layout = QVBoxLayout(self.manual_tab)
        tool_row = QHBoxLayout()
        self.tool_combo = QComboBox()
        if self._tool_executor is not None:
            for spec in self._tool_executor.registry.list_tools():
                self.tool_combo.addItem(f"{spec.name} [{spec.capability.value}]", spec.name)
        self.tool_args_edit = QLineEdit()
        self.tool_args_edit.setPlaceholderText('Arguments JSON, e.g. {"path": "..."} or {"url": "https://..."}')
        self.preview_action_btn = QPushButton("Preview Action")
        self.preview_action_btn.clicked.connect(self.preview_selected_tool)
        self.run_tool_btn = QPushButton("Run Approved Tool")
        self.run_tool_btn.setObjectName("PrimaryButton")
        self.run_tool_btn.clicked.connect(self.run_selected_tool)
        tool_row.addWidget(self.tool_combo, 1)
        tool_row.addWidget(self.tool_args_edit, 1)
        tool_row.addWidget(self.preview_action_btn)
        tool_row.addWidget(self.run_tool_btn)
        self.dry_run_cb = QCheckBox("Dry-Run Mode (preview & audit without executing)")
        self.dry_run_cb.setChecked(self._policy.dry_run)
        self.dry_run_cb.toggled.connect(self._on_dry_run_toggled)
        tool_layout.addLayout(tool_row)
        tool_layout.addWidget(self.dry_run_cb)
        tool_layout.addStretch(1)
        self.tabs.addTab(self.manual_tab, "Manual Tool")

        # Tab 3: Activity History
        self.activity_list = QListWidget()
        self.activity_list.setWordWrap(True)
        self.tabs.addTab(self.activity_list, "Activity")

        # Tab 4: Screenshot Preview
        self.screen_tab = QWidget()
        screen_layout = QVBoxLayout(self.screen_tab)
        self.screen_meta_label = QLabel("No screenshot captured yet. Captures occur only on explicit approval.")
        self.screen_meta_label.setWordWrap(True)
        self.screen_preview_label = QLabel("Screenshot preview unavailable")
        self.screen_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen_preview_label.setMinimumHeight(120)
        screen_layout.addWidget(self.screen_meta_label)
        screen_layout.addWidget(self.screen_preview_label, 1)
        self.tabs.addTab(self.screen_tab, "Screen")

        # Tab 5: Camera Preview & Capture (Phase 6)
        self.camera_tab = QWidget()
        cam_layout = QVBoxLayout(self.camera_tab)
        cam_btns = QHBoxLayout()
        self.cam_start_btn = QPushButton("Start Camera")
        self.cam_start_btn.clicked.connect(self.start_camera_preview)
        self.cam_capture_btn = QPushButton("Capture Image")
        self.cam_capture_btn.clicked.connect(self.capture_camera_photo)
        self.cam_analyze_btn = QPushButton("Analyze with Vision")
        self.cam_analyze_btn.clicked.connect(self.analyze_captured_photo)
        self.cam_stop_btn = QPushButton("Stop & Release")
        self.cam_stop_btn.clicked.connect(self.stop_camera_preview)
        for b in (self.cam_start_btn, self.cam_capture_btn, self.cam_analyze_btn, self.cam_stop_btn):
            cam_btns.addWidget(b)
        self.camera_meta_label = QLabel(
            "Camera inactive (denied by default). Never activates silently or transmits photos automatically."
        )
        if is_packaged_sensor_disabled():
            unavailable = "Camera capture is unavailable in this packaged preview."
            self.camera_meta_label.setText(unavailable)
            for button in (self.cam_start_btn, self.cam_capture_btn, self.cam_analyze_btn, self.cam_stop_btn):
                button.setEnabled(False)
                button.setToolTip(unavailable)
        self.camera_meta_label.setWordWrap(True)
        self.camera_preview_label = QLabel("Camera preview inactive")
        self.camera_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_preview_label.setMinimumHeight(110)
        cam_layout.addLayout(cam_btns)
        cam_layout.addWidget(self.camera_meta_label)
        cam_layout.addWidget(self.camera_preview_label, 1)
        self.tabs.addTab(self.camera_tab, "Camera")

        if self._mic_service is not None:
            self._mic_service.register_indicator_listener(self._on_mic_indicator)
        if self._camera_service is not None:
            self._camera_service.register_indicator_listener(self._on_camera_indicator)

        # Tab 6: Permissions Summary
        self.permission_panel = QWidget()
        perm_layout = QVBoxLayout(self.permission_panel)
        self.perm_summary_label = QLabel()
        self.perm_summary_label.setWordWrap(True)
        self.perm_requests_list = QListWidget()
        self.perm_requests_list.setWordWrap(True)
        perm_layout.addWidget(self.perm_summary_label)
        perm_layout.addWidget(self.perm_requests_list, 1)
        self.tabs.addTab(self.permission_panel, "Permissions")

        # Tab 6: SQLite Task History
        self.history_tab = QWidget()
        hist_layout = QVBoxLayout(self.history_tab)
        hist_btns = QHBoxLayout()
        self.delete_task_hist_btn = QPushButton("Delete Selected")
        self.delete_task_hist_btn.clicked.connect(self.delete_selected_task_history)
        self.clear_task_hist_btn = QPushButton("Clear Task History")
        self.clear_task_hist_btn.clicked.connect(self.clear_all_task_history)
        hist_btns.addStretch(1)
        hist_btns.addWidget(self.delete_task_hist_btn)
        hist_btns.addWidget(self.clear_task_hist_btn)
        self.history_list = QListWidget()
        self.history_list.setWordWrap(True)
        hist_layout.addLayout(hist_btns)
        hist_layout.addWidget(self.history_list, 1)
        self.tabs.addTab(self.history_tab, "Task History")

        # Tab 8: Teach Mode & Reusable Workflows (Phase 7)
        self.teach_tab = QWidget()
        teach_layout = QVBoxLayout(self.teach_tab)
        trow = QHBoxLayout()
        self.teach_app_edit = QLineEdit("notepad.exe")
        self.teach_app_edit.setPlaceholderText("Authorized app for Teach Mode")
        self.teach_start_btn = QPushButton("Start Teach Recording")
        self.teach_start_btn.clicked.connect(self.start_teach_recording)
        self.teach_stop_btn = QPushButton("Stop & Review")
        self.teach_stop_btn.clicked.connect(self.stop_teach_recording)
        self.teach_save_btn = QPushButton("Save Workflow")
        self.teach_save_btn.setObjectName("PrimaryButton")
        self.teach_save_btn.clicked.connect(self.save_taught_workflow)
        for wdg in (self.teach_app_edit, self.teach_start_btn, self.teach_stop_btn, self.teach_save_btn):
            trow.addWidget(wdg)
        self.teach_steps_list = QListWidget()
        wrow = QHBoxLayout()
        self.workflow_combo = QComboBox()
        self.run_wf_btn = QPushButton("Run Approved Workflow")
        self.run_wf_btn.clicked.connect(self.run_selected_workflow)
        self.refresh_wf_btn = QPushButton("Refresh")
        self.refresh_wf_btn.clicked.connect(self.refresh_workflows_combo)
        wrow.addWidget(self.workflow_combo, 1)
        wrow.addWidget(self.run_wf_btn)
        wrow.addWidget(self.refresh_wf_btn)
        teach_layout.addLayout(trow)
        teach_layout.addWidget(self.teach_steps_list, 1)
        teach_layout.addLayout(wrow)
        self.tabs.addTab(self.teach_tab, "Teach & Workflows")
        if self._teach_mode is not None:
            self._teach_mode.register_indicator_listener(self._on_teach_indicator)
        self.refresh_workflows_combo()

        self.card_layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.sensor_banner = QLabel("Sensors: Camera Off · Mic Off · Screen On-Demand Only")
        self.sensor_banner.setObjectName("HintLabel")
        footer.addWidget(self.sensor_banner, 1)
        footer.addWidget(
            self.add_resize_grip(), 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
        )
        self.card_layout.addLayout(footer)

        self._log_activity("Pop Agent Phase 5 ready. Sensitive permissions default to Denied.")
        self.refresh_permission_summary()
        self._refresh_history()
        self._sync_control_states()

    def update_shortcut_label(self, shortcut: str) -> None:
        self.shortcut_hint.setText(shortcut)

    def sync_autonomy_from_policy(self) -> None:
        self.autonomy_combo.blockSignals(True)
        idx = self.autonomy_combo.findData(self._policy.autonomy_level.value)
        if idx >= 0:
            self.autonomy_combo.setCurrentIndex(idx)
        self.autonomy_combo.blockSignals(False)
        self.refresh_permission_summary()

    def _on_autonomy_combo_changed(self) -> None:
        raw = str(self.autonomy_combo.currentData())
        self._policy.autonomy_level = AutonomyLevel(raw)
        self.autonomy_mode_changed.emit(raw)
        self.refresh_permission_summary()
        self._log_activity(f"Autonomy mode changed to '{raw}'.")

    def _invalidate_reviewed_plan(self) -> None:
        self._reviewed_bundle = None

    def _on_pin_toggled(self, checked: bool) -> None:
        self.pin_btn.setText("Pinned" if checked else "Pin")
        self.set_always_on_top(checked)
        self.pin_toggled.emit(checked)

    def _on_dry_run_toggled(self, checked: bool) -> None:
        self._policy.dry_run = checked
        self._log_activity(f"Dry-Run Mode {'enabled' if checked else 'disabled'}.")

    def _log_activity(self, message: str) -> None:
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
        self.activity_list.addItem(QListWidgetItem(f"[{stamp}] {message}"))
        self.activity_list.scrollToBottom()

    def _update_elapsed_label(self) -> None:
        if self._run_started_monotonic is None:
            return
        secs = int(max(0.0, time.monotonic() - self._run_started_monotonic))
        self.elapsed_label.setText(f"Elapsed: {secs // 60:02d}:{secs % 60:02d}")

    def refresh_permission_summary(self) -> None:
        denied = sum(
            1
            for cap in self._policy._levels  # noqa: SLF001
            if self._policy.get_level(cap) == PermissionLevel.DENIED
        )
        total = len(self._policy._levels)  # noqa: SLF001
        grants = self._permission_manager.active_grants()
        self.perm_summary_label.setText(
            f"Autonomy: {self._policy.autonomy_level.value} · "
            f"{denied}/{total} capabilities denied · "
            f"{len(grants)} active grant(s)."
        )
        self.perm_requests_list.clear()
        if not grants:
            self.perm_requests_list.addItem("No active session or always grants.")
        else:
            for g in grants:
                exp = g.expires_at.strftime("%H:%M:%S UTC") if g.expires_at else "no expiry"
                self.perm_requests_list.addItem(
                    f"{g.grant_id} · {g.capability.value} [{g.level.value}] · target={g.scope_target} · expires={exp}"
                )

    def _refresh_history(self) -> None:
        self.history_list.clear()
        if self._storage is not None:
            runs = self._storage.list_task_runs(limit=50)
            if runs:
                for run in runs:
                    item = QListWidgetItem(
                        f"{run.task_id} · [{run.status}] · ({run.duration_seconds:.1f}s) · {run.instruction}"
                    )
                    item.setData(Qt.ItemDataRole.UserRole, run.task_id)
                    self.history_list.addItem(item)
                return
        if not self._history_tasks:
            self.history_list.addItem("No tasks recorded yet.")
            return
        for task in reversed(self._history_tasks):
            item = QListWidgetItem(f"{task.task_id} · [{task.state.value}] · {task.goal}")
            item.setData(Qt.ItemDataRole.UserRole, task.task_id)
            self.history_list.addItem(item)

    def delete_selected_task_history(self) -> None:
        item = self.history_list.currentItem()
        if item is None or self._storage is None:
            return
        tid = item.data(Qt.ItemDataRole.UserRole)
        if tid:
            self._storage.delete_task_run(str(tid))
            self._refresh_history()

    def clear_all_task_history(self) -> None:
        if self._storage is not None:
            self._storage.clear_task_runs()
        self._history_tasks.clear()
        self._refresh_history()

    def _sync_control_states(self) -> None:
        stopped_global = self._emergency_stop.is_engaged
        busy_tool = self._tool_thread is not None
        busy_agent = self._agent_thread is not None
        busy = busy_tool or busy_agent
        self.activity_changed.emit(busy)
        task = self._current_task
        state = task.state if task is not None else None

        self.start_btn.setEnabled(not stopped_global and not busy)
        self.plan_btn.setEnabled(not stopped_global and not busy)
        self.run_tool_btn.setEnabled(not stopped_global and not busy and self._tool_executor is not None)
        self.preview_action_btn.setEnabled(not stopped_global and self._tool_executor is not None)
        self.pause_btn.setEnabled(
            not stopped_global
            and self._pause_event.is_set()
            and (busy_agent or state in {TaskState.CREATED, TaskState.AWAITING_APPROVAL, TaskState.RUNNING})
        )
        self.resume_btn.setEnabled(
            not stopped_global and (not self._pause_event.is_set() or state == TaskState.PAUSED)
        )
        self.stop_btn.setEnabled(
            not stopped_global
            and (
                busy
                or state in {TaskState.CREATED, TaskState.AWAITING_APPROVAL, TaskState.RUNNING, TaskState.PAUSED}
            )
        )
        self.reset_stop_btn.setVisible(stopped_global)

        if stopped_global:
            self.mode_badge.setText("EMERGENCY STOPPED")
            self.mode_badge.setObjectName("StatusBadgeDanger")
        elif busy_agent:
            self.mode_badge.setText("Executing")
            self.mode_badge.setObjectName("StatusBadgeWarn")
        else:
            self.mode_badge.setText("Ready")
            self.mode_badge.setObjectName("StatusBadgeSafe")
        self.mode_badge.style().unpolish(self.mode_badge)
        self.mode_badge.style().polish(self.mode_badge)

    # --- Manual tool runner (Phase 4) ---
    def _parse_tool_args(self) -> dict[str, object] | None:
        raw = self.tool_args_edit.text().strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            self._log_activity(f"Invalid tool arguments JSON: {exc}")
            return None
        if not isinstance(parsed, dict):
            self._log_activity("Tool arguments must be a JSON object.")
            return None
        return parsed

    def preview_selected_tool(self) -> None:
        if self._tool_executor is None:
            return
        tool_name = str(self.tool_combo.currentData())
        args = self._parse_tool_args()
        if args is None:
            return
        try:
            spec, preview = self._tool_executor.preview_action(tool_name, args)
        except Exception as exc:
            self._log_activity(f"Preview blocked: {exc}")
            self.permission_card.setVisible(False)
            return

        self._pending_tool_name = tool_name
        self._pending_tool_args = args
        self._pending_request = PermissionRequest(
            task_id=self._current_task.task_id if self._current_task else "manual_preview",
            mode=AssistantMode.POP,
            capability=spec.capability,
            action_preview=preview,
            session_id=self._session_id,
            arguments=args,
        )
        strict_one_use = (
            preview.risk_level == RiskLevel.CRITICAL
            or preview.sensitive_type in EXPLICIT_CONFIRMATION_OPERATIONS
        )
        self.card_allow_session_btn.setEnabled(not strict_one_use)
        self.perm_card_details.setText(
            f"Tool: {spec.name} | Capability: {preview.capability.value} | Risk: {preview.risk_level.value.upper()}\n"
            f"Target: {preview.target} | Destination: {preview.destination} | Reversible: {preview.reversible}\n"
            f"Consequences: {preview.consequences}"
        )
        self.permission_card.setVisible(True)
        self.current_action_label.setText(f"Previewing: {spec.name}")

    def _deny_inline_card(self) -> None:
        self.permission_card.setVisible(False)
        self._pending_request = None
        self._log_activity(f"Denied previewed tool '{self._pending_tool_name}' in Pop card.")

    def _allow_once_inline_card(self) -> None:
        if self._pending_request is None:
            return
        cap = self._pending_request.capability
        if self._policy.get_level(cap) == PermissionLevel.DENIED:
            self._policy.set_level(cap, PermissionLevel.ASK_EVERY_TIME)
        prompt = self._permission_manager._approval_prompt  # noqa: SLF001
        if isinstance(prompt, QtApprovalPrompt):
            prompt.queue_inline_approval(
                cap, self._pending_request.action_preview.target, PermissionLevel.ASK_EVERY_TIME
            )
        self.permission_card.setVisible(False)
        self._execute_tool_async(self._pending_tool_name, self._pending_tool_args)

    def _allow_session_inline_card(self) -> None:
        if self._pending_request is None:
            return
        cap = self._pending_request.capability
        if self._policy.get_level(cap) == PermissionLevel.DENIED:
            self._policy.set_level(cap, PermissionLevel.ALLOW_FOR_SESSION)
        prompt = self._permission_manager._approval_prompt  # noqa: SLF001
        if isinstance(prompt, QtApprovalPrompt):
            prompt.queue_inline_approval(
                cap, self._pending_request.action_preview.target, PermissionLevel.ALLOW_FOR_SESSION
            )
        self.permission_card.setVisible(False)
        self.refresh_permission_summary()
        self._execute_tool_async(self._pending_tool_name, self._pending_tool_args)

    def run_selected_tool(self) -> None:
        tool_name = str(self.tool_combo.currentData())
        args = self._parse_tool_args()
        if args is None:
            return
        self._execute_tool_async(tool_name, args)

    def _execute_tool_async(self, tool_name: str, args: dict[str, object]) -> None:
        if self._tool_executor is None or self._tool_thread is not None:
            return
        if self._emergency_stop.is_engaged:
            self._log_activity("Blocked: Emergency Stop is active.")
            return

        token = CancellationToken(f"tool_{uuid4().hex[:8]}")
        self._emergency_stop.register_token(token)
        task_id = self._current_task.task_id if self._current_task else f"manual_{uuid4().hex[:8]}"

        if tool_name.startswith("capture_"):
            self._set_screen_indicator(True)

        self.current_action_label.setText(f"Running: {tool_name}…")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat(f"Running {tool_name}…")

        thread = QThread(self)
        worker = ToolExecutionWorker(
            executor=self._tool_executor,
            tool_name=tool_name,
            arguments=args,
            task_id=task_id,
            session_id=self._session_id,
            cancellation_token=token,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.execution_completed.connect(self._on_tool_completed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_tool_refs, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)

        self._tool_thread = thread
        self._tool_worker = worker
        self._tool_token = token
        self._sync_control_states()
        thread.start()

    @Slot(object)
    def _on_tool_completed(self, result_obj: object) -> None:
        self._set_screen_indicator(False)
        self.progress_bar.setRange(0, 100)
        if not isinstance(result_obj, ToolExecutionResult):
            return
        if result_obj.dry_run:
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Dry-Run Simulated")
            self.current_action_label.setText(f"Dry-run: {result_obj.tool_name}")
            self._log_activity(f"[DRY-RUN] {result_obj.error}")
        elif result_obj.ok:
            self.progress_bar.setValue(100)
            self.progress_bar.setFormat("Action Completed")
            self.current_action_label.setText(f"Completed: {result_obj.tool_name}")
            if isinstance(result_obj.data, CapturedScreenshot):
                self._show_screenshot_preview(result_obj.data)
            summary = repr(result_obj.data)
            if len(summary) > 180:
                summary = summary[:177] + "..."
            self._log_activity(f"[OK] {result_obj.tool_name} -> {summary}")
        else:
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Blocked / Failed")
            self.current_action_label.setText(f"Blocked: {result_obj.tool_name}")
            self._log_activity(f"[BLOCKED] {result_obj.tool_name}: {result_obj.error}")
        self.refresh_permission_summary()

    @Slot()
    def _clear_tool_refs(self) -> None:
        self._tool_thread = None
        self._tool_worker = None
        self._tool_token = None
        self._sync_control_states()

    # --- Autonomous Task Planning & Execution (Phase 5) ---
    def _current_model_config(self) -> ModelGenerationConfig:
        if self._model_config_supplier is not None:
            return self._model_config_supplier()
        return ModelGenerationConfig(
            provider_id=self._selected_provider_id,
            model=self._selected_model_id,
            endpoint="http://127.0.0.1:1234/v1",
        )

    def generate_plan_for_review(self) -> None:
        self._launch_agent_run(plan_only=True)

    def start_task(self) -> None:
        self._launch_agent_run(plan_only=False)

    def _launch_agent_run(self, *, plan_only: bool) -> None:
        instruction = self.task_input.text().strip()
        if not instruction:
            self._log_activity("Enter a task instruction before starting.")
            return
        if self._emergency_stop.is_engaged:
            self._log_activity("Blocked: Emergency Stop is active. Reset explicitly first.")
            return
        if self._agent_thread is not None:
            return

        try:
            task = self._lifecycle.create_task(AssistantMode.POP, instruction)
        except LifecycleError as exc:
            self._log_activity(f"Cannot create task: {exc}")
            return

        self._current_task = task
        self._history_tasks.append(task)
        cfg = self._current_model_config()

        # If no AI model is configured and no reviewed plan is loaded, stay honest and pause.
        if self._agent_engine is None or (not cfg.model.strip() and self._reviewed_bundle is None):
            self._lifecycle.transition(task.task_id, TaskState.PAUSED)
            self.current_task_label.setText(f"Current task: {task.goal}")
            self.current_action_label.setText(
                "Action: No AI model configured (select model in Settings -> AI Providers)"
            )
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Paused — Select AI Model or use Manual Tool")
            self.final_summary_label.setText(
                "Final summary: Paused without execution because no AI model is configured."
            )
            self._log_activity(
                f"Registered {task.task_id}: '{task.goal}'. No AI model selected; paused safely."
            )
            self._refresh_history()
            self._sync_control_states()
            return

        self._pause_event.set()
        self.current_task_label.setText(f"Current task: {task.goal}")
        self.current_action_label.setText("Current action: Planning…")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("0% — Planning")
        self.final_summary_label.setText("Final summary: Running…")
        self._run_started_monotonic = time.monotonic()
        self._elapsed_timer.start()
        self.tabs.setCurrentWidget(self.plan_tab)

        bundle = self._reviewed_bundle if not plan_only else None
        if not plan_only:
            self._reviewed_bundle = None

        thread = QThread(self)
        worker = AgentTaskWorker(
            engine=self._agent_engine,
            instruction=instruction,
            task=task,
            session_id=self._session_id,
            model_config=cfg,
            pause_event=self._pause_event,
            pre_planned=bundle,
            plan_only=plan_only,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.status_changed.connect(self._on_agent_status, Qt.ConnectionType.QueuedConnection)
        worker.plan_ready.connect(self._on_agent_plan_ready, Qt.ConnectionType.QueuedConnection)
        worker.step_updated.connect(self._on_agent_step_updated, Qt.ConnectionType.QueuedConnection)
        worker.run_completed.connect(self._on_agent_completed, Qt.ConnectionType.QueuedConnection)
        worker.run_failed.connect(self._on_agent_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_agent_refs, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)

        self._agent_thread = thread
        self._agent_worker = worker
        self._sync_control_states()
        thread.start()

    @Slot(str)
    def _on_agent_status(self, message: str) -> None:
        self.current_action_label.setText(f"Current action: {message}")
        self._log_activity(message)

    @Slot(object)
    def _on_agent_plan_ready(self, plan_obj: object) -> None:
        if not isinstance(plan_obj, TaskPlan):
            return
        self._render_plan(plan_obj)

    @Slot(int, object)
    def _on_agent_step_updated(self, index: int, step_obj: object) -> None:
        del index
        if isinstance(step_obj, PlannedStep):
            if self._current_task is not None:
                self._log_activity(
                    f"[{step_obj.status.value.upper()}] {step_obj.step_id}: {step_obj.title}"
                    + (f" — {step_obj.result_summary}" if step_obj.result_summary else "")
                )
        if self._reviewed_bundle is not None:
            self._render_plan(self._reviewed_bundle[1])

    def _render_plan(self, plan: TaskPlan) -> None:
        self.plan_list.clear()
        total = len(plan.steps)
        completed = sum(1 for s in plan.steps if s.status == StepStatus.COMPLETED)
        remaining = max(0, total - completed)
        for s in plan.steps:
            tool = s.tool_call.tool_name if s.tool_call else "none"
            self.plan_list.addItem(f"[{s.status.value.upper()}] {s.step_id} ({tool}): {s.title}")
        pct = int((completed / total) * 100) if total else 0
        self.progress_bar.setValue(pct)
        self.progress_bar.setFormat(f"{pct}% ({completed}/{total} steps)")
        self.steps_count_label.setText(f"Completed: {completed} · Remaining: {remaining}")

    @Slot(object)
    def _on_agent_completed(self, payload: object) -> None:
        self._elapsed_timer.stop()
        self._update_elapsed_label()
        if isinstance(payload, tuple) and len(payload) == 3 and isinstance(payload[1], TaskPlan):
            self._reviewed_bundle = payload
            plan = payload[1]
            self._render_plan(plan)
            self.current_action_label.setText("Plan ready for review (click Start Task to execute)")
            self.final_summary_label.setText(
                f"Plan ready: {len(plan.steps)} step(s). Review above and click Start Task to execute."
            )
            self._log_activity(f"Generated plan with {len(plan.steps)} step(s) for review.")
            return

        if isinstance(payload, AgentRunReport):
            if payload.plan is not None:
                self._render_plan(payload.plan)
            self.current_action_label.setText(f"Finished: {payload.status.value}")
            self.final_summary_label.setText(f"Final summary: {payload.final_summary}")
            self._log_activity(payload.final_summary)
            self._refresh_history()
            self.refresh_permission_summary()

    @Slot(str)
    def _on_agent_failed(self, err: str) -> None:
        self._elapsed_timer.stop()
        self._update_elapsed_label()
        self.current_action_label.setText("Action: Planning / execution blocked")
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Blocked")
        self.final_summary_label.setText(f"Final summary: Blocked — {err}")
        self._log_activity(f"[BLOCKED] {err}")
        self._refresh_history()

    @Slot()
    def _clear_agent_refs(self) -> None:
        self._agent_thread = None
        self._agent_worker = None
        self._sync_control_states()

    def wait_for_tool_idle(self, timeout_ms: int = 2000) -> None:
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        while (self._tool_thread is not None or self._agent_thread is not None) and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.01)
        QApplication.processEvents()
        for t_attr, clear_fn in (
            ("_tool_thread", self._clear_tool_refs),
            ("_agent_thread", self._clear_agent_refs),
            ("_stt_thread", self._clear_stt_refs),
        ):
            thread = getattr(self, t_attr)
            if thread is not None:
                try:
                    thread.quit()
                    thread.wait(250)
                except RuntimeError:
                    pass
                clear_fn()

    def _on_mic_indicator(self, active: bool, _rms: float) -> None:
        if active:
            self.mic_indicator.setText("Mic: RECORDING")
            self.mic_indicator.setObjectName("StatusBadgeDanger")
            self.voice_btn.setText("Stop Voice")
        else:
            self.mic_indicator.setText("Mic: Off")
            self.mic_indicator.setObjectName("StatusBadgeSafe")
            self.voice_btn.setText("Voice")
        self.mic_indicator.style().unpolish(self.mic_indicator)
        self.mic_indicator.style().polish(self.mic_indicator)

    def _on_camera_indicator(self, active: bool, device_name: str) -> None:
        if active:
            self.camera_indicator.setText("Cam: ACTIVE")
            self.camera_indicator.setObjectName("StatusBadgeDanger")
        else:
            self.camera_indicator.setText("Cam: Off")
            self.camera_indicator.setObjectName("StatusBadgeSafe")
        self.camera_indicator.style().unpolish(self.camera_indicator)
        self.camera_indicator.style().polish(self.camera_indicator)

    def toggle_voice_instruction(self) -> None:
        if self._mic_service is None:
            self._log_activity("Voice service is not available.")
            return
        if self._mic_service.is_recording:
            wav = self._mic_service.stop_recording()
            self._start_voice_transcription(wav)
            return
        try:
            dev = self._settings.mic_device_id if self._settings else None
            self._mic_service.select_device(dev or None)
            self._mic_service.start_recording(
                task_id=f"pop_voice_{uuid4().hex[:8]}",
                session_id=self._session_id,
            )
            self._log_activity("Pop voice recording started (visible indicator active).")
        except Exception as exc:
            self._log_activity(f"Pop voice recording blocked/failed: {exc}")
            self.current_action_label.setText(f"Action: {exc}")

    def _start_voice_transcription(self, wav_bytes: bytes) -> None:
        if self._speech_service is None:
            self._log_activity(f"Recorded {len(wav_bytes)} WAV bytes; speech recognizer unavailable.")
            return
        if self._stt_thread is not None:
            return
        stt_mode_raw = self._settings.stt_mode if self._settings else "local_whisper_http"
        try:
            mode = STTBackendMode(stt_mode_raw)
        except ValueError:
            mode = STTBackendMode.LOCAL_WHISPER_HTTP
        endpoint = (
            self._settings.stt_endpoint
            if self._settings
            else "http://127.0.0.1:8000/v1/audio/transcriptions"
        )
        local_model = self._settings.stt_local_model_path if self._settings else ""
        offline = self._settings.offline_mode if self._settings else False

        thread = QThread(self)
        worker = SpeechTranscribeWorker(
            speech_service=self._speech_service,
            wav_bytes=wav_bytes,
            mode=mode,
            local_model_path=local_model,
            endpoint=endpoint,
            cloud_provider=self._selected_provider_id,
            offline_mode=offline,
            cancellation_token=CancellationToken(f"pop_stt_{uuid4().hex[:8]}"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.transcription_ready.connect(self._on_voice_transcribed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_stt_refs, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)
        self._stt_thread = thread
        self._stt_worker = worker
        thread.start()

    @Slot(object)
    def _on_voice_transcribed(self, result_obj: object) -> None:
        if not isinstance(result_obj, SpeechTranscriptionResult):
            return
        if result_obj.ok and result_obj.text.strip():
            self.task_input.setText(result_obj.text.strip())
            self._log_activity(f"Transcribed Pop voice instruction via {result_obj.backend_name}.")
        else:
            self._log_activity(f"Pop voice transcription error: {result_obj.error or 'Empty speech'}")

    @Slot()
    def _clear_stt_refs(self) -> None:
        self._stt_thread = None
        self._stt_worker = None

    def start_camera_preview(self) -> None:
        if self._camera_service is None:
            return
        try:
            dev = self._settings.camera_device_id if self._settings else None
            self._camera_service.select_camera(dev or None)
            name = self._camera_service.start_camera(
                task_id=f"pop_cam_{uuid4().hex[:8]}",
                session_id=self._session_id,
                on_frame=self._on_camera_frame,
            )
            self.camera_meta_label.setText(f"Camera active: {name} (visible indicator on)")
            self._log_activity(f"Camera started: {name}")
        except Exception as exc:
            self.camera_meta_label.setText(f"Camera blocked/unavailable: {exc}")
            self._log_activity(f"Camera start failed: {exc}")

    def capture_camera_photo(self) -> CapturedPhoto | None:
        if self._camera_service is None:
            return None
        try:
            photo = self._camera_service.capture_image(
                task_id=f"pop_cap_{uuid4().hex[:8]}",
                session_id=self._session_id,
            )
            pix = QPixmap()
            if pix.loadFromData(photo.png_bytes, "PNG"):
                self.camera_preview_label.setPixmap(
                    pix.scaled(380, 170, Qt.AspectRatioMode.KeepAspectRatio)
                )
            self.camera_meta_label.setText(
                f"Captured photo ({photo.width}x{photo.height}) at {photo.captured_at}"
            )
            self._log_activity(f"Captured single camera photo ({photo.width}x{photo.height}).")
            return photo
        except Exception as exc:
            self.camera_meta_label.setText(f"Capture failed: {exc}")
            return None

    def analyze_captured_photo(self) -> None:
        if self._camera_service is None:
            return
        photo = self._camera_service.last_photo
        if photo is None:
            self.camera_meta_label.setText("Capture an image before analyzing.")
            return
        cfg = self._current_model_config()
        try:
            ok, msg = self._camera_service.prepare_vision_analysis(
                photo=photo,
                model=None,
                config=cfg,
                task_id=f"pop_vision_{uuid4().hex[:8]}",
                session_id=self._session_id,
            )
            self.camera_meta_label.setText(msg)
            self._log_activity(msg)
        except Exception as exc:
            self.camera_meta_label.setText(f"Vision analysis unavailable: {exc}")
            self._log_activity(f"Vision analysis blocked/unavailable: {exc}")

    def stop_camera_preview(self) -> None:
        if self._camera_service is not None:
            self._camera_service.stop_camera()
            self.camera_preview_label.setText("Camera stopped and released.")
            self.camera_meta_label.setText("Camera stopped and resources released.")

    def _on_camera_frame(self, png_bytes: bytes, _w: int, _h: int) -> None:
        pix = QPixmap()
        if pix.loadFromData(png_bytes, "PNG"):
            self.camera_preview_label.setPixmap(
                pix.scaled(380, 170, Qt.AspectRatioMode.KeepAspectRatio)
            )

    def _set_screen_indicator(self, active: bool) -> None:
        if active:
            self.screen_indicator.setText("Screen: Capture Active")
            self.screen_indicator.setObjectName("StatusBadgeDanger")
        else:
            self.screen_indicator.setText("Screen: Inactive")
            self.screen_indicator.setObjectName("StatusBadgeSafe")
        self.screen_indicator.style().unpolish(self.screen_indicator)
        self.screen_indicator.style().polish(self.screen_indicator)

    def _show_screenshot_preview(self, shot: CapturedScreenshot) -> None:
        pixmap = QPixmap()
        if pixmap.loadFromData(shot.png_bytes, "PNG"):
            scaled = pixmap.scaled(
                420,
                190,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.screen_preview_label.setPixmap(scaled)
        self.screen_meta_label.setText(
            f"Captured {shot.mode_label} ({shot.width}x{shot.height} px, {len(shot.png_bytes)} bytes) at {shot.captured_at}"
        )
        self.tabs.setCurrentWidget(self.screen_tab)

    def set_model_context(self, provider_id: str, model_id: str) -> None:
        try:
            self._selected_provider_id = ProviderId(provider_id)
        except ValueError:
            self._selected_provider_id = ProviderId.LM_STUDIO
        self._selected_model_id = model_id.strip()
        self.model_badge.setText(f"Model: {self._selected_model_id or 'None'}")

    def pause_current_task(self) -> None:
        self._pause_event.clear()
        if self._current_task is not None:
            try:
                self._lifecycle.transition(self._current_task.task_id, TaskState.PAUSED)
            except LifecycleError:
                pass
        self.current_action_label.setText("Action: Paused by user")
        self._log_activity("Paused task execution.")
        self._refresh_history()
        self._sync_control_states()

    def resume_current_task(self) -> None:
        self._pause_event.set()
        if self._current_task is not None and self._current_task.state == TaskState.PAUSED:
            try:
                self._lifecycle.transition(self._current_task.task_id, TaskState.RUNNING)
            except LifecycleError:
                pass
        self.current_action_label.setText("Action: Resumed")
        self._log_activity("Resumed task execution.")
        self._refresh_history()
        self._sync_control_states()

    def stop_current_task(self) -> None:
        self._pause_event.set()
        if self._tool_token is not None:
            self._tool_token.cancel("Stopped by user in Pop UI")
        if self._current_task is not None:
            try:
                self._lifecycle.cancel_task(self._current_task.task_id, "Stopped by user in Pop UI")
                self.current_action_label.setText("Action: Stopped by user")
                self.progress_bar.setFormat("Stopped")
                self._log_activity(f"Stopped {self._current_task.task_id}.")
            except LifecycleError as exc:
                self._log_activity(f"Stop ignored: {exc}")
        self._elapsed_timer.stop()
        self._refresh_history()
        self._sync_control_states()

    def trigger_emergency_stop(self) -> None:
        self._pause_event.set()
        self.permission_card.setVisible(False)
        self._pending_request = None
        prompt = self._permission_manager._approval_prompt  # noqa: SLF001
        if isinstance(prompt, QtApprovalPrompt):
            prompt.cancel_pending()
        if self._tool_token is not None:
            self._tool_token.cancel("EMERGENCY STOP")
        self._lifecycle.trigger_emergency_stop("User triggered Emergency Stop")
        self._set_screen_indicator(False)
        self._on_mic_indicator(False, 0.0)
        self._on_camera_indicator(False, "")
        self._on_teach_indicator(False, False, "")
        self._elapsed_timer.stop()
        self.current_action_label.setText("Action: EMERGENCY STOPPED")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Emergency Stopped")
        self._log_activity(
            "EMERGENCY STOP engaged: tasks halted, capture/browser stopped, inputs released; explicit reset required."
        )
        self._refresh_history()
        self._sync_control_states()

    def reset_emergency_stop(self) -> None:
        reply = QMessageBox.question(
            self,
            "Reset Emergency Stop",
            "Confirm you want to clear the Emergency Stop latch and return Pop to ready state?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._emergency_stop.reset(confirmed_by_user=True)
        self.emergency_stop_reset.emit()
        self.current_action_label.setText("Action: Idle (Emergency Stop cleared)")
        self.progress_bar.setFormat("Idle — 0%")
        self._log_activity("Emergency Stop reset after explicit user confirmation.")
        self._sync_control_states()

    def show_floating(self) -> None:
        super().show_floating()
        self.task_input.setFocus()

    def _on_profile_changed(self) -> None:
        pid = str(self.profile_combo.currentData() or "general")
        if self._settings is not None:
            self._settings.active_agent_profile = pid
        if self._agent_engine is not None:
            prof = self._agent_engine.set_active_profile(pid)
            self._log_activity(f"Switched Pop specialized profile to '{prof.name}'.")

    def _on_teach_indicator(self, active: bool, paused: bool, reason: str) -> None:
        if active and paused:
            self.teach_indicator.setText("Teach: PAUSED")
            self.teach_indicator.setObjectName("StatusBadgeWarn")
        elif active:
            self.teach_indicator.setText("Teach: RECORDING")
            self.teach_indicator.setObjectName("StatusBadgeDanger")
        else:
            self.teach_indicator.setText("Teach: Off")
            self.teach_indicator.setObjectName("StatusBadgeSafe")
        self.teach_indicator.style().unpolish(self.teach_indicator)
        self.teach_indicator.style().polish(self.teach_indicator)
        if reason:
            self._log_activity(reason)

    def start_teach_recording(self) -> None:
        if self._teach_mode is None:
            return
        try:
            self._teach_mode.start_recording(
                authorized_app=self.teach_app_edit.text().strip(),
                scopes={TeachScope.APP_OPEN, TeachScope.UI_INTERACTIONS, TeachScope.FILE_OPERATIONS, TeachScope.CONNECTOR_OPERATIONS},
            )
            self.teach_steps_list.clear()
        except Exception as exc:
            self._log_activity(f"Teach Mode blocked: {exc}")

    def stop_teach_recording(self) -> None:
        if self._teach_mode is None:
            return
        actions = self._teach_mode.stop_recording()
        self.teach_steps_list.clear()
        for act in actions:
            self.teach_steps_list.addItem(f"[{act.scope.value}] {act.tool_name}: {act.summary}")

    def save_taught_workflow(self) -> None:
        if self._teach_mode is None or self._workflow_engine is None:
            return
        try:
            wf = self._teach_mode.build_workflow(
                name=self.task_input.text().strip() or f"Workflow for {self.teach_app_edit.text().strip()}",
            )
            self._workflow_engine.save_workflow(wf, approve=False)
            self.refresh_workflows_combo()
            self._log_activity(f"Saved Teach Mode workflow draft '{wf.name}' (approve in Settings -> Memory -> Workflows).")
        except Exception as exc:
            self._log_activity(f"Could not save taught workflow: {exc}")

    def refresh_workflows_combo(self) -> None:
        if not hasattr(self, "workflow_combo"):
            return
        self.workflow_combo.clear()
        if self._workflow_engine is None:
            return
        for wf in self._workflow_engine.list_workflows():
            state = "Approved" if wf.approved else "Draft"
            self.workflow_combo.addItem(f"{wf.name} [{state}]", wf.workflow_id)

    def run_selected_workflow(self) -> None:
        if self._workflow_engine is None:
            return
        wf_id = str(self.workflow_combo.currentData() or "")
        if not wf_id:
            return
        try:
            res = self._workflow_engine.run_workflow(wf_id)
            self._log_activity(f"Workflow '{res.workflow_name}' finished with status '{res.status}'.")
        except Exception as exc:
            self._log_activity(f"Workflow blocked/failed: {exc}")
