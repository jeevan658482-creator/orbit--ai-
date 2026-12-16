"""Modular local-first and cloud AI provider package."""

from app.models.contracts import (
    AIProviderAdapter,
    AIProviderError,
    ConnectionTestResult,
    InferenceMessage,
    ModelDescriptor,
    ModelGenerationConfig,
    OfflineModeError,
    ProviderId,
    ProviderMetadata,
    RequestCancelledError,
    StreamChunk,
)
from app.models.http_transport import HttpTransport, UrllibHttpTransport, is_loopback_url, validate_http_url
from app.models.providers import (
    PROVIDER_METADATA_LIST,
    AnthropicAdapter,
    GeminiAdapter,
    OllamaAdapter,
    OpenAICompatibleAdapter,
    ProviderRegistry,
    infer_model_capabilities,
)

__all__ = [
    "AIProviderAdapter",
    "AIProviderError",
    "AnthropicAdapter",
    "ConnectionTestResult",
    "GeminiAdapter",
    "HttpTransport",
    "InferenceMessage",
    "ModelDescriptor",
    "ModelGenerationConfig",
    "OfflineModeError",
    "OllamaAdapter",
    "OpenAICompatibleAdapter",
    "PROVIDER_METADATA_LIST",
    "ProviderId",
    "ProviderMetadata",
    "ProviderRegistry",
    "RequestCancelledError",
    "StreamChunk",
    "UrllibHttpTransport",
    "infer_model_capabilities",
    "is_loopback_url",
    "validate_http_url",
]
