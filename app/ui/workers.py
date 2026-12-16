"""Asynchronous Qt background workers for non-blocking AI streaming and probing."""

from __future__ import annotations

from threading import Event
from typing import Mapping, Sequence

from PySide6.QtCore import QObject, Signal, Slot

from app.agent.contracts import PlannedStep, TaskPlan
from app.agent.engine import AgentCallbacks, AgentRunReport, PopAgentEngine
from app.agent.planner import PlanningTelemetry
from app.automation.executor import BrokeredToolExecutor, ToolExecutionResult
from app.chat.interface import ChatMessage, ChatService
from app.core.contracts import AssistantMode, CancellationToken, TaskContract
from app.models.contracts import (
    AIProviderError,
    ModelDescriptor,
    ModelGenerationConfig,
    RequestCancelledError,
)
from app.models.providers import ProviderRegistry
from app.sensors.speech import SpeechRecognizerService, SpeechTranscriptionResult, STTBackendMode


class ChatStreamWorker(QObject):
    """Streams AI chat chunks on a background QThread without blocking the UI."""

    chunk_received = Signal(str)
    completed = Signal(str)
    cancelled = Signal(str)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        *,
        chat_service: ChatService,
        messages: Sequence[ChatMessage],
        config: ModelGenerationConfig,
        cancellation_token: CancellationToken,
    ) -> None:
        super().__init__()
        self._chat_service = chat_service
        self._messages = list(messages)
        self._config = config
        self._token = cancellation_token

    @Slot()
    def run(self) -> None:
        accumulated: list[str] = []
        try:
            for chunk in self._chat_service.stream_conversation(
                self._messages,
                config=self._config,
                cancellation_token=self._token,
            ):
                if self._token.is_cancelled:
                    self.cancelled.emit("".join(accumulated))
                    return
                if chunk.delta_text:
                    accumulated.append(chunk.delta_text)
                    self.chunk_received.emit(chunk.delta_text)
            if self._token.is_cancelled:
                self.cancelled.emit("".join(accumulated))
            else:
                self.completed.emit("".join(accumulated))
        except RequestCancelledError:
            self.cancelled.emit("".join(accumulated))
        except AIProviderError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # pragma: no cover - defensive UI isolation
            self.failed.emit(f"Unexpected inference error: {exc}")
        finally:
            self.finished.emit()


class SpeechTranscribeWorker(QObject):
    """Runs speech-to-text recognition on a background QThread without blocking UI."""

    transcription_ready = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        speech_service: SpeechRecognizerService,
        wav_bytes: bytes,
        mode: STTBackendMode,
        local_model_path: str,
        endpoint: str,
        cloud_provider: ProviderId,
        offline_mode: bool,
        cancellation_token: CancellationToken,
    ) -> None:
        super().__init__()
        self._speech = speech_service
        self._wav_bytes = wav_bytes
        self._mode = mode
        self._local_model_path = local_model_path
        self._endpoint = endpoint
        self._cloud_provider = cloud_provider
        self._offline_mode = offline_mode
        self._token = cancellation_token

    @Slot()
    def run(self) -> None:
        result: SpeechTranscriptionResult = self._speech.transcribe_wav(
            self._wav_bytes,
            mode=self._mode,
            local_model_path=self._local_model_path,
            endpoint=self._endpoint,
            cloud_provider=self._cloud_provider,
            offline_mode=self._offline_mode,
            cancellation_token=self._token,
        )
        self.transcription_ready.emit(result)
        self.finished.emit()


class ProviderProbeWorker(QObject):
    """Tests provider connectivity and discovers models asynchronously."""

    probe_completed = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        registry: ProviderRegistry,
        config: ModelGenerationConfig,
    ) -> None:
        super().__init__()
        self._registry = registry
        self._config = config

    @Slot()
    def run(self) -> None:
        result = self._registry.test_connection(self._config)
        self.probe_completed.emit(result)
        self.finished.emit()


