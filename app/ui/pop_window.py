"""Independent floating Pop Agent window, inline/modal permission controls, and manual tool runner."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from threading import Event, Lock
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.agent.contracts import Phase3PlanningFoundation, detect_model_capabilities
from app.automation.executor import BrokeredToolExecutor, ToolExecutionResult
from app.core.contracts import AssistantMode, CancellationToken, Capability, TaskContract, TaskState
from app.core.lifecycle import EmergencyStopController, LifecycleError, TaskLifecycleManager
from app.models.contracts import ModelDescriptor, ProviderId
from app.models.providers import infer_model_capabilities
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import ApprovalResponse, PermissionLevel, PermissionRequest
from app.security.classification import EXPLICIT_CONFIRMATION_OPERATIONS, RiskLevel
from app.sensors.screen import CapturedScreenshot
from app.ui.floating_base import FloatingPopupBase
from app.ui.workers import ToolExecutionWorker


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
    """Independent floating Pop Agent window with manual tool execution, permissions, and stop."""

    open_settings_requested = Signal()
    open_chat_requested = Signal()
    pin_toggled = Signal(bool)

    DEFAULT_WIDTH = 740
    DEFAULT_HEIGHT = 620

    def __init__(
        self,
        *,
        lifecycle: TaskLifecycleManager,
        emergency_stop: EmergencyStopController,
        permission_manager: PermissionManager,
        policy: PermissionPolicy,
        tool_executor: BrokeredToolExecutor | None = None,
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
        self._tool_executor = tool_executor
        self._planner = planner_foundation or Phase3PlanningFoundation()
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

        self.setObjectName("PopAgentWindow")
        self.setMinimumSize(580, 480)
        self.resize(self.DEFAULT_WIDTH, self.DEFAULT_HEIGHT)

        # Header
        header = QHBoxLayout()
        header.setSpacing(6)
        self.title_label = QLabel("Pop Agent")
        self.title_label.setObjectName("TitleLabel")

        self.mode_badge = QLabel("Manual Approved Actions Only")
        self.mode_badge.setObjectName("StatusBadgeWarn")

        self.screen_indicator = QLabel("Screen: Inactive")
        self.screen_indicator.setObjectName("StatusBadgeSafe")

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
        header.addWidget(self.screen_indicator)
        header.addWidget(self.shortcut_hint)
        header.addStretch(1)
        header.addWidget(self.pin_btn)
        header.addWidget(self.chat_switch_btn)
        header.addWidget(self.settings_btn)
        header.addWidget(self.hide_btn)
        self.card_layout.addLayout(header)

        # Task plan draft composer
        task_box = QFrame()
        task_box.setObjectName("ComposerBox")
        task_layout = QHBoxLayout(task_box)
        task_layout.setContentsMargins(10, 7, 10, 7)
        task_layout.setSpacing(8)

        self.task_input = QLineEdit()
        self.task_input.setPlaceholderText(
            "Task goal (Phase 4 runs manually approved individual tools; autonomous loop in Phase 5)…"
        )
        self.task_input.returnPressed.connect(self.start_task)

        self.start_btn = QPushButton("Start Task")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.clicked.connect(self.start_task)

        task_layout.addWidget(self.task_input, 1)
        task_layout.addWidget(self.start_btn)
        self.card_layout.addWidget(task_box)

        # Manual Individual Tool Action Runner (Phase 4)
        tool_box = QFrame()
        tool_box.setObjectName("PanelBox")
        tool_layout = QVBoxLayout(tool_box)
        tool_layout.setContentsMargins(10, 8, 10, 8)
        tool_layout.setSpacing(6)

        tool_row = QHBoxLayout()
        self.tool_combo = QComboBox()
        if self._tool_executor is not None:
            for spec in self._tool_executor.registry.list_tools():
                self.tool_combo.addItem(f"{spec.name} [{spec.capability.value}]", spec.name)
        self.tool_args_edit = QLineEdit()
        self.tool_args_edit.setPlaceholderText('Arguments JSON, e.g. {"path": "..."} or {"target": "notepad.exe"}')

        self.preview_action_btn = QPushButton("Preview Action")
        self.preview_action_btn.clicked.connect(self.preview_selected_tool)

        self.run_tool_btn = QPushButton("Run Approved Tool")
        self.run_tool_btn.setObjectName("PrimaryButton")
        self.run_tool_btn.clicked.connect(self.run_selected_tool)

        tool_row.addWidget(self.tool_combo, 1)
        tool_row.addWidget(self.tool_args_edit, 1)
        tool_row.addWidget(self.preview_action_btn)
        tool_row.addWidget(self.run_tool_btn)
        tool_layout.addLayout(tool_row)

        opts_row = QHBoxLayout()
        self.dry_run_cb = QCheckBox("Dry-Run Mode (preview & audit without executing)")
        self.dry_run_cb.setChecked(self._policy.dry_run)
        self.dry_run_cb.toggled.connect(self._on_dry_run_toggled)
        opts_row.addWidget(self.dry_run_cb)
        opts_row.addStretch(1)
        tool_layout.addLayout(opts_row)
        self.card_layout.addWidget(tool_box)

        # Inline Permission Request Card (visible when previewing/requesting an action)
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

        # Tabs: Live Activity / Screenshot Preview / Permissions / Task History
        self.tabs = QTabWidget()

        self.activity_list = QListWidget()
        self.activity_list.setWordWrap(True)
        self.tabs.addTab(self.activity_list, "Activity History")

        self.screen_tab = QWidget()
        screen_layout = QVBoxLayout(self.screen_tab)
        self.screen_meta_label = QLabel("No screenshot captured yet. Captures occur only on explicit approval.")
        self.screen_meta_label.setWordWrap(True)
        self.screen_preview_label = QLabel("Screenshot preview unavailable")
        self.screen_preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen_preview_label.setMinimumHeight(140)
        screen_layout.addWidget(self.screen_meta_label)
        screen_layout.addWidget(self.screen_preview_label, 1)
        self.tabs.addTab(self.screen_tab, "Screen Preview")

        self.permission_panel = QWidget()
        perm_layout = QVBoxLayout(self.permission_panel)
        perm_layout.setContentsMargins(6, 6, 6, 6)
        perm_layout.setSpacing(8)
        self.perm_summary_label = QLabel()
        self.perm_summary_label.setWordWrap(True)
        self.perm_requests_list = QListWidget()
        self.perm_requests_list.setWordWrap(True)
        perm_layout.addWidget(self.perm_summary_label)
        perm_layout.addWidget(self.perm_requests_list, 1)
        self.tabs.addTab(self.permission_panel, "Permissions")

        self.history_list = QListWidget()
        self.history_list.setWordWrap(True)
        self.tabs.addTab(self.history_list, "Task History")

        self.card_layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.sensor_banner = QLabel("Sensors: Camera Off · Mic Off · Screen On-Demand Only")
        self.sensor_banner.setObjectName("HintLabel")
        footer.addWidget(self.sensor_banner, 1)
        footer.addWidget(
            self.add_resize_grip(), 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
        )
        self.card_layout.addLayout(footer)

        self._log_activity("Pop Agent Phase 4 ready. All sensitive permissions default to Denied.")
        self.refresh_permission_summary()
        self._sync_control_states()

    def update_shortcut_label(self, shortcut: str) -> None:
        self.shortcut_hint.setText(shortcut)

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
        if not self._history_tasks:
            self.history_list.addItem("No tasks created in this session.")
            return
        for task in reversed(self._history_tasks):
            self.history_list.addItem(f"{task.task_id} · [{task.state.value}] · {task.goal}")

    def _sync_control_states(self) -> None:
        stopped_global = self._emergency_stop.is_engaged
        busy_tool = self._tool_thread is not None
        task = self._current_task
        state = task.state if task is not None else None

        self.start_btn.setEnabled(not stopped_global)
        self.run_tool_btn.setEnabled(not stopped_global and not busy_tool and self._tool_executor is not None)
        self.preview_action_btn.setEnabled(not stopped_global and self._tool_executor is not None)
        self.pause_btn.setEnabled(
            not stopped_global and state in {TaskState.CREATED, TaskState.AWAITING_APPROVAL, TaskState.RUNNING}
        )
        self.resume_btn.setEnabled(not stopped_global and state == TaskState.PAUSED)
        self.stop_btn.setEnabled(
            not stopped_global
            and (
                busy_tool
                or state in {TaskState.CREATED, TaskState.AWAITING_APPROVAL, TaskState.RUNNING, TaskState.PAUSED}
            )
        )
        self.reset_stop_btn.setVisible(stopped_global)

        if stopped_global:
            self.mode_badge.setText("EMERGENCY STOPPED")
            self.mode_badge.setObjectName("StatusBadgeDanger")
        else:
            self.mode_badge.setText("Manual Approved Actions Only")
            self.mode_badge.setObjectName("StatusBadgeWarn")
        self.mode_badge.style().unpolish(self.mode_badge)
        self.mode_badge.style().polish(self.mode_badge)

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
            self._log_activity("Tool arguments must be a JSON object (e.g. {\"path\": \"...\"}). ")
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

        is_screen = tool_name.startswith("capture_")
        if is_screen:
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
        worker.execution_completed.connect(
            self._on_tool_completed, Qt.ConnectionType.QueuedConnection
        )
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

    def wait_for_tool_idle(self, timeout_ms: int = 2000) -> None:
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        while self._tool_thread is not None and time.monotonic() < deadline:
            try:
                if not self._tool_thread.isRunning():
                    break
            except RuntimeError:
                break
            QApplication.processEvents()
            time.sleep(0.01)
        QApplication.processEvents()
        if self._tool_thread is not None:
            try:
                self._tool_thread.quit()
                self._tool_thread.wait(250)
            except RuntimeError:
                pass
            self._clear_tool_refs()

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

        tools, vision = infer_model_capabilities(
            self._selected_model_id or "default", self._selected_provider_id
        )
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
        self.current_action_label.setText("Action: Manual tools only (Autonomous loop in Phase 5)")
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Paused — Use Manual Tool Runner above")

        self._log_activity(
            f"Registered {task.task_id} ({plan.plan_id}): '{task.goal}'. "
            "Use 'Preview Action' / 'Run Approved Tool' for individual approved actions."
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
            self._lifecycle.transition(self._current_task.task_id, TaskState.AWAITING_APPROVAL)
            self.current_action_label.setText("Action: Ready for manually approved tool actions")
            self.progress_bar.setFormat("Awaiting manual approval")
            self._log_activity(f"Resumed {self._current_task.task_id}.")
        except LifecycleError as exc:
            self._log_activity(f"Resume ignored: {exc}")
        self._refresh_history()
        self._sync_control_states()

    def stop_current_task(self) -> None:
        if self._tool_token is not None:
            self._tool_token.cancel("Stopped by user in Pop UI")
        if self._current_task is not None:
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
        self.permission_card.setVisible(False)
        self._pending_request = None
        prompt = self._permission_manager._approval_prompt  # noqa: SLF001
        if isinstance(prompt, QtApprovalPrompt):
            prompt.cancel_pending()
        if self._tool_token is not None:
            self._tool_token.cancel("EMERGENCY STOP")
        self._lifecycle.trigger_emergency_stop("User triggered Emergency Stop")
        self._set_screen_indicator(False)
        self.current_action_label.setText("Action: EMERGENCY STOPPED")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Emergency Stopped")
        self._log_activity(
            "EMERGENCY STOP engaged: tasks halted, capture stopped, inputs released; explicit reset required."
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
        self.current_action_label.setText("Action: Idle (Emergency Stop cleared)")
        self.progress_bar.setFormat("Idle — 0%")
        self._log_activity("Emergency Stop reset after explicit user confirmation.")
        self._sync_control_states()

    def show_floating(self) -> None:
        super().show_floating()
        self.task_input.setFocus()
