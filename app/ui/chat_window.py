"""Lemon AI-inspired floating Orbit Chat window with streaming AI, Markdown, and SQLite history."""

from __future__ import annotations

from typing import Callable, Sequence
from uuid import uuid4

from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.chat.interface import ChatMessage, ChatService
from app.core.contracts import AssistantMode, CancellationToken, Capability
from app.memory.personal_memory import PersonalMemoryService
from app.memory.storage import LocalStorage, summarize_title
from app.memory.universal_search import UniversalSearchService
from app.models.contracts import ModelDescriptor, ModelGenerationConfig, ProviderId
from app.models.http_transport import is_loopback_url
from app.permissions.manager import PermissionManager, PermissionPolicy
from app.permissions.models import PermissionLevel
from app.sensors.audio import MicrophoneService, is_packaged_sensor_disabled
from app.sensors.speech import SpeechRecognizerService, SpeechTranscriptionResult, STTBackendMode
from app.sensors.tts import TextToSpeechService
from app.settings.models import OrbitSettings, ThemeMode
from app.ui.floating_base import FloatingPopupBase
from app.ui.markdown_render import render_conversation_html
from app.ui.phase7_panel import UniversalSearchDialog
from app.ui.workers import ChatStreamWorker, SpeechTranscribeWorker