class ToolExecutionWorker(QObject):
    """Executes a single manually triggered Phase 4 tool on a background QThread."""

    execution_completed = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        executor: BrokeredToolExecutor,
        tool_name: str,
        arguments: Mapping[str, object],
        task_id: str,
        session_id: str,
        cancellation_token: CancellationToken,
    ) -> None:
        super().__init__()
        self._executor = executor
        self._tool_name = tool_name
        self._arguments = dict(arguments)
        self._task_id = task_id
        self._session_id = session_id
        self._token = cancellation_token

    @Slot()
    def run(self) -> None:
        result: ToolExecutionResult = self._executor.execute(
            mode=AssistantMode.POP,
            tool_name=self._tool_name,
            arguments=self._arguments,
            task_id=self._task_id,
            session_id=self._session_id,
            cancellation_token=self._token,
        )
        self.execution_completed.emit(result)
        self.finished.emit()


class AgentTaskWorker(QObject):
    """Runs PopAgentEngine planning and execution asynchronously off the UI thread."""

    status_changed = Signal(str)
    plan_ready = Signal(object)
    step_updated = Signal(int, object)
    run_completed = Signal(object)
    run_failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        *,
        engine: PopAgentEngine,
        instruction: str,
        task: TaskContract,
        session_id: str,
        model_config: ModelGenerationConfig,
        model_descriptor: ModelDescriptor | None = None,
        pause_event: Event,
        pre_planned: tuple[object, TaskPlan, object] | None = None,
        plan_only: bool = False,
    ) -> None:
        super().__init__()
        self._engine = engine
        self._instruction = instruction
        self._task = task
        self._session_id = session_id
        self._model_config = model_config
        self._model_descriptor = model_descriptor
        self._pause_event = pause_event
        self._pre_planned = pre_planned
        self._plan_only = plan_only

    @Slot()
    def run(self) -> None:
        try:
            telemetry = PlanningTelemetry()
            if self._pre_planned is not None:
                objective, plan, caps = self._pre_planned
                telemetry.ai_requests = 1
            else:
                self.status_changed.emit("Understanding objective & generating task plan…")
                objective, plan, caps = self._engine.prepare_plan(
                    self._instruction,
                    task=self._task,
                    session_id=self._session_id,
                    model_config=self._model_config,
                    model_descriptor=self._model_descriptor,
                    telemetry=telemetry,
                )
            self.plan_ready.emit(plan)
            if self._plan_only:
                self.run_completed.emit((objective, plan, caps))
                return

            callbacks = AgentCallbacks(
                on_status=lambda msg: self.status_changed.emit(msg),
                on_plan_ready=lambda p: self.plan_ready.emit(p),
                on_step_started=lambda idx, st: self.step_updated.emit(idx, st),
                on_step_finished=lambda idx, st: self.step_updated.emit(idx, st),
            )
            report: AgentRunReport = self._engine.run_plan(
                task=self._task,
                objective=objective,
                plan=plan,
                capabilities=caps,
                session_id=self._session_id,
                pause_event=self._pause_event,
                telemetry=telemetry,
                callbacks=callbacks,
            )
            self.run_completed.emit(report)
        except Exception as exc:
            self.run_failed.emit(str(exc))
        finally:
            self.finished.emit()


class SpeechTranscribeWorker(QObject):
    """Runs speech-to-text recognition on a background QThread without blocking UI."""

    transcription_ready = Signal(object)
    finished = Signal()

    def __init__(
        self,
        *,
        speech_service: SpeechRecognizerService,
        wav_bytes: bytes,
        mode: STTBackendMode,
        local_model_path: str,
        endpoint: str,
        cloud_provider: ProviderId,
        offline_mode: bool,
        cancellation_token: CancellationToken,
    ) -> None:
        super().__init__()
        self._speech = speech_service
        self._wav_bytes = wav_bytes
        self._mode = mode
        self._local_model_path = local_model_path
        self._endpoint = endpoint
        self._cloud_provider = cloud_provider
        self._offline_mode = offline_mode
        self._token = cancellation_token

    @Slot()
    def run(self) -> None:
        result: SpeechTranscriptionResult = self._speech.transcribe_wav(
            self._wav_bytes,
            mode=self._mode,
            local_model_path=self._local_model_path,
            endpoint=self._endpoint,
            cloud_provider=self._cloud_provider,
            offline_mode=self._offline_mode,
            cancellation_token=self._token,
        )
        self.transcription_ready.emit(result)
        self.finished.emit()
