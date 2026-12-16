"""Typed contracts for modular local and cloud AI providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterator, Protocol, Sequence

from app.core.contracts import CancellationToken


class ProviderId(str, Enum):
    """Supported local-first and BYOK cloud AI providers."""

    LM_STUDIO = "lm_studio"
    OLLAMA = "ollama"
    CUSTOM_OPENAI = "custom_openai"
    OPENAI = "openai"
    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    GROQ = "groq"
    OPENROUTER = "openrouter"


@dataclass(frozen=True, slots=True)
class ProviderMetadata:
    """Static capabilities and defaults for an AI provider."""

    provider_id: ProviderId
    display_name: str
    is_local: bool
    default_endpoint: str
    requires_api_key: bool
    supports_streaming: bool = True
    supports_tools: bool = True


@dataclass(frozen=True, slots=True)
class ModelDescriptor:
    """Discovered or configured model entry."""

    model_id: str
    provider_id: ProviderId
    display_name: str = ""
    supports_tools: bool = False
    supports_vision: bool = False
    context_window: int | None = None

    def label(self) -> str:
        return self.display_name or self.model_id


@dataclass(frozen=True, slots=True)
class ModelGenerationConfig:
    """Per-request inference configuration without embedded secrets."""

    provider_id: ProviderId
    model: str
    endpoint: str
    temperature: float = 0.7
    max_tokens: int = 1024
    timeout_seconds: float = 60.0
    offline_mode: bool = False


@dataclass(frozen=True, slots=True)
class InferenceMessage:
    """Provider-neutral conversation turn."""

    role: str
    content: str


@dataclass(frozen=True, slots=True)
class StreamChunk:
    """Incremental text delta from a streaming AI response."""

    delta_text: str
    done: bool = False
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectionTestResult:
    """Result of testing provider connectivity and model discovery."""

    ok: bool
    provider_id: ProviderId
    endpoint: str
    models: list[ModelDescriptor] = field(default_factory=list)
    latency_ms: float = 0.0
    message: str = ""


class AIProviderError(RuntimeError):
    """Base error for AI provider transport, auth, or protocol failures."""


class OfflineModeError(AIProviderError):
    """Raised when a cloud provider is invoked while Offline Mode is enabled."""


class RequestCancelledError(AIProviderError):
    """Raised when an in-flight AI request is cancelled by user or emergency stop."""


class AIProviderAdapter(Protocol):
    """Unified interface implemented by all local and cloud AI provider adapters."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Static metadata describing this provider."""

    def list_models(
        self,
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
    ) -> list[ModelDescriptor]:
        """Query available models from the provider endpoint."""

    def generate(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        """Generate a complete text response synchronously."""

    def stream(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        """Yield incremental response chunks until completion or cancellation."""