class _ComposerReturnFilter(QObject):
    """Submits on Enter while keeping Shift+Enter for newlines."""

    def __init__(self, on_submit: Callable[[], None], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self._on_submit()
                return True
        return super().eventFilter(obj, event)


class OrbitChatWindow(FloatingPopupBase):
    """Compact floating Orbit Chat surface isolated from Pop execution and sensors."""

    open_settings_requested = Signal()
    open_pop_requested = Signal()
    model_selected = Signal(str)
    pin_toggled = Signal(bool)

    COMPACT_HEIGHT = 186
    EXPANDED_HEIGHT = 500
    DEFAULT_WIDTH = 560

    def __init__(
        self,
        chat_service: ChatService,
        *,
        storage: LocalStorage,
        settings: OrbitSettings,
        microphone_service: MicrophoneService | None = None,
        speech_service: SpeechRecognizerService | None = None,
        tts_service: TextToSpeechService | None = None,
        permission_manager: PermissionManager | None = None,
        policy: PermissionPolicy | None = None,
        memory_service: PersonalMemoryService | None = None,
        search_service: UniversalSearchService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            always_on_top=settings.always_on_top,
            animations_enabled=settings.animations_enabled,
            parent=parent,
        )
        self._chat_service = chat_service
        self._storage = storage
        self._settings = settings
        self._mic_service = microphone_service
        self._speech_service = speech_service
        self._tts_service = tts_service
        self._permission_manager = permission_manager
        self._policy = policy
        self._memory_service = memory_service
        self._search_service = search_service
        self._search_dialog: UniversalSearchDialog | None = None
        self._stt_thread: QThread | None = None
        self._stt_worker: SpeechTranscribeWorker | None = None

        self._conversation_id: str | None = None
        self._turns: list[tuple[str, str]] = []
        self._streaming_buffer: str = ""
        self._expanded = False
        self._attachments: list[str] = []

        self._active_thread: QThread | None = None
        self._active_worker: ChatStreamWorker | None = None
        self._active_token: CancellationToken | None = None
        self._active_config: ModelGenerationConfig | None = None

        self.setObjectName("OrbitChatWindow")
        self.setMinimumSize(500, self.COMPACT_HEIGHT)
        self.resize(self.DEFAULT_WIDTH, self.COMPACT_HEIGHT)

        # Header row (slim Lemon AI bar: title, shortcut, and 5 non-clipping primary buttons)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.title_label = QLabel("Orbit Chat")
        self.title_label.setObjectName("TitleLabel")

        self.isolation_badge = QLabel("Chat Only")
        self.isolation_badge.setObjectName("StatusBadgeSafe")
        self.isolation_badge.setToolTip("Chat Only · No System Control privileges")

        self.shortcut_hint = QLabel(settings.chat_shortcut)
        self.shortcut_hint.setObjectName("HintLabel")

        self.history_btn = QPushButton("History")
        self.history_btn.setObjectName("ToolIconButton")
        self.history_btn.setCheckable(True)
        self.history_btn.setToolTip("Show or hide saved conversation history")
        self.history_btn.toggled.connect(self._toggle_history_panel)

        self.new_chat_btn = QPushButton("New")
        self.new_chat_btn.setObjectName("ToolIconButton")
        self.new_chat_btn.setToolTip("Start a new conversation (Ctrl+N)")
        self.new_chat_btn.clicked.connect(self.start_new_chat)

        self.temp_chat_btn = QPushButton("Temp")
        self.temp_chat_btn.setObjectName("ToolIconButton")
        self.temp_chat_btn.setCheckable(True)
        self.temp_chat_btn.setToolTip("Temporary chat (not saved to conversation history or memory)")

        self.search_btn = QPushButton("Search")
        self.search_btn.setObjectName("ToolIconButton")
        self.search_btn.setToolTip("Open Orbit Universal Search (Ctrl+K)")
        self.search_btn.clicked.connect(self.open_universal_search)

        self.expand_btn = QPushButton("Expand")
        self.expand_btn.setObjectName("ToolIconButton")
        self.expand_btn.setToolTip("Expand or collapse conversation area")
        self.expand_btn.clicked.connect(self.toggle_expanded)

        self.pin_btn = QPushButton("Pin")
        self.pin_btn.setObjectName("ToolIconButton")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(settings.always_on_top)
        self.pin_btn.setToolTip("Pinned on top" if settings.always_on_top else "Always on top")
        self.pin_btn.toggled.connect(self._on_pin_toggled)

        self.pop_switch_btn = QPushButton("Pop")
        self.pop_switch_btn.setObjectName("ToolIconButton")
        self.pop_switch_btn.setToolTip("Open Pop Agent window")
        self.pop_switch_btn.clicked.connect(self.open_pop_requested.emit)

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setObjectName("ToolIconButton")
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)

        self.hide_btn = QPushButton("Hide")
        self.hide_btn.setObjectName("ToolIconButton")
        self.hide_btn.setToolTip("Hide Orbit Chat (Escape)")
        self.hide_btn.clicked.connect(self.hide_floating)

        for btn in (
            self.history_btn,
            self.new_chat_btn,
            self.temp_chat_btn,
            self.search_btn,
            self.expand_btn,
            self.pin_btn,
            self.pop_switch_btn,
            self.settings_btn,
            self.hide_btn,
        ):
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        header.addWidget(self.title_label)
        header.addWidget(self.shortcut_hint)
        header.addStretch(1)
        header.addWidget(self.history_btn)
        header.addWidget(self.expand_btn)
        header.addWidget(self.pop_switch_btn)
        header.addWidget(self.settings_btn)
        header.addWidget(self.hide_btn)
        self.card_layout.addLayout(header)

        # Expandable body (History sidebar + Markdown conversation browser)
        self.body_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.body_splitter.setVisible(False)

        self.history_panel = QFrame()
        self.history_panel.setObjectName("PanelBox")
        self.history_panel.setMinimumWidth(185)
        self.history_panel.setMaximumWidth(230)
        self.history_panel.setVisible(False)
        hist_layout = QVBoxLayout(self.history_panel)
        hist_layout.setContentsMargins(8, 8, 8, 8)
        hist_layout.setSpacing(6)

        hist_title = QLabel("Conversations")
        hist_title.setObjectName("HintLabel")
        self.history_list = QListWidget()
        self.history_list.itemClicked.connect(self._on_history_item_clicked)

        hist_btns = QHBoxLayout()
        self.delete_conv_btn = QPushButton("Delete")
        self.delete_conv_btn.setObjectName("ToolIconButton")
        self.delete_conv_btn.clicked.connect(self.delete_selected_conversation)
        self.clear_all_history_btn = QPushButton("Clear All")
        self.clear_all_history_btn.setObjectName("ToolIconButton")
        self.clear_all_history_btn.clicked.connect(self.clear_all_history)
        hist_btns.addWidget(self.delete_conv_btn)
        hist_btns.addWidget(self.clear_all_history_btn)

        hist_layout.addWidget(hist_title)
        hist_layout.addWidget(self.history_list, 1)
        hist_layout.addLayout(hist_btns)

        self.conversation_view = QTextBrowser()
        self.conversation_view.setOpenExternalLinks(False)
        self.conversation_view.setOpenLinks(False)

        self.body_splitter.addWidget(self.history_panel)
        self.body_splitter.addWidget(self.conversation_view)
        self.body_splitter.setStretchFactor(1, 1)
        self.card_layout.addWidget(self.body_splitter, 1)

        # Action toolbar above composer (shown only when expanded or active)
        self.actions_bar_widget = QWidget()
        self.chat_actions_bar = QHBoxLayout(self.actions_bar_widget)
        self.chat_actions_bar.setContentsMargins(0, 0, 0, 0)
        self.chat_actions_bar.setSpacing(6)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setObjectName("ToolIconButton")
        self.copy_btn.setToolTip("Copy last Orbit response (Ctrl+Shift+C)")
        self.copy_btn.clicked.connect(self.copy_last_response)

        self.regen_btn = QPushButton("Retry")
        self.regen_btn.setObjectName("ToolIconButton")
        self.regen_btn.setToolTip("Regenerate last response (Ctrl+R)")
        self.regen_btn.clicked.connect(self.regenerate_last_response)

        self.clear_chat_btn = QPushButton("Clear")
        self.clear_chat_btn.setObjectName("ToolIconButton")
        self.clear_chat_btn.setToolTip("Clear current conversation")
        self.clear_chat_btn.clicked.connect(self.clear_current_chat)

        self.speak_btn = QPushButton("Speak")
        self.speak_btn.setObjectName("ToolIconButton")
        self.speak_btn.setToolTip("Read the last Orbit response aloud using offline Windows TTS")
        self.speak_btn.clicked.connect(self.speak_last_response)

        self.stop_voice_btn = QPushButton("Mute")
        self.stop_voice_btn.setObjectName("ToolIconButton")
        self.stop_voice_btn.setToolTip("Stop active TTS playback")
        self.stop_voice_btn.clicked.connect(self.stop_voice_output)

        self.mic_indicator = QLabel("Mic: Live")
        self.mic_indicator.setObjectName("StatusBadgeDanger")
        self.mic_indicator.setVisible(False)

        self.mic_level_bar = QProgressBar()
        self.mic_level_bar.setRange(0, 100)
        self.mic_level_bar.setFixedWidth(64)
        self.mic_level_bar.setVisible(False)

        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setFixedWidth(84)
        self.loading_bar.setVisible(False)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self.stop_generation)

        self.chat_actions_bar.addWidget(self.copy_btn)
        self.chat_actions_bar.addWidget(self.regen_btn)
        self.chat_actions_bar.addWidget(self.clear_chat_btn)
        self.chat_actions_bar.addWidget(self.speak_btn)
        self.chat_actions_bar.addWidget(self.stop_voice_btn)
        self.chat_actions_bar.addStretch(1)
        self.chat_actions_bar.addWidget(self.mic_indicator)
        self.chat_actions_bar.addWidget(self.mic_level_bar)
        self.chat_actions_bar.addWidget(self.loading_bar)
        self.chat_actions_bar.addWidget(self.stop_btn)
        self.actions_bar_widget.setVisible(False)
        self.card_layout.addWidget(self.actions_bar_widget)

        # Composer container
        composer = QFrame()
        composer.setObjectName("ComposerBox")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(10, 8, 10, 8)
        composer_layout.setSpacing(6)

        self.input_box = QPlainTextEdit()
        self.input_box.setObjectName("SeamlessInput")
        self.input_box.setPlaceholderText(
            "Think with Orbit… (Enter to send, Shift+Enter newline, Esc to hide)"
        )
        self.input_box.setFixedHeight(56)
        self._return_filter = _ComposerReturnFilter(self.send_current_prompt, self.input_box)
        self.input_box.installEventFilter(self._return_filter)
        composer_layout.addWidget(self.input_box)

        controls = QHBoxLayout()
        controls.setSpacing(6)

        self.attach_btn = QPushButton("Attach")
        self.attach_btn.setObjectName("ToolIconButton")
        self.attach_btn.setToolTip("Queue local file reference (attachment parsing arrives in Phase 4/6)")
        self.attach_btn.clicked.connect(self.handle_attach_clicked)

        self.mic_btn = QPushButton("Mic")
        self.mic_btn.setObjectName("ToolIconButton")
        self.mic_btn.setToolTip("Push-to-talk voice input (requires Microphone permission)")
        self.mic_btn.clicked.connect(self.handle_mic_clicked)
        if self._mic_service is not None:
            self._mic_service.register_indicator_listener(self._on_mic_indicator_changed)
        self.refresh_sensor_states()

        self.screen_btn = QPushButton("Screen")
        self.screen_btn.setObjectName("ToolIconButton")
        self.screen_btn.setToolTip("Screen context denied by default (Phases 4/6)")
        self.screen_btn.clicked.connect(self.handle_screen_clicked)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model_combo.lineEdit().setPlaceholderText("Model ID (Settings)")
        self.set_available_models([], selected_model=settings.selected_model)
        self.model_combo.currentTextChanged.connect(self._on_model_combo_changed)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("PrimaryButton")
        self.send_btn.clicked.connect(self.send_current_prompt)

        controls.addWidget(self.attach_btn)
        controls.addWidget(self.mic_btn)
        controls.addWidget(self.screen_btn)
        controls.addWidget(self.model_combo, 1)
        controls.addWidget(self.send_btn)
        composer_layout.addLayout(controls)
        self.card_layout.addWidget(composer)

        # Bottom utility strip, status & resize grip
        footer = QHBoxLayout()
        footer.setSpacing(5)
        self.status_label = QLabel(self._default_status_text())
        self.status_label.setObjectName("HintLabel")
        footer.addWidget(self.isolation_badge)
        footer.addWidget(self.new_chat_btn)
        footer.addWidget(self.temp_chat_btn)
        footer.addWidget(self.search_btn)
        footer.addWidget(self.pin_btn)
        footer.addWidget(self.status_label, 1)
        footer.addWidget(
            self.add_resize_grip(), 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
        )
        self.card_layout.addLayout(footer)

        # Chat window shortcuts
        self._sc_new = QShortcut(QKeySequence("Ctrl+N"), self)
        self._sc_new.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._sc_new.activated.connect(self.start_new_chat)

        self._sc_copy = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        self._sc_copy.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._sc_copy.activated.connect(self.copy_last_response)

        self._sc_regen = QShortcut(QKeySequence("Ctrl+R"), self)
        self._sc_regen.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._sc_regen.activated.connect(self.regenerate_last_response)

        self._sc_search = QShortcut(QKeySequence("Ctrl+K"), self)
        self._sc_search.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._sc_search.activated.connect(self.open_universal_search)

        self._rerender_conversation()
        self.refresh_history_list()

    def _default_status_text(self) -> str:
        offline = " · Offline Mode" if self._settings.offline_mode else ""
        return f"Provider: {self._settings.selected_provider}{offline} · Chat isolated"

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    @property
    def is_generating(self) -> bool:
        return self._active_thread is not None

    @property
    def turns(self) -> list[tuple[str, str]]:
        return list(self._turns)

    def update_shortcut_label(self, shortcut: str) -> None:
        self.shortcut_hint.setText(shortcut)

    def refresh_theme(self) -> None:
        self._rerender_conversation()

    def set_available_models(
        self,
        models: Sequence[ModelDescriptor],
        *,
        selected_model: str | None = None,
    ) -> None:
        target = selected_model if selected_model is not None else self._settings.selected_model
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        seen: set[str] = set()
        for m in models:
            if m.model_id not in seen:
                self.model_combo.addItem(m.model_id)
                seen.add(m.model_id)
        if target and target not in seen:
            self.model_combo.addItem(target)
        if target:
            self.model_combo.setCurrentText(target)
        elif models:
            self.model_combo.setCurrentIndex(0)
            self._settings.selected_model = models[0].model_id
        self.model_combo.blockSignals(False)

    def _on_model_combo_changed(self, text: str) -> None:
        clean = text.strip()
        self._settings.selected_model = clean
        self.model_selected.emit(clean)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self.body_splitter.setVisible(expanded)
        self.actions_bar_widget.setVisible(expanded)
        self.expand_btn.setText("Compact" if expanded else "Expand")
        target_height = self.EXPANDED_HEIGHT if expanded else self.COMPACT_HEIGHT
        self.resize(self.width(), target_height)

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def _toggle_history_panel(self, visible: bool) -> None:
        if visible and not self._expanded:
            self.set_expanded(True)
        self.history_panel.setVisible(visible)
        if visible:
            self.refresh_history_list()

    def _on_pin_toggled(self, checked: bool) -> None:
        self.pin_btn.setText("Pin")
        self.pin_btn.setToolTip("Pinned on top" if checked else "Always on top")
        self.set_always_on_top(checked)
        self.pin_toggled.emit(checked)

    def _rerender_conversation(self) -> None:
        html_doc = render_conversation_html(
            self._turns,
            mode=self._settings.theme,
            streaming_text=self._streaming_buffer,
        )
        self.conversation_view.setHtml(html_doc)
        sb = self.conversation_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def refresh_history_list(self) -> None:
        self.history_list.clear()
        records = self._storage.list_conversations()
        if not records:
            item = QListWidgetItem("No saved conversations")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.history_list.addItem(item)
            return
        for rec in records:
            item = QListWidgetItem(rec.title)
            item.setData(Qt.ItemDataRole.UserRole, rec.conversation_id)
            item.setToolTip(f"{rec.provider_id} · {rec.model_id or 'default'}")
            self.history_list.addItem(item)
            if rec.conversation_id == self._conversation_id:
                self.history_list.setCurrentItem(item)

    def _on_history_item_clicked(self, item: QListWidgetItem) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole)
        if not cid:
            return
        self.load_conversation(str(cid))

    def load_conversation(self, conversation_id: str) -> None:
        if self.is_generating:
            self.stop_generation()
        rec = self._storage.get_conversation(conversation_id)
        if rec is None:
            return
        self._conversation_id = rec.conversation_id
        msgs = self._storage.get_messages(conversation_id)
        self._turns = [(m.role, m.content) for m in msgs]
        self._streaming_buffer = ""
        if not self._expanded:
            self.set_expanded(True)
        self._rerender_conversation()
        self.status_label.setText(f"Loaded '{rec.title}' ({len(msgs)} message(s))")

    def start_new_chat(self) -> None:
        if self.is_generating:
            self.stop_generation()
        self._conversation_id = None
        self._turns = []
        self._streaming_buffer = ""
        self._rerender_conversation()
        self.status_label.setText("Started new conversation.")
        self.input_box.setFocus()

    def clear_current_chat(self) -> None:
        if self.is_generating:
            self.stop_generation()
        if self._conversation_id is not None:
            self._storage.delete_conversation(self._conversation_id)
            self._conversation_id = None
        self._turns = []
        self._streaming_buffer = ""
        self._rerender_conversation()
        self.refresh_history_list()
        self.status_label.setText("Cleared current conversation.")

    def delete_selected_conversation(self) -> None:
        item = self.history_list.currentItem()
        if item is None:
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        if not cid:
            return
        cid_str = str(cid)
        self._storage.delete_conversation(cid_str)
        if self._conversation_id == cid_str:
            self._conversation_id = None
            self._turns = []
            self._rerender_conversation()
        self.refresh_history_list()
        self.status_label.setText("Deleted selected conversation.")

    def clear_all_history(self) -> None:
        if self.is_generating:
            self.stop_generation()
        reply = QMessageBox.question(
            self,
            "Clear Conversation History",
            "Delete all saved Orbit Chat conversations from local SQLite storage?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._storage.clear_all_conversations()
        self._conversation_id = None
        self._turns = []
        self._rerender_conversation()
        self.refresh_history_list()
        self.status_label.setText("All conversation history cleared.")

    def _current_generation_config(self) -> ModelGenerationConfig:
        pid = ProviderId(self._settings.selected_provider)
        model = self.model_combo.currentText().strip() or self._settings.selected_model
        endpoint = self._settings.endpoint_for_provider(pid.value)
        return ModelGenerationConfig(
            provider_id=pid,
            model=model,
            endpoint=endpoint,
            temperature=self._settings.temperature,
            max_tokens=self._settings.max_tokens,
            timeout_seconds=float(self._settings.request_timeout_seconds),
            offline_mode=self._settings.offline_mode,
        )

    def send_current_prompt(self) -> None:
        if self.is_generating:
            self.status_label.setText("Generation in progress — click Stop to cancel first.")
            return
        prompt = self.input_box.toPlainText().strip()
        if not prompt:
            self.status_label.setText("Enter a message before sending.")
            return

        if not self._expanded:
            self.set_expanded(True)

        cfg = self._current_generation_config()
        if not self.is_temporary:
            if self._conversation_id is None:
                rec = self._storage.create_conversation(
                    title=summarize_title(prompt),
                    provider_id=cfg.provider_id.value,
                    model_id=cfg.model,
                )
                self._conversation_id = rec.conversation_id

            self._storage.append_message(
                self._conversation_id,
                "user",
                prompt,
                model_id=cfg.model,
                provider_id=cfg.provider_id.value,
            )
            self.refresh_history_list()
        self._turns.append(("user", prompt))
        self.input_box.clear()
        self._start_stream_for_current_turns(cfg)

    @property
    def is_temporary(self) -> bool:
        return self.temp_chat_btn.isChecked()

    def open_universal_search(self) -> None:
        if self._search_service is None:
            self.status_label.setText("Universal Search service unavailable.")
            return
        if self._search_dialog is None:
            self._search_dialog = UniversalSearchDialog(
                search_service=self._search_service,
                settings=self._settings,
                parent=self,
            )
            self._search_dialog.open_conversation_requested.connect(self.load_conversation)
        self._search_dialog.show()
        self._search_dialog.raise_()
        self._search_dialog.activateWindow()

    def regenerate_last_response(self) -> None:
        if self.is_generating:
            return
        if not self._turns:
            self.status_label.setText("Nothing to regenerate yet.")
            return
        if self._turns[-1][0] in {"assistant", "error"}:
            self._turns.pop()
            if self._conversation_id is not None:
                self._storage.delete_last_assistant_message(self._conversation_id)
        if not any(role == "user" for role, _ in self._turns):
            self._rerender_conversation()
            return
        cfg = self._current_generation_config()
        self._start_stream_for_current_turns(cfg)

    def _start_stream_for_current_turns(self, cfg: ModelGenerationConfig) -> None:
        chat_history = [
            ChatMessage(role=role, content=content)
            for role, content in self._turns
            if role in {"user", "assistant", "system"}
        ]
        if not chat_history:
            return
        if self._memory_service is not None and self._memory_service.enabled and not self.is_temporary:
            latest_user = next((m.content for m in reversed(chat_history) if m.role == "user"), "")
            is_cloud = not is_loopback_url(cfg.endpoint)
            ctx_block = self._memory_service.format_context_block(
                latest_user,
                limit=self._settings.memory_context_limit,
                is_cloud_provider=is_cloud,
            )
            if ctx_block:
                chat_history.insert(0, ChatMessage(role="system", content=ctx_block))

        self._streaming_buffer = ""
        self._rerender_conversation()
        self._set_generating_state(True, f"Generating via {cfg.provider_id.value}…")

        token = CancellationToken(f"chat_{uuid4().hex[:10]}")
        thread = QThread(self)
        worker = ChatStreamWorker(
            chat_service=self._chat_service,
            messages=chat_history,
            config=cfg,
            cancellation_token=token,
        )
        worker.moveToThread(thread)

        thread.started.connect(worker.run)
        worker.chunk_received.connect(self._on_stream_chunk, Qt.ConnectionType.QueuedConnection)
        worker.completed.connect(self._on_stream_completed, Qt.ConnectionType.QueuedConnection)
        worker.cancelled.connect(self._on_stream_cancelled, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._on_stream_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._clear_worker_refs, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)

        self._active_token = token
        self._active_worker = worker
        self._active_thread = thread
        self._active_config = cfg
        thread.start()

    def _set_generating_state(self, generating: bool, status_text: str) -> None:
        self.send_btn.setEnabled(not generating)
        self.regen_btn.setEnabled(not generating)
        self.loading_bar.setVisible(generating)
        self.stop_btn.setVisible(generating)
        self.status_label.setText(status_text)

    @Slot(str)
    def _on_stream_chunk(self, delta: str) -> None:
        self._streaming_buffer += delta
        self._rerender_conversation()

    @Slot(str)
    def _on_stream_completed(self, full_text: str) -> None:
        self._streaming_buffer = ""
        text = full_text.strip()
        cfg = self._active_config
        if text:
            self._turns.append(("assistant", text))
            if not self.is_temporary and self._conversation_id is not None:
                self._storage.append_message(
                    self._conversation_id,
                    "assistant",
                    text,
                    model_id=cfg.model if cfg else "",
                    provider_id=cfg.provider_id.value if cfg else None,
                )
        self._rerender_conversation()
        self.refresh_history_list()
        self._set_generating_state(False, self._default_status_text())
        if text and self._tts_service is not None and self._tts_service.auto_speak:
            self._tts_service.speak(text)

    @Slot(str)
    def _on_stream_cancelled(self, partial_text: str) -> None:
        self._streaming_buffer = ""
        partial = partial_text.strip()
        if partial:
            note = f"{partial}\n\n_(Generation stopped by user)_"
            self._turns.append(("assistant", note))
            if not self.is_temporary and self._conversation_id is not None:
                self._storage.append_message(self._conversation_id, "assistant", note)
        else:
            self._turns.append(("system", "Generation stopped by user."))
        self._rerender_conversation()
        self._set_generating_state(False, "Generation stopped.")

    @Slot(str)
    def _on_stream_failed(self, error_msg: str) -> None:
        self._streaming_buffer = ""
        self._turns.append(("error", f"Connection / Provider Error: {error_msg}"))
        self._rerender_conversation()
        self._set_generating_state(False, f"Error: {error_msg}")

    @Slot()
    def _clear_worker_refs(self) -> None:
        self._active_thread = None
        self._active_worker = None
        self._active_token = None
        self._active_config = None

    def stop_generation(self) -> None:
        if self._active_token is not None:
            self._active_token.cancel("Stopped by user")
        self.status_label.setText("Stopping generation…")

    def wait_for_idle(self, timeout_ms: int = 2000) -> None:
        thread = self._active_thread
        if thread is not None:
            try:
                thread.quit()
                thread.wait(timeout_ms)
            except RuntimeError:
                pass
            self._clear_worker_refs()
        stt_thread = self._stt_thread
        if stt_thread is not None:
            try:
                stt_thread.quit()
                stt_thread.wait(timeout_ms)
            except RuntimeError:
                pass
            self._clear_stt_refs()

    def refresh_sensor_states(self) -> None:
        if is_packaged_sensor_disabled():
            self.mic_btn.setEnabled(False)
            self.mic_btn.setText("Mic")
            self.mic_btn.setToolTip("Microphone capture is unavailable in this packaged preview.")
            self.mic_indicator.setVisible(False)
            self.mic_level_bar.setVisible(False)
            self.actions_bar_widget.setVisible(self._expanded)
            return
        self.mic_btn.setEnabled(True)
        if self._mic_service is not None and self._mic_service.is_recording:
            self.mic_btn.setText("Stop Mic")
            self.actions_bar_widget.setVisible(True)
            self.mic_indicator.setVisible(True)
            self.mic_level_bar.setVisible(True)
            return
        self.mic_indicator.setVisible(False)
        self.mic_level_bar.setVisible(False)
        self.actions_bar_widget.setVisible(self._expanded)
        if self._policy is not None and self._policy.get_level(Capability.MICROPHONE) != PermissionLevel.DENIED:
            self.mic_btn.setText("Mic")
            self.mic_btn.setToolTip("Push-to-talk voice input (Ready)")
        else:
            self.mic_btn.setText("Mic")
            self.mic_btn.setToolTip("Push-to-talk voice input (Denied by default)")

    def _on_mic_indicator_changed(self, active: bool, rms: float) -> None:
        self.mic_indicator.setVisible(active)
        self.mic_level_bar.setVisible(active)
        if active:
            self.mic_level_bar.setValue(min(100, int(rms * 250)))
            self.mic_btn.setText("Stop Mic")
        else:
            self.mic_level_bar.setValue(0)
            self.refresh_sensor_states()

    def speak_last_response(self) -> None:
        if self._tts_service is None:
            self.status_label.setText("Text-to-speech service is unavailable.")
            return
        for role, content in reversed(self._turns):
            if role == "assistant":
                if self._tts_service.speak(content):
                    self.status_label.setText("Speaking last Orbit response (offline Windows TTS).")
                return
        self.status_label.setText("No assistant response to read aloud.")

    def stop_voice_output(self) -> None:
        if self._tts_service is not None:
            self._tts_service.stop()
            self.status_label.setText("Voice playback stopped.")

    def copy_last_response(self) -> None:
        for role, content in reversed(self._turns):
            if role == "assistant":
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(content)
                self.status_label.setText("Copied last Orbit response to clipboard.")
                return
        self.status_label.setText("No assistant response to copy.")

    def handle_attach_clicked(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select file references (file parsing planned in Phase 4/6)",
        )
        if paths:
            self._attachments.extend(paths)
            self.status_label.setText(
                f"Queued {len(paths)} file reference(s); document parsing arrives in a later phase."
            )
        else:
            self.status_label.setText("No file selected.")

    def handle_mic_clicked(self) -> None:
        if self._mic_service is None or self._policy is None:
            self.status_label.setText(
                "Microphone is denied by default. Configure permissions in Settings."
            )
            return
        if self._policy.get_level(Capability.MICROPHONE) == PermissionLevel.DENIED:
            self.status_label.setText(
                "Microphone is denied by default. Grant Microphone permission in Settings → Permissions."
            )
            self.refresh_sensor_states()
            return
        if self._mic_service.is_recording:
            wav_bytes = self._mic_service.stop_recording()
            self.refresh_sensor_states()
            self._start_voice_transcription(wav_bytes)
            return
        try:
            self._mic_service.select_device(self._settings.mic_device_id or None)
            self._mic_service.start_recording(
                task_id=f"chat_mic_{uuid4().hex[:8]}",
                session_id="orbit_chat_voice",
            )
            self.refresh_sensor_states()
            self.status_label.setText("Microphone recording active (Push-to-Talk). Click Stop Mic to transcribe.")
        except Exception as exc:
            self.refresh_sensor_states()
            self.status_label.setText(f"Microphone blocked/unavailable: {exc}")

    def _start_voice_transcription(self, wav_bytes: bytes) -> None:
        if self._speech_service is None:
            self.status_label.setText(f"Captured {len(wav_bytes)} WAV bytes (STT service unavailable).")
            return
        if self._stt_thread is not None:
            self.status_label.setText("Speech transcription already in progress…")
            return
        try:
            mode = STTBackendMode(self._settings.stt_mode)
        except ValueError:
            mode = STTBackendMode.LOCAL_WHISPER_HTTP

        token = CancellationToken(f"stt_{uuid4().hex[:8]}")
        thread = QThread(self)
        worker = SpeechTranscribeWorker(
            speech_service=self._speech_service,
            wav_bytes=wav_bytes,
            mode=mode,
            local_model_path=self._settings.stt_local_model_path,
            endpoint=self._settings.stt_endpoint,
            cloud_provider=ProviderId.OPENAI,
            offline_mode=self._settings.offline_mode,
            cancellation_token=token,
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
        self.status_label.setText("Transcribing voice instruction…")
        thread.start()

    @Slot(object)
    def _on_voice_transcribed(self, result_obj: object) -> None:
        if not isinstance(result_obj, SpeechTranscriptionResult):
            return
        if result_obj.ok and result_obj.text.strip():
            existing = self.input_box.toPlainText().strip()
            combined = f"{existing} {result_obj.text.strip()}".strip() if existing else result_obj.text.strip()
            self.input_box.setPlainText(combined)
            self.status_label.setText(f"Voice transcribed ({result_obj.backend_name}); review and press Enter.")
        else:
            self.status_label.setText(f"Voice transcription note: {result_obj.error or 'Empty speech'}")

    @Slot()
    def _clear_stt_refs(self) -> None:
        self._stt_thread = None
        self._stt_worker = None

    def handle_screen_clicked(self) -> None:
        self.status_label.setText(
            "Screen capture is denied by default and unimplemented in Phase 3 (planned Phases 4/6)."
        )

    def show_floating(self) -> None:
        super().show_floating()
        self.input_box.setFocus()
