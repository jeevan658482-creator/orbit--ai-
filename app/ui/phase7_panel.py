"""Phase 7 UI panels: Universal Search dialog and Memory/Workflows/Automations/Extensions Settings tabs."""

from __future__ import annotations

import json
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.integrations.mcp_client import MCPClientManager
from app.memory.personal_memory import MemoryCategory, MemoryScope, PersonalMemoryService
from app.memory.universal_search import SearchResultItem, SearchSource, UniversalSearchService
from app.permissions.manager import PermissionPolicy
from app.plugins.manager import PluginManager
from app.security.boundaries import SecurityBoundaryError
from app.settings.models import OrbitSettings
from app.workflows.engine import WorkflowEngine
from app.workflows.models import WorkflowDefinition, WorkflowSource, WorkflowStep
from app.workflows.scheduler import (
    AutomationSchedulerService,
    EventTriggerType,
    ScheduleFrequency,
)
from app.workflows.teach_mode import TeachModeService, TeachScope


class UniversalSearchDialog(QDialog):
    """Quick Universal Search popup accessible from Orbit Chat."""

    open_conversation_requested = Signal(str)

    def __init__(
        self,
        *,
        search_service: UniversalSearchService,
        settings: OrbitSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._search = search_service
        self._settings = settings
        self._results: list[SearchResultItem] = []

        self.setWindowTitle("Orbit Universal Search")
        self.setMinimumSize(640, 440)
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("Search authorized files, conversations, workflows, apps, tasks…")
        self.query_edit.returnPressed.connect(self.run_search)
        self.source_combo = QComboBox()
        self.source_combo.addItem("All Sources", "")
        for src in SearchSource:
            self.source_combo.addItem(src.value, src.value)
        self.remote_cb = QCheckBox("Connected Drive/Gmail")
        self.remote_cb.setChecked(self._settings.search_include_remote)
        search_btn = QPushButton("Search")
        search_btn.setObjectName("PrimaryButton")
        search_btn.clicked.connect(self.run_search)

        top.addWidget(self.query_edit, 1)
        top.addWidget(self.source_combo)
        top.addWidget(self.remote_cb)
        top.addWidget(search_btn)
        layout.addLayout(top)

        self.results_list = QListWidget()
        self.results_list.currentRowChanged.connect(self._on_row_changed)
        self.preview_box = QTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setMaximumHeight(110)

        layout.addWidget(self.results_list, 1)
        layout.addWidget(self.preview_box)

        footer = QHBoxLayout()
        self.status_label = QLabel("Searches only user-authorized folders & local Orbit records.")
        self.status_label.setObjectName("HintLabel")
        open_btn = QPushButton("Open Selected")
        open_btn.clicked.connect(self.open_selected)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.hide)
        footer.addWidget(self.status_label, 1)
        footer.addWidget(open_btn)
        footer.addWidget(close_btn)
        layout.addLayout(footer)

    def run_search(self) -> None:
        raw_src = str(self.source_combo.currentData() or "")
        sources = [SearchSource(raw_src)] if raw_src else None
        self._results = self._search.search(
            self.query_edit.text(),
            sources=sources,
            include_connected_remote=self.remote_cb.isChecked(),
        )
        self.results_list.clear()
        self.preview_box.clear()
        for item in self._results:
            self.results_list.addItem(f"[{item.source.value}] {item.title} — {item.location}")
        self.status_label.setText(f"Found {len(self._results)} result(s).")

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._results):
            it = self._results[row]
            self.preview_box.setPlainText(
                f"Title: {it.title}\nSource: {it.source.value}\nLocation: {it.location}\n\n{it.preview}"
            )

    def open_selected(self) -> None:
        row = self.results_list.currentRow()
        if not (0 <= row < len(self._results)):
            return
        item = self._results[row]
        if item.open_action == "open_conversation":
            self.open_conversation_requested.emit(item.location)
            self.hide()
            return
        try:
            res = self._search.open_result(item)
            self.status_label.setText(f"Opened: {res.get('location', item.title)}")
        except Exception as exc:
            self.status_label.setText(f"Blocked/Error: {exc}")


