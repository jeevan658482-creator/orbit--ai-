"""Isolated Orbit Chat interface with zero computer-control privileges."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from app.core.contracts import AssistantMode
from app.security.boundaries import TrustSource, UntrustedContent


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """Single message in an Orbit Chat conversation."""

    role: str
    content: str


@dataclass(frozen=True, slots=True)
class ChatResponse:
    """Bounded text response from an inference adapter, tagged as untrusted output."""

    text: str
    provider_name: str
    untrusted_output: UntrustedContent


class ChatProvider(Protocol):
    """Narrow text-only inference boundary for Orbit Chat."""

    @property
    def provider_name(self) -> str:
        """Identifier of the configured inference provider."""

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        """Generate a text reply without tool-execution or OS-control authority."""


class NullChatProvider:
    """Offline Phase 1 stub provider that performs no network or local model calls."""

    provider_name = "none (phase-1 scaffold)"

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        if not messages:
            raise ValueError("Conversation must contain at least one message.")
        return (
            "Orbit Chat is in Phase 1 initialization mode. "
            "Model inference adapters will be enabled in Phase 3."
        )


class ChatService:
    """Strict text-only Orbit Chat service isolated from Pop execution and sensors."""

    mode: AssistantMode = AssistantMode.CHAT
    has_computer_control: bool = False

    def __init__(self, provider: ChatProvider) -> None:
        self._provider = provider

    def send_message(self, prompt: str, history: Sequence[ChatMessage] = ()) -> ChatResponse:
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Chat prompt must not be empty.")
        messages = [*history, ChatMessage(role="user", content=clean_prompt)]
        reply = self._provider.complete(messages)
        return ChatResponse(
            text=reply,
            provider_name=self._provider.provider_name,
            untrusted_output=UntrustedContent(
                source=TrustSource.MODEL_OUTPUT,
                content=reply,
                origin=self._provider.provider_name,
            ),
        )
