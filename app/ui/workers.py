"""Asynchronous Qt background workers for non-blocking AI streaming and probing."""

from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QObject, Signal, Slot

from app.chat.interface import ChatMessage, ChatService
from app.core.contracts import CancellationToken
from app.models.contracts import (
    AIProviderError,
    ModelGenerationConfig,
    RequestCancelledError,
)
from app.models.providers import ProviderRegistry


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
