"""Isolated Orbit Chat interface supporting streaming AI providers with zero system control."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Protocol, Sequence

from app.core.contracts import AssistantMode, CancellationToken
from app.models.contracts import (
    InferenceMessage,
    ModelGenerationConfig,
    ProviderId,
    StreamChunk,
)
from app.models.providers import ProviderRegistry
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
    """Offline stub provider that performs no network or local model calls."""

    provider_name = "none (offline stub)"

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        if not messages:
            raise ValueError("Conversation must contain at least one message.")
        return (
            "No live AI provider is active in this stub. "
            "Configure LM Studio, Ollama, or a cloud provider in Settings -> AI Providers."
        )


class RegistryChatProvider:
    """Bridges ChatService to ProviderRegistry using explicit ModelGenerationConfig."""

    def __init__(
        self,
        registry: ProviderRegistry,
        config_supplier: callable,
    ) -> None:
        self._registry = registry
        self._config_supplier = config_supplier

    @property
    def provider_name(self) -> str:
        cfg: ModelGenerationConfig = self._config_supplier()
        meta = self._registry.get_metadata(cfg.provider_id)
        return f"{meta.display_name} ({cfg.model or 'no model'})"

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        cfg: ModelGenerationConfig = self._config_supplier()
        inf = [InferenceMessage(role=m.role, content=m.content) for m in messages]
        return self._registry.generate(inf, cfg)

    def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        config: ModelGenerationConfig | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        cfg = config or self._config_supplier()
        inf = [InferenceMessage(role=m.role, content=m.content) for m in messages]
        return self._registry.stream(inf, cfg, cancellation_token=cancellation_token)


class ChatService:
    """Strict text-only Orbit Chat service isolated from Pop execution and sensors."""

    mode: AssistantMode = AssistantMode.CHAT
    has_computer_control: bool = False

    def __init__(self, provider: ChatProvider) -> None:
        self._provider = provider

    def set_provider(self, provider: ChatProvider) -> None:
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

    def stream_conversation(
        self,
        messages: Sequence[ChatMessage],
        *,
        config: ModelGenerationConfig | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        """Stream response chunks when provider supports streaming, else yield single chunk."""
        if not messages:
            raise ValueError("Conversation must contain at least one message.")
        if isinstance(self._provider, RegistryChatProvider):
            yield from self._provider.stream(
                messages,
                config=config,
                cancellation_token=cancellation_token,
            )
            return

        if cancellation_token is not None and cancellation_token.is_cancelled:
            return
        reply = self._provider.complete(messages)
        yield StreamChunk(delta_text=reply, done=True, finish_reason="stop")

    @staticmethod
    def wrap_untrusted_reply(reply: str, origin: str = "ai_provider") -> UntrustedContent:
        return UntrustedContent(
            source=TrustSource.MODEL_OUTPUT,
            content=reply,
            origin=origin,
        )


def default_generation_config(
    *,
    provider_id: ProviderId = ProviderId.LM_STUDIO,
    model: str = "",
    endpoint: str = "http://127.0.0.1:1234/v1",
) -> ModelGenerationConfig:
    return ModelGenerationConfig(
        provider_id=provider_id,
        model=model,
        endpoint=endpoint,
    )
