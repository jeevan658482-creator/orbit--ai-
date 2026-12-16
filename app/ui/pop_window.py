"""Independent floating Pop Agent window and trusted PySide6 approval prompt."""

from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.agent.contracts import Phase3PlanningFoundation, detect_model_capabilities
from app.core.contracts import AssistantMode, TaskContract, TaskState
from app.core.lifecycle import EmergencyStopController, LifecycleError, TaskLifecycleManager
from app.models.contracts import ModelDescriptor, ProviderId
from app.models.providers import infer_model_capabilities
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import ApprovalResponse, PermissionLevel, PermissionRequest
from app.ui.floating_base import FloatingPopupBase


class TrustedPermissionDialog(QDialog):
    """Modal trusted UI prompt displaying ActionPreview before user consent."""

    def __init__(self, request: PermissionRequest, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Orbit Trusted Permission Request")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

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

        buttons = QDialogButtonBox()
        deny_btn = buttons.addButton("Deny", QDialogButtonBox.ButtonRole.RejectRole)
        approve_btn = buttons.addButton("Approve Once", QDialogButtonBox.ButtonRole.AcceptRole)
        deny_btn.setDefault(True)
        deny_btn.setAutoDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        approve_btn.setToolTip("Grant one-use approval for this exact target only.")
        layout.addWidget(buttons)


class QtApprovalPrompt:
    """ApprovalPrompt adapter backed by TrustedPermissionDialog on the UI thread."""

    def __init__(self, parent_provider: QWidget | None = None) -> None:
        self._parent = parent_provider

    def request_approval(self, request: PermissionRequest) -> ApprovalResponse:
        dialog = TrustedPermissionDialog(request, parent=self._parent)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if not accepted:
            return ApprovalResponse(
                approved=False,
                grant_level=PermissionLevel.DENIED,
                approved_by_trusted_ui=True,
                reason="Denied by user in trusted dialog.",
            )
        return ApprovalResponse(
            approved=True,
            grant_level=PermissionLevel.ASK_EVERY_TIME,
            approved_by_trusted_ui=True,
            reason="Approved once in trusted dialog.",
        )


class PopAgentWindow(FloatingPopupBase):
    """Independent floating Pop Agent window with lifecycle, permissions, and history."""

    open_settings_requested = Signal()
    open_chat_requested = Signal()
    pin_toggled = Signal(bool)

    DEFAULT_WIDTH = 680
    DEFAULT_HEIGHT = 540

    def __init__(
        self,
        *,
        lifecycle: TaskLifecycleManager,
        emergency_stop: EmergencyStopController,
        permission_manager: PermissionManager,
        policy: PermissionPolicy,
        planner_foundation: Phase3PlanningFoundation | None = None,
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
        self._planner = planner_foundation or Phase3PlanningFoundation()
        self._current_task: TaskContract | None = None
        self._history_tasks: list[TaskContract] = []
        self._selected_provider_id = ProviderId.LM_STUDIO
        self._selected_model_id = ""

        self.setObjectName("PopAgentWindow")
        self.setMinimumSize(540, 440)
        self.resize(self.DEFAULT_WIDTH, self.DEFAULT_HEIGHT)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        self.title_label = QLabel("Pop Agent")
        self.title_label.setObjectName("TitleLabel")

        self.mode_badge = QLabel("Phase 2 Shell · Execution Disabled")
        self.mode_badge.setObjectName("StatusBadgeWarn")

        self.shortcut_hint = QLabel(shortcut_label)
        self.shortcut_hint.setObjectName("HintLabel")

        self.pin_btn = QPushButton("Pinned" if always_on_top else "Pin")
        self.pin_btn.setObjectName("ToolIconButton")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(always_on_top)
        self.pin_btn.toggled.connect(self._on_pin_toggled)

        self.chat_switch_btn = QPushButton("Chat")
        self.chat_switch_btn.setObjectName("ToolIconButton")
        self.chat_switch_btn.clicked.connect(self.open_chat_requested.emit)

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setObjectName("ToolIconButton")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        self.hide_btn = QPushButton("Esc")
        self.hide_btn.setObjectName("ToolIconButton")
        self.hide_btn.clicked.connect(self.hide_floating)

        header.addWidget(self.title_label)
        header.addWidget(self.mode_badge)
        header.addWidget(self.shortcut_hint)
        header.addStretch(1)
        header.addWidget(self.pin_btn)
        header.addWidget(self.chat_switch_btn)
        header.addWidget(self.settings_btn)
        header.addWidget(self.hide_btn)
        self.card_layout.addLayout(header)

        # Task instruction composer
        task_box = QFrame()
        task_box.setObjectName("ComposerBox")
        task_layout = QHBoxLayout(task_box)
        task_layout.setContentsMargins(10, 8, 10, 8)
        task_layout.setSpacing(8)

        self.task_input = QLineEdit()
        self.task_input.setPlaceholderText("Enter a task instruction for Pop (Planner arrives in Phase 5)…")
        self.task_input.returnPressed.connect(self.start_task)

        self.start_btn = QPushButton("Start Task")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self.start_task)

        task_layout.addWidget(self.task_input, 1)
        task_layout.addWidget(self.start_btn)
        self.card_layout.addWidget(task_box)

        # Progress + Controls bar
        status_panel = QFrame()
        status_panel.setObjectName("PanelBox")
        status_layout = QVBoxLayout(status_panel)
        status_layout.setContentsMargins(12, 10, 12, 10)
        status_layout.setSpacing(8)

        info_row = QHBoxLayout()
        self.current_task_label = QLabel("Current task: None")
        self.current_action_label = QLabel("Current action: Idle (Phase 2 UI only)")
        self.current_action_label.setObjectName("HintLabel")
        info_row.addWidget(self.current_task_label, 1)
        info_row.addWidget(self.current_action_label)
        status_layout.addLayout(info_row)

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

        # Tabs: Live Activity / Permissions / Task History
        self.tabs = QTabWidget()

        self.activity_list = QListWidget()
        self.activity_list.setWordWrap(True)
        self.tabs.addTab(self.activity_list, "Live Activity")

        self.permission_panel = QWidget()
        perm_layout = QVBoxLayout(self.permission_panel)
        perm_layout.setContentsMargins(6, 6, 6, 6)
        perm_layout.setSpacing(8)
        self.perm_summary_label = QLabel()
        self.perm_summary_label.setWordWrap(True)
        self.perm_requests_list = QListWidget()
        self.perm_requests_list.setWordWrap(True)
        self.perm_requests_list.addItem(
            "No active permission requests. Sensitive capabilities remain denied by default."
        )
        perm_layout.addWidget(self.perm_summary_label)
        perm_layout.addWidget(self.perm_requests_list, 1)
        self.tabs.addTab(self.permission_panel, "Permissions")

        self.history_list = QListWidget()
        self.history_list.setWordWrap(True)
        self.tabs.addTab(self.history_list, "Task History")

        self.card_layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.sensor_banner = QLabel("Sensors: Camera Off · Mic Off · Computer Control Disabled (Phase 2)")
        self.sensor_banner.setObjectName("HintLabel")
        footer.addWidget(self.sensor_banner, 1)
        footer.addWidget(self.add_resize_grip(), 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self.card_layout.addLayout(footer)

        self._log_activity("Pop Agent Phase 2 UI ready. Computer control and planner are disabled.")
        self.refresh_permission_summary()
        self._sync_control_states()

    def update_shortcut_label(self, shortcut: str) -> None:
        self.shortcut_hint.setText(shortcut)

    def _on_pin_toggled(self, checked: bool) -> None:
        self.pin_btn.setText("Pinned" if checked else "Pin")
        self.set_always_on_top(checked)
        self.pin_toggled.emit(checked)

    def _log_activity(self, message: str) -> None:
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
        self.activity_list.addItem(QListWidgetItem(f"[{stamp}] {message}"))
        self.activity_list.scrollToBottom()

    def refresh_permission_summary(self) -> None:
        denied = sum(
            1
            for cap in self._policy._levels  # noqa: SLF001 - intentional policy readout
            if self._policy.get_level(cap) == PermissionLevel.DENIED
        )
        total = len(self._policy._levels)  # noqa: SLF001
        self.perm_summary_label.setText(
            f"Autonomy: {self._policy.autonomy_level.value} · "
            f"{denied}/{total} capabilities denied by default · "
            "Execution adapters disabled in Phase 2."
        )

    def _refresh_history(self) -> None:
        self.history_list.clear()
        if not self._history_tasks:
            self.history_list.addItem("No tasks created in this session.")
            return
        for task in reversed(self._history_tasks):
            self.history_list.addItem(
                f"{task.task_id} · [{task.state.value}] · {task.goal}"
            )

    def _sync_control_states(self) -> None:
        stopped_global = self._emergency_stop.is_engaged
        task = self._current_task
        state = task.state if task is not None else None

        self.start_btn.setEnabled(not stopped_global)
        self.pause_btn.setEnabled(
            not stopped_global and state in {TaskState.CREATED, TaskState.AWAITING_APPROVAL, TaskState.RUNNING}
        )
        self.resume_btn.setEnabled(not stopped_global and state == TaskState.PAUSED)
        self.stop_btn.setEnabled(
            not stopped_global
            and state in {TaskState.CREATED, TaskState.AWAITING_APPROVAL, TaskState.RUNNING, TaskState.PAUSED}
        )
        self.reset_stop_btn.setVisible(stopped_global)

        if stopped_global:
            self.mode_badge.setText("EMERGENCY STOPPED")
            self.mode_badge.setObjectName("StatusBadgeDanger")
        else:
            self.mode_badge.setText("Phase 2 Shell · Execution Disabled")
            self.mode_badge.setObjectName("StatusBadgeWarn")
        self.mode_badge.style().unpolish(self.mode_badge)
        self.mode_badge.style().polish(self.mode_badge)

    def start_task(self) -> None:
        instruction = self.task_input.text().strip()
        if not instruction:
            self._log_activity("Enter a task instruction before starting.")
            return
        if self._emergency_stop.is_engaged:
            self._log_activity("Blocked: Emergency Stop is active. Reset explicitly first.")
            return

        try:
            task = self._lifecycle.create_task(AssistantMode.POP, instruction)
        except LifecycleError as exc:
            self._log_activity(f"Cannot create task: {exc}")
            return

        # Honest Phase 3 boundary: build non-executing plan draft only; never execute commands.
        tools, vision = infer_model_capabilities(self._selected_model_id or "default", self._selected_provider_id)
        caps = detect_model_capabilities(
            ModelDescriptor(
                model_id=self._selected_model_id or "unconfigured",
                provider_id=self._selected_provider_id,
                supports_tools=tools,
                supports_vision=vision,
            )
        )
        plan = self._planner.create_plan(
            instruction,
            available_tools=(),
            model_capabilities=caps,
            cancellation_token=task.cancellation,
        )
        self._lifecycle.transition(task.task_id, TaskState.PAUSED)
        self._current_task = task
        self._history_tasks.append(task)
        self.task_input.clear()

        self.current_task_label.setText(f"Current task: {task.goal}")
        self.current_action_label.setText("Action: Plan draft only (Execution arrives in Phases 4-5)")
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Paused — Execution disabled in Phase 3")

        self._log_activity(
            f"Registered {task.task_id} ({plan.plan_id}): '{task.goal}'. "
            f"Detected model tools={caps.supports_tools}, vision={caps.supports_vision}. "
            "Execution remains disabled until Phases 4-5."
        )
        self._refresh_history()
        self._sync_control_states()

    def set_model_context(self, provider_id: str, model_id: str) -> None:
        try:
            self._selected_provider_id = ProviderId(provider_id)
        except ValueError:
            self._selected_provider_id = ProviderId.LM_STUDIO
        self._selected_model_id = model_id.strip()

    def pause_current_task(self) -> None:
        if self._current_task is None:
            return
        try:
            self._lifecycle.transition(self._current_task.task_id, TaskState.PAUSED)
            self.current_action_label.setText("Action: Paused by user")
            self.progress_bar.setFormat("Paused")
            self._log_activity(f"Paused {self._current_task.task_id}.")
        except LifecycleError as exc:
            self._log_activity(f"Pause ignored: {exc}")
        self._refresh_history()
        self._sync_control_states()

    def resume_current_task(self) -> None:
        if self._current_task is None:
            return
        try:
            # In Phase 2, keep action blocked at awaiting-phase-5 boundary rather than faking execution.
            self._lifecycle.transition(self._current_task.task_id, TaskState.AWAITING_APPROVAL)
            self.current_action_label.setText("Action: Awaiting Phase 5 planner / permission approval")
            self.progress_bar.setFormat("Waiting — Phase 5 unimplemented")
            self._log_activity(
                f"Resumed {self._current_task.task_id} to awaiting state (execution remains disabled in Phase 2)."
            )
        except LifecycleError as exc:
            self._log_activity(f"Resume ignored: {exc}")
        self._refresh_history()
        self._sync_control_states()

    def stop_current_task(self) -> None:
        if self._current_task is None:
            return
        try:
            self._lifecycle.cancel_task(self._current_task.task_id, "Stopped by user in Pop UI")
            self.current_action_label.setText("Action: Stopped by user")
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Stopped")
            self._log_activity(f"Stopped {self._current_task.task_id}.")
        except LifecycleError as exc:
            self._log_activity(f"Stop ignored: {exc}")
        self._refresh_history()
        self._sync_control_states()

    def trigger_emergency_stop(self) -> None:
        self._lifecycle.trigger_emergency_stop("User clicked Emergency Stop in Pop UI")
        self.current_action_label.setText("Action: EMERGENCY STOPPED")
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Emergency Stopped")
        self._log_activity("EMERGENCY STOP engaged: active tasks halted; explicit user reset required.")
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
        self.current_action_label.setText("Action: Idle (Emergency Stop cleared)")
        self.progress_bar.setFormat("Idle — 0%")
        self._log_activity("Emergency Stop reset after explicit user confirmation.")
        self._sync_control_states()

    def show_floating(self) -> None:
        super().show_floating()
        self.task_input.setFocus()