class Phase7DashboardWidget(QWidget):
    """Functional Settings tabs for Memory, Workflows, Automations, Extensions, and Search."""

    settings_changed = Signal()
    status_message = Signal(str)
    teach_toggle_requested = Signal()

    def __init__(
        self,
        *,
        settings: OrbitSettings,
        policy: PermissionPolicy,
        memory_service: PersonalMemoryService | None = None,
        search_service: UniversalSearchService | None = None,
        workflow_engine: WorkflowEngine | None = None,
        teach_mode: TeachModeService | None = None,
        scheduler_service: AutomationSchedulerService | None = None,
        plugin_manager: PluginManager | None = None,
        mcp_manager: MCPClientManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._policy = policy
        self._memory = memory_service
        self._search = search_service
        self._workflows = workflow_engine
        self._teach = teach_mode
        self._scheduler = scheduler_service
        self._plugins = plugin_manager
        self._mcp = mcp_manager
        self._search_hits: list[SearchResultItem] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 4, 0, 0)
        self.subtabs = QTabWidget()
        self.subtabs.addTab(self._build_memory_subtab(), "Memory")
        self.subtabs.addTab(self._build_workflows_subtab(), "Workflows")
        self.subtabs.addTab(self._build_automations_subtab(), "Automations")
        self.subtabs.addTab(self._build_extensions_subtab(), "Extensions")
        self.subtabs.addTab(self._build_search_subtab(), "Search")
        root.addWidget(self.subtabs, 1)
        self.refresh_all()

    # --- 1. Memory ---
    def _build_memory_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        form = QFormLayout()

        self.memory_cb = QCheckBox("Enable personal memory (Stores non-secret preferences/notes in local SQLite)")
        self.memory_cb.setChecked(self._settings.memory_enabled)
        self.memory_cb.toggled.connect(self._on_memory_prefs_changed)

        self.cloud_mem_cb = QCheckBox("Allow sending relevant memories to cloud AI providers (Default: Local Only)")
        self.cloud_mem_cb.setChecked(self._settings.memory_allow_cloud)
        self.cloud_mem_cb.toggled.connect(self._on_memory_prefs_changed)

        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(1, 365)
        self.retention_spin.setValue(self._settings.history_retention_days)
        self.retention_spin.valueChanged.connect(self._on_memory_prefs_changed)

        self.ctx_limit_spin = QSpinBox()
        self.ctx_limit_spin.setRange(1, 20)
        self.ctx_limit_spin.setValue(self._settings.memory_context_limit)
        self.ctx_limit_spin.valueChanged.connect(self._on_memory_prefs_changed)

        form.addRow("Personal Memory:", self.memory_cb)
        form.addRow("Cloud Sharing:", self.cloud_mem_cb)
        form.addRow("Retention (days):", self.retention_spin)
        form.addRow("Max Context Items:", self.ctx_limit_spin)
        layout.addLayout(form)

        add_row = QHBoxLayout()
        self.mem_cat_combo = QComboBox()
        for cat in MemoryCategory:
            self.mem_cat_combo.addItem(cat.value, cat.value)
        self.mem_title_edit = QLineEdit()
        self.mem_title_edit.setPlaceholderText("Memory title")
        self.mem_content_edit = QLineEdit()
        self.mem_content_edit.setPlaceholderText("Non-secret memory note or instruction")
        add_btn = QPushButton("Add Memory")
        add_btn.clicked.connect(self.add_memory_entry)
        add_row.addWidget(self.mem_cat_combo)
        add_row.addWidget(self.mem_title_edit)
        add_row.addWidget(self.mem_content_edit, 1)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        self.memories_list = QListWidget()
        layout.addWidget(self.memories_list, 1)

        btns = QHBoxLayout()
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self.refresh_memories)
        edit_btn = QPushButton("Edit Selected")
        edit_btn.clicked.connect(self.edit_selected_memory)
        del_btn = QPushButton("Delete Selected")
        del_btn.clicked.connect(self.delete_selected_memory)
        clr_btn = QPushButton("Clear All Memories")
        clr_btn.setObjectName("DangerButton")
        clr_btn.clicked.connect(self.clear_all_memories)
        for b in (ref_btn, edit_btn, del_btn, clr_btn):
            btns.addWidget(b)
        layout.addLayout(btns)
        return w

    def _on_memory_prefs_changed(self) -> None:
        self._settings.memory_enabled = self.memory_cb.isChecked()
        self._settings.memory_allow_cloud = self.cloud_mem_cb.isChecked()
        self._settings.history_retention_days = self.retention_spin.value()
        self._settings.memory_context_limit = self.ctx_limit_spin.value()
        if self._memory is not None:
            self._memory.enabled = self._settings.memory_enabled
            self._memory.allow_cloud_sharing = self._settings.memory_allow_cloud
            self._memory.retention_days = self._settings.history_retention_days
        self.settings_changed.emit()

    def refresh_memories(self) -> None:
        self.memories_list.clear()
        if self._memory is None:
            return
        for rec in self._memory.list_memories(limit=200):
            item = QListWidgetItem(f"[{rec.category.value} · {rec.scope.value}] {rec.title}: {rec.content}")
            item.setData(Qt.ItemDataRole.UserRole, rec.memory_id)
            self.memories_list.addItem(item)

    def add_memory_entry(self) -> None:
        if self._memory is None:
            return
        if not self._memory.enabled:
            self.status_message.emit("Enable Personal Memory above before saving memories.")
            return
        try:
            cat = MemoryCategory(str(self.mem_cat_combo.currentData()))
            rec = self._memory.remember(
                category=cat,
                scope=MemoryScope.LONG_TERM,
                title=self.mem_title_edit.text(),
                content=self.mem_content_edit.text(),
                explicit_authorized=True,
            )
            if rec is not None:
                self.mem_title_edit.clear()
                self.mem_content_edit.clear()
                self.status_message.emit(f"Saved memory '{rec.title}'.")
                self.refresh_memories()
        except Exception as exc:
            self.status_message.emit(f"Memory rejected: {exc}")

    def edit_selected_memory(self) -> None:
        if self._memory is None:
            return
        item = self.memories_list.currentItem()
        if item is None:
            return
        mid = str(item.data(Qt.ItemDataRole.UserRole))
        rec = self._memory.get(mid)
        if rec is None:
            return
        new_text, ok = QInputDialog.getText(self, "Edit Memory Content", "Content:", text=rec.content)
        if ok and new_text.strip():
            try:
                self._memory.update_memory(mid, content=new_text.strip())
                self.refresh_memories()
                self.status_message.emit("Updated memory entry.")
            except Exception as exc:
                self.status_message.emit(f"Memory update failed: {exc}")

    def delete_selected_memory(self) -> None:
        if self._memory is None:
            return
        item = self.memories_list.currentItem()
        if item is None:
            return
        self._memory.delete_memory(str(item.data(Qt.ItemDataRole.UserRole)))
        self.refresh_memories()
        self.status_message.emit("Deleted selected memory.")

    def clear_all_memories(self) -> None:
        if self._memory is None:
            return
        self._memory.clear_all()
        self.refresh_memories()
        self.status_message.emit("Cleared all stored personal memories.")

    # --- 2. Workflows & Teach Mode ---
    def _build_workflows_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self.workflows_list = QListWidget()
        layout.addWidget(self.workflows_list, 1)

        btns = QHBoxLayout()
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self.refresh_workflows)
        approve_btn = QPushButton("Approve")
        approve_btn.clicked.connect(self.approve_selected_workflow)
        dry_btn = QPushButton("Dry-Run")
        dry_btn.clicked.connect(lambda: self.run_selected_workflow(dry_run=True))
        run_btn = QPushButton("Execute")
        run_btn.setObjectName("PrimaryButton")
        run_btn.clicked.connect(lambda: self.run_selected_workflow(dry_run=False))
        dup_btn = QPushButton("Duplicate")
        dup_btn.clicked.connect(self.duplicate_selected_workflow)
        del_btn = QPushButton("Delete")
        del_btn.clicked.connect(self.delete_selected_workflow)
        teach_btn = QPushButton("Teach Mode (Pop)")
        teach_btn.clicked.connect(self.teach_toggle_requested.emit)
        for b in (ref_btn, approve_btn, dry_btn, run_btn, dup_btn, del_btn, teach_btn):
            btns.addWidget(b)
        layout.addLayout(btns)

        self.workflow_runs_list = QListWidget()
        self.workflow_runs_list.setMaximumHeight(110)
        layout.addWidget(QLabel("Recent Workflow Runs:"))
        layout.addWidget(self.workflow_runs_list)
        return w

    def refresh_workflows(self) -> None:
        self.workflows_list.clear()
        self.workflow_runs_list.clear()
        if self._workflows is None:
            return
        for wf in self._workflows.list_workflows():
            state = "Approved" if (wf.approved and wf.trusted) else "Needs Approval"
            it = QListWidgetItem(f"{wf.name} [{wf.source.value} · {state} · {len(wf.steps)} steps]")
            it.setData(Qt.ItemDataRole.UserRole, wf.workflow_id)
            self.workflows_list.addItem(it)
        for run in self._workflows.list_runs(limit=25):
            tag = "DRY-RUN" if run["dry_run"] else run["status"]
            self.workflow_runs_list.addItem(f"{run['workflow_name']} [{tag}] — {run['duration_seconds']}s")

    def approve_selected_workflow(self) -> None:
        if self._workflows is None:
            return
        item = self.workflows_list.currentItem()
        if item is None:
            return
        try:
            self._workflows.approve_workflow(str(item.data(Qt.ItemDataRole.UserRole)))
            self.refresh_workflows()
            self.status_message.emit("Workflow validated and approved.")
        except Exception as exc:
            self.status_message.emit(f"Workflow approval rejected: {exc}")

    def run_selected_workflow(self, *, dry_run: bool) -> None:
        if self._workflows is None:
            return
        item = self.workflows_list.currentItem()
        if item is None:
            return
        try:
            res = self._workflows.run_workflow(str(item.data(Qt.ItemDataRole.UserRole)), dry_run=dry_run)
            self.refresh_workflows()
            self.status_message.emit(f"Workflow '{res.workflow_name}': {res.status} {res.error_summary}".strip())
        except Exception as exc:
            self.status_message.emit(f"Workflow run failed: {exc}")

    def duplicate_selected_workflow(self) -> None:
        if self._workflows is None:
            return
        item = self.workflows_list.currentItem()
        if item is None:
            return
        self._workflows.duplicate_workflow(str(item.data(Qt.ItemDataRole.UserRole)))
        self.refresh_workflows()

    def delete_selected_workflow(self) -> None:
        if self._workflows is None:
            return
        item = self.workflows_list.currentItem()
        if item is None:
            return
        self._workflows.delete_workflow(str(item.data(Qt.ItemDataRole.UserRole)))
        self.refresh_workflows()

    # --- 3. Automations (Scheduler & Event Triggers) ---
    def _build_automations_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        note = QLabel(
            "Local scheduled tasks and event triggers execute only while Orbit is running and require explicit approval."
        )
        note.setWordWrap(True)
        note.setObjectName("HintLabel")
        layout.addWidget(note)

        srow = QHBoxLayout()
        self.sched_name_edit = QLineEdit()
        self.sched_name_edit.setPlaceholderText("Schedule name (e.g. Daily reminder)")
        self.sched_freq_combo = QComboBox()
        for f in ScheduleFrequency:
            self.sched_freq_combo.addItem(f.value, f.value)
        self.sched_spec_edit = QLineEdit("60")
        self.sched_spec_edit.setPlaceholderText("Minutes or ISO datetime")
        add_sched_btn = QPushButton("Add Approved Reminder")
        add_sched_btn.clicked.connect(self.add_reminder_schedule)
        tick_btn = QPushButton("Run Due Now")
        tick_btn.clicked.connect(self.run_due_schedules)
        for wdg in (self.sched_name_edit, self.sched_freq_combo, self.sched_spec_edit, add_sched_btn, tick_btn):
            srow.addWidget(wdg)
        layout.addLayout(srow)

        self.schedules_list = QListWidget()
        layout.addWidget(self.schedules_list, 1)

        sbtns = QHBoxLayout()
        tog_sched_btn = QPushButton("Toggle Schedule Enable")
        tog_sched_btn.clicked.connect(self.toggle_selected_schedule)
        del_sched_btn = QPushButton("Delete Schedule")
        del_sched_btn.clicked.connect(self.delete_selected_schedule)
        sbtns.addWidget(tog_sched_btn)
        sbtns.addWidget(del_sched_btn)
        sbtns.addStretch(1)
        layout.addLayout(sbtns)

        self.triggers_list = QListWidget()
        self.triggers_list.setMaximumHeight(110)
        layout.addWidget(QLabel("Configured Event Triggers:"))
        layout.addWidget(self.triggers_list)
        return w

    def refresh_automations(self) -> None:
        self.schedules_list.clear()
        self.triggers_list.clear()
        if self._scheduler is None:
            return
        for s in self._scheduler.list_schedules():
            st = "Enabled" if (s.enabled and s.approved) else "Disabled"
            it = QListWidgetItem(f"{s.name} [{s.frequency.value} · {st} · last={s.last_status}]")
            it.setData(Qt.ItemDataRole.UserRole, s.schedule_id)
            self.schedules_list.addItem(it)
        for t in self._scheduler.list_triggers():
            st = "Enabled" if (t.enabled and t.approved) else "Disabled"
            it = QListWidgetItem(f"{t.name} [{t.trigger_type.value} -> {t.workflow_id} · {st} · fires={t.fire_count}]")
            it.setData(Qt.ItemDataRole.UserRole, t.trigger_id)
            self.triggers_list.addItem(it)

    def add_reminder_schedule(self) -> None:
        if self._scheduler is None:
            return
        name = self.sched_name_edit.text().strip() or "Orbit Reminder"
        freq = ScheduleFrequency(str(self.sched_freq_combo.currentData()))
        self._scheduler.create_schedule(
            name=name,
            frequency=freq,
            run_spec=self.sched_spec_edit.text().strip() or "60",
            action_type="reminder",
            payload={"message": name},
            approved=True,
            enabled=True,
        )
        self.sched_name_edit.clear()
        self.refresh_automations()
        self.status_message.emit(f"Created approved schedule '{name}'.")

    def toggle_selected_schedule(self) -> None:
        if self._scheduler is None:
            return
        it = self.schedules_list.currentItem()
        if it is None:
            return
        sid = str(it.data(Qt.ItemDataRole.UserRole))
        rec = self._scheduler.get_schedule(sid)
        if rec is None:
            return
        self._scheduler.set_schedule_enabled(sid, enabled=not rec.enabled, approved=True)
        self.refresh_automations()

    def delete_selected_schedule(self) -> None:
        if self._scheduler is None:
            return
        it = self.schedules_list.currentItem()
        if it is not None:
            self._scheduler.delete_schedule(str(it.data(Qt.ItemDataRole.UserRole)))
            self.refresh_automations()

    def run_due_schedules(self) -> None:
        if self._scheduler is None:
            return
        res = self._scheduler.tick()
        self.refresh_automations()
        self.status_message.emit(f"Scheduler tick executed {len(res)} due task(s).")

    # --- 4. Extensions (Plugins + MCP) ---
    def _build_extensions_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        layout.addWidget(QLabel("Orbit Plugins (Discoverable manifests — external plugins require explicit approval):"))
        if self._plugins is not None and not getattr(self._plugins, "allow_subprocess_plugins", True):
            pkg_note = QLabel(
                "Packaged build policy: Python worker plugins are disabled in Orbit.exe (source edition only)."
            )
            pkg_note.setObjectName("HintLabel")
            pkg_note.setWordWrap(True)
            layout.addWidget(pkg_note)
        self.plugins_list = QListWidget()
        layout.addWidget(self.plugins_list, 1)

        pbtns = QHBoxLayout()
        disc_p_btn = QPushButton("Discover Plugins")
        disc_p_btn.clicked.connect(self.discover_plugins)
        app_p_btn = QPushButton("Approve & Enable")
        app_p_btn.clicked.connect(self.approve_enable_selected_plugin)
        dis_p_btn = QPushButton("Disable")
        dis_p_btn.clicked.connect(self.disable_selected_plugin)
        rev_p_btn = QPushButton("Review Permissions")
        rev_p_btn.clicked.connect(self.review_selected_plugin_permissions)
        for b in (disc_p_btn, app_p_btn, dis_p_btn, rev_p_btn):
            pbtns.addWidget(b)
        layout.addLayout(pbtns)

        layout.addWidget(QLabel("MCP Servers (Model Context Protocol — untrusted until approved):"))
        mrow = QHBoxLayout()
        self.mcp_name_edit = QLineEdit()
        self.mcp_name_edit.setPlaceholderText("Server name")
        self.mcp_endpoint_edit = QLineEdit()
        self.mcp_endpoint_edit.setPlaceholderText("http://127.0.0.1:8080/mcp")
        add_mcp_btn = QPushButton("Add Server")
        add_mcp_btn.clicked.connect(self.add_mcp_server)
        test_mcp_btn = QPushButton("Approve & Test")
        test_mcp_btn.clicked.connect(self.approve_and_test_mcp)
        rem_mcp_btn = QPushButton("Remove")
        rem_mcp_btn.clicked.connect(self.remove_selected_mcp)
        for wdg in (self.mcp_name_edit, self.mcp_endpoint_edit, add_mcp_btn, test_mcp_btn, rem_mcp_btn):
            mrow.addWidget(wdg)
        layout.addLayout(mrow)

        self.mcp_list = QListWidget()
        self.mcp_list.setMaximumHeight(110)
        layout.addWidget(self.mcp_list)
        return w

    def discover_plugins(self) -> None:
        if self._plugins is not None:
            self._plugins.discover_plugins()
        self.refresh_extensions()

    def refresh_extensions(self) -> None:
        self.plugins_list.clear()
        if self._plugins is not None:
            plugs = self._plugins.list_plugins()
            if not plugs:
                self.plugins_list.addItem("No plugins installed in plugins/ directory.")
            for p in plugs:
                st = "Enabled" if p.enabled else ("Approved" if p.approved else "Unapproved")
                err = f" · ERR: {p.last_error}" if p.last_error else ""
                it = QListWidgetItem(f"{p.manifest.name} v{p.manifest.version} [{st} · {p.compatibility_note}{err}]")
                it.setData(Qt.ItemDataRole.UserRole, p.manifest.plugin_id)
                self.plugins_list.addItem(it)

        self.mcp_list.clear()
        if self._mcp is not None:
            for s in self._mcp.list_servers():
                st = "Enabled" if (s.enabled and s.approved) else "Disabled"
                it = QListWidgetItem(f"{s.name} [{s.transport_type}] {s.endpoint_or_command} ({st})")
                it.setData(Qt.ItemDataRole.UserRole, s.server_id)
                self.mcp_list.addItem(it)

    def approve_enable_selected_plugin(self) -> None:
        if self._plugins is None:
            return
        it = self.plugins_list.currentItem()
        if it is None or not it.data(Qt.ItemDataRole.UserRole):
            return
        try:
            self._plugins.set_plugin_enabled(str(it.data(Qt.ItemDataRole.UserRole)), enabled=True, approved=True)
            self.refresh_extensions()
            self.status_message.emit("Plugin approved and enabled.")
        except Exception as exc:
            self.status_message.emit(f"Plugin enable blocked: {exc}")

    def disable_selected_plugin(self) -> None:
        if self._plugins is None:
            return
        it = self.plugins_list.currentItem()
        if it is None or not it.data(Qt.ItemDataRole.UserRole):
            return
        self._plugins.set_plugin_enabled(str(it.data(Qt.ItemDataRole.UserRole)), enabled=False)
        self.refresh_extensions()

    def review_selected_plugin_permissions(self) -> None:
        if self._plugins is None:
            return
        it = self.plugins_list.currentItem()
        if it is None or not it.data(Qt.ItemDataRole.UserRole):
            return
        info = self._plugins.review_permissions(str(it.data(Qt.ItemDataRole.UserRole)))
        QMessageBox.information(self, "Plugin Permissions", json.dumps(info, indent=2))

    def add_mcp_server(self) -> None:
        if self._mcp is None:
            return
        try:
            self._mcp.add_server(
                name=self.mcp_name_edit.text().strip() or "Local MCP Server",
                transport_type="http_jsonrpc",
                endpoint_or_command=self.mcp_endpoint_edit.text().strip(),
                approved=False,
                enabled=False,
            )
            self.mcp_name_edit.clear()
            self.mcp_endpoint_edit.clear()
            self.refresh_extensions()
            self.status_message.emit("Added MCP server (disabled until approved).")
        except Exception as exc:
            self.status_message.emit(f"MCP error: {exc}")

    def approve_and_test_mcp(self) -> None:
        if self._mcp is None:
            return
        it = self.mcp_list.currentItem()
        if it is None or not it.data(Qt.ItemDataRole.UserRole):
            return
        sid = str(it.data(Qt.ItemDataRole.UserRole))
        try:
            self._mcp.set_server_enabled(sid, enabled=True, approved=True)
            res = self._mcp.test_connection(sid)
            self.refresh_extensions()
            self.status_message.emit(f"MCP connected ({res['tools_count']} tools, {res['resources_count']} resources).")
        except Exception as exc:
            self.refresh_extensions()
            self.status_message.emit(f"MCP connection failed: {exc}")

    def remove_selected_mcp(self) -> None:
        if self._mcp is None:
            return
        it = self.mcp_list.currentItem()
        if it is not None and it.data(Qt.ItemDataRole.UserRole):
            self._mcp.remove_server(str(it.data(Qt.ItemDataRole.UserRole)))
            self.refresh_extensions()

    # --- 5. Search Preferences & Quick Search ---
    def _build_search_subtab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self.search_dirs_label = QLabel()
        self.search_dirs_label.setWordWrap(True)
        self.remote_search_cb = QCheckBox("Include connected Google Drive & Gmail in Universal Search")
        self.remote_search_cb.setChecked(self._settings.search_include_remote)
        self.remote_search_cb.toggled.connect(self._on_search_pref_changed)

        row = QHBoxLayout()
        self.settings_search_edit = QLineEdit()
        self.settings_search_edit.setPlaceholderText("Search authorized files, conversations, workflows, apps…")
        self.settings_search_edit.returnPressed.connect(self.run_settings_search)
        go_btn = QPushButton("Search")
        go_btn.clicked.connect(self.run_settings_search)
        row.addWidget(self.settings_search_edit, 1)
        row.addWidget(go_btn)

        self.settings_search_list = QListWidget()
        layout.addWidget(self.search_dirs_label)
        layout.addWidget(self.remote_search_cb)
        layout.addLayout(row)
        layout.addWidget(self.settings_search_list, 1)
        return w

    def _on_search_pref_changed(self, checked: bool) -> None:
        self._settings.search_include_remote = bool(checked)
        self.settings_changed.emit()

    def refresh_search_info(self) -> None:
        dirs = ", ".join(self._policy.allowed_directories) if self._policy.allowed_directories else "None configured (add in Permissions tab)"
        self.search_dirs_label.setText(
            f"Authorized Search Directories (no computer-wide indexing): {dirs}"
        )

    def run_settings_search(self) -> None:
        self.settings_search_list.clear()
        if self._search is None:
            return
        hits = self._search.search(
            self.settings_search_edit.text(),
            include_connected_remote=self.remote_search_cb.isChecked(),
        )
        self._search_hits = hits
        for h in hits:
            self.settings_search_list.addItem(f"[{h.source.value}] {h.title} — {h.preview}")

    @Slot()
    def refresh_all(self) -> None:
        self.refresh_memories()
        self.refresh_workflows()
        self.refresh_automations()
        self.refresh_extensions()
        self.refresh_search_info()
