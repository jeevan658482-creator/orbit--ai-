"""Official AI provider adapters and registry for Orbit (local-first + BYOK cloud)."""

from __future__ import annotations

import json
import time
import urllib.parse
from typing import Iterator, Sequence

from app.core.contracts import CancellationToken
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
from app.models.http_transport import HttpTransport, UrllibHttpTransport, validate_http_url
from app.security.credentials import CredentialStore, credential_target_for_provider


def infer_model_capabilities(model_id: str, provider_id: ProviderId) -> tuple[bool, bool]:
    """Heuristic capability hints (supports_tools, supports_vision) from model name/provider."""
    lowered = model_id.lower()
    supports_vision = any(
        hint in lowered
        for hint in ("vision", "vl", "gpt-4o", "gpt-4.1", "gemini", "claude-3", "claude-4", "llava", "pixtral")
    )
    supports_tools = provider_id in {
        ProviderId.LM_STUDIO,
        ProviderId.OLLAMA,
        ProviderId.OPENAI,
        ProviderId.GEMINI,
        ProviderId.ANTHROPIC,
        ProviderId.GROQ,
        ProviderId.OPENROUTER,
        ProviderId.CUSTOM_OPENAI,
    } and not any(hint in lowered for hint in ("embed", "whisper", "tts"))
    return supports_tools, supports_vision


class OpenAICompatibleAdapter:
    """Adapter for LM Studio, Custom OpenAI endpoints, OpenAI, Groq, and OpenRouter."""

    def __init__(self, metadata: ProviderMetadata, transport: HttpTransport) -> None:
        self._metadata = metadata
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        return self._metadata

    def _headers(self, api_key: str | None) -> dict[str, str]:
        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        elif self._metadata.requires_api_key:
            raise AIProviderError(
                f"{self._metadata.display_name} requires an API key. Add one in Settings -> AI Providers."
            )
        if self._metadata.provider_id == ProviderId.OPENROUTER:
            headers["HTTP-Referer"] = "https://github.com/jeevan658482-creator/orbit--ai-"
            headers["X-Title"] = "Orbit"
        return headers

    def _base_url(self, config: ModelGenerationConfig) -> str:
        endpoint = config.endpoint.strip() or self._metadata.default_endpoint
        return validate_http_url(endpoint, offline_mode=config.offline_mode)

    def list_models(
        self,
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
    ) -> list[ModelDescriptor]:
        base = self._base_url(config)
        # OpenAI-compatible APIs use /v1/models; allow user to pass base with or without /v1.
        url = f"{base}/models"
        headers = self._headers(api_key) if (api_key or self._metadata.requires_api_key) else {}
        data = self._transport.request_json(
            "GET",
            url,
            headers=headers,
            timeout_seconds=min(config.timeout_seconds, 15.0),
        )
        raw_items = data.get("data")
        if not isinstance(raw_items, list):
            return []
        models: list[ModelDescriptor] = []
        for entry in raw_items:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            mid = str(entry["id"])
            tools, vision = infer_model_capabilities(mid, self._metadata.provider_id)
            models.append(
                ModelDescriptor(
                    model_id=mid,
                    provider_id=self._metadata.provider_id,
                    display_name=mid,
                    supports_tools=tools,
                    supports_vision=vision,
                )
            )
        return models

    def _payload(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        stream: bool,
    ) -> dict[str, object]:
        if not config.model.strip():
            raise AIProviderError("Select or configure a model before sending a message.")
        return {
            "model": config.model.strip(),
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": float(config.temperature),
            "max_tokens": int(config.max_tokens),
            "stream": stream,
        }

    def generate(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        base = self._base_url(config)
        data = self._transport.request_json(
            "POST",
            f"{base}/chat/completions",
            headers=self._headers(api_key),
            payload=self._payload(messages, config, stream=False),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIProviderError("Provider response contained no choices.")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict) or "content" not in message:
            raise AIProviderError("Provider choice contained no message content.")
        return str(message.get("content") or "")

    def stream(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        base = self._base_url(config)
        lines = self._transport.stream_lines(
            "POST",
            f"{base}/chat/completions",
            headers=self._headers(api_key),
            payload=self._payload(messages, config, stream=True),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        for line in lines:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")
            stripped = line.strip()
            if not stripped or stripped.startswith(":"):
                continue
            if not stripped.startswith("data:"):
                continue
            data_str = stripped[5:].strip()
            if data_str == "[DONE]":
                yield StreamChunk(delta_text="", done=True, finish_reason="stop")
                return
            try:
                chunk_obj = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            choices = chunk_obj.get("choices") if isinstance(chunk_obj, dict) else None
            if not isinstance(choices, list) or not choices:
                continue
            first = choices[0] if isinstance(choices[0], dict) else {}
            delta = first.get("delta") if isinstance(first.get("delta"), dict) else {}
            content = delta.get("content")
            finish_reason = first.get("finish_reason")
            if content:
                yield StreamChunk(
                    delta_text=str(content),
                    done=bool(finish_reason),
                    finish_reason=str(finish_reason) if finish_reason else None,
                )
            elif finish_reason:
                yield StreamChunk(delta_text="", done=True, finish_reason=str(finish_reason))


class OllamaAdapter:
    """Official Ollama REST API adapter (/api/tags and /api/chat)."""

    def __init__(self, metadata: ProviderMetadata, transport: HttpTransport) -> None:
        self._metadata = metadata
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        return self._metadata

    def _base_url(self, config: ModelGenerationConfig) -> str:
        raw = (config.endpoint.strip() or self._metadata.default_endpoint).rstrip("/")
        if raw.endswith("/v1"):
            raw = raw[:-3]
        return validate_http_url(raw, offline_mode=config.offline_mode)

    def list_models(
        self,
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
    ) -> list[ModelDescriptor]:
        del api_key
        base = self._base_url(config)
        data = self._transport.request_json(
            "GET",
            f"{base}/api/tags",
            timeout_seconds=min(config.timeout_seconds, 15.0),
        )
        raw_models = data.get("models")
        if not isinstance(raw_models, list):
            return []
        models: list[ModelDescriptor] = []
        for entry in raw_models:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            mid = str(entry["name"])
            tools, vision = infer_model_capabilities(mid, ProviderId.OLLAMA)
            models.append(
                ModelDescriptor(
                    model_id=mid,
                    provider_id=ProviderId.OLLAMA,
                    display_name=mid,
                    supports_tools=tools,
                    supports_vision=vision,
                )
            )
        return models

    def _payload(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        stream: bool,
    ) -> dict[str, object]:
        if not config.model.strip():
            raise AIProviderError("Select or pull an Ollama model first (Ollama will not download models automatically).")
        return {
            "model": config.model.strip(),
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": stream,
            "options": {
                "temperature": float(config.temperature),
                "num_predict": int(config.max_tokens),
            },
        }

    def generate(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        del api_key
        base = self._base_url(config)
        data = self._transport.request_json(
            "POST",
            f"{base}/api/chat",
            payload=self._payload(messages, config, stream=False),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        msg = data.get("message")
        if not isinstance(msg, dict):
            raise AIProviderError("Ollama response contained no message object.")
        return str(msg.get("content") or "")

    def stream(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        del api_key
        base = self._base_url(config)
        lines = self._transport.stream_lines(
            "POST",
            f"{base}/api/chat",
            payload=self._payload(messages, config, stream=True),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        for line in lines:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
            content = str(msg.get("content") or "")
            done = bool(obj.get("done", False))
            if content or done:
                yield StreamChunk(
                    delta_text=content,
                    done=done,
                    finish_reason=str(obj.get("done_reason") or ("stop" if done else "")) or None,
                )


class GeminiAdapter:
    """Official Google Gemini REST API adapter (v1beta generateContent & SSE)."""

    def __init__(self, metadata: ProviderMetadata, transport: HttpTransport) -> None:
        self._metadata = metadata
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        return self._metadata

    def _require_key(self, api_key: str | None) -> str:
        if not api_key or not api_key.strip():
            raise AIProviderError("Google Gemini requires an API key in Settings -> AI Providers.")
        return api_key.strip()

    def _base_url(self, config: ModelGenerationConfig) -> str:
        endpoint = config.endpoint.strip() or self._metadata.default_endpoint
        return validate_http_url(endpoint, offline_mode=config.offline_mode)

    def list_models(
        self,
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
    ) -> list[ModelDescriptor]:
        key = self._require_key(api_key)
        base = self._base_url(config)
        data = self._transport.request_json(
            "GET",
            f"{base}/models",
            headers={"x-goog-api-key": key},
            timeout_seconds=min(config.timeout_seconds, 15.0),
        )
        raw_models = data.get("models")
        if not isinstance(raw_models, list):
            return []
        models: list[ModelDescriptor] = []
        for entry in raw_models:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            methods = entry.get("supportedGenerationMethods") or []
            if isinstance(methods, list) and methods and "generateContent" not in methods:
                continue
            full_name = str(entry["name"])
            mid = full_name.removeprefix("models/")
            display = str(entry.get("displayName") or mid)
            tools, vision = infer_model_capabilities(mid, ProviderId.GEMINI)
            models.append(
                ModelDescriptor(
                    model_id=mid,
                    provider_id=ProviderId.GEMINI,
                    display_name=display,
                    supports_tools=tools,
                    supports_vision=vision,
                )
            )
        return models

    def _payload(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
    ) -> dict[str, object]:
        if not config.model.strip():
            raise AIProviderError("Select a Gemini model first.")
        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, object]] = []
        for m in messages:
            if m.role == "system":
                system_parts.append({"text": m.content})
            else:
                role = "model" if m.role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": m.content}]})
        body: dict[str, object] = {
            "contents": contents,
            "generationConfig": {
                "temperature": float(config.temperature),
                "maxOutputTokens": int(config.max_tokens),
            },
        }
        if system_parts:
            body["systemInstruction"] = {"parts": system_parts}
        return body

    @staticmethod
    def _extract_text(obj: dict[str, object]) -> str:
        candidates = obj.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return ""
        content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
        if not isinstance(content, dict):
            return ""
        parts = content.get("parts")
        if not isinstance(parts, list):
            return ""
        return "".join(str(part.get("text") or "") for part in parts if isinstance(part, dict))

    def generate(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        key = self._require_key(api_key)
        base = self._base_url(config)
        model_id = urllib.parse.quote(config.model.strip(), safe="-._")
        data = self._transport.request_json(
            "POST",
            f"{base}/models/{model_id}:generateContent",
            headers={"x-goog-api-key": key},
            payload=self._payload(messages, config),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        return self._extract_text(data)

    def stream(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        key = self._require_key(api_key)
        base = self._base_url(config)
        model_id = urllib.parse.quote(config.model.strip(), safe="-._")
        lines = self._transport.stream_lines(
            "POST",
            f"{base}/models/{model_id}:streamGenerateContent?alt=sse",
            headers={"x-goog-api-key": key},
            payload=self._payload(messages, config),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        for line in lines:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")
            stripped = line.strip()
            if not stripped.startswith("data:"):
                continue
            try:
                obj = json.loads(stripped[5:].strip())
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            text = self._extract_text(obj)
            if text:
                yield StreamChunk(delta_text=text, done=False)
        yield StreamChunk(delta_text="", done=True, finish_reason="stop")


class AnthropicAdapter:
    """Official Anthropic Messages API adapter (v1/messages)."""

    ANTHROPIC_VERSION = "2023-06-01"

    def __init__(self, metadata: ProviderMetadata, transport: HttpTransport) -> None:
        self._metadata = metadata
        self._transport = transport

    @property
    def metadata(self) -> ProviderMetadata:
        return self._metadata

    def _headers(self, api_key: str | None) -> dict[str, str]:
        if not api_key or not api_key.strip():
            raise AIProviderError("Anthropic Claude requires an API key in Settings -> AI Providers.")
        return {
            "x-api-key": api_key.strip(),
            "anthropic-version": self.ANTHROPIC_VERSION,
        }

    def _base_url(self, config: ModelGenerationConfig) -> str:
        endpoint = config.endpoint.strip() or self._metadata.default_endpoint
        return validate_http_url(endpoint, offline_mode=config.offline_mode)

    def list_models(
        self,
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
    ) -> list[ModelDescriptor]:
        base = self._base_url(config)
        data = self._transport.request_json(
            "GET",
            f"{base}/models",
            headers=self._headers(api_key),
            timeout_seconds=min(config.timeout_seconds, 15.0),
        )
        raw_items = data.get("data")
        if not isinstance(raw_items, list):
            return []
        models: list[ModelDescriptor] = []
        for entry in raw_items:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            mid = str(entry["id"])
            display = str(entry.get("display_name") or mid)
            tools, vision = infer_model_capabilities(mid, ProviderId.ANTHROPIC)
            models.append(
                ModelDescriptor(
                    model_id=mid,
                    provider_id=ProviderId.ANTHROPIC,
                    display_name=display,
                    supports_tools=tools,
                    supports_vision=vision,
                )
            )
        return models

    def _payload(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        stream: bool,
    ) -> dict[str, object]:
        if not config.model.strip():
            raise AIProviderError("Select a Claude model first.")
        system_chunks: list[str] = []
        chat_msgs: list[dict[str, str]] = []
        for m in messages:
            if m.role == "system":
                system_chunks.append(m.content)
            else:
                chat_msgs.append({"role": m.role, "content": m.content})
        payload: dict[str, object] = {
            "model": config.model.strip(),
            "messages": chat_msgs,
            "max_tokens": int(config.max_tokens),
            "temperature": float(config.temperature),
            "stream": stream,
        }
        if system_chunks:
            payload["system"] = "\n\n".join(system_chunks)
        return payload

    def generate(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        base = self._base_url(config)
        data = self._transport.request_json(
            "POST",
            f"{base}/messages",
            headers=self._headers(api_key),
            payload=self._payload(messages, config, stream=False),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        content_blocks = data.get("content")
        if not isinstance(content_blocks, list):
            raise AIProviderError("Anthropic response contained no content blocks.")
        return "".join(
            str(block.get("text") or "")
            for block in content_blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )

    def stream(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        api_key: str | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        base = self._base_url(config)
        lines = self._transport.stream_lines(
            "POST",
            f"{base}/messages",
            headers=self._headers(api_key),
            payload=self._payload(messages, config, stream=True),
            timeout_seconds=config.timeout_seconds,
            cancellation_token=cancellation_token,
        )
        for line in lines:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")
            stripped = line.strip()
            if not stripped.startswith("data:"):
                continue
            try:
                obj = json.loads(stripped[5:].strip())
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            event_type = obj.get("type")
            if event_type == "content_block_delta":
                delta = obj.get("delta")
                if isinstance(delta, dict) and delta.get("type") == "text_delta":
                    text = str(delta.get("text") or "")
                    if text:
                        yield StreamChunk(delta_text=text, done=False)
            elif event_type == "message_stop":
                yield StreamChunk(delta_text="", done=True, finish_reason="stop")
                return


PROVIDER_METADATA_LIST: tuple[ProviderMetadata, ...] = (
    ProviderMetadata(
        provider_id=ProviderId.LM_STUDIO,
        display_name="LM Studio (Local)",
        is_local=True,
        default_endpoint="http://127.0.0.1:1234/v1",
        requires_api_key=False,
    ),
    ProviderMetadata(
        provider_id=ProviderId.OLLAMA,
        display_name="Ollama (Local)",
        is_local=True,
        default_endpoint="http://127.0.0.1:11434",
        requires_api_key=False,
    ),
    ProviderMetadata(
        provider_id=ProviderId.CUSTOM_OPENAI,
        display_name="Custom OpenAI-Compatible",
        is_local=True,
        default_endpoint="http://127.0.0.1:8000/v1",
        requires_api_key=False,
    ),
    ProviderMetadata(
        provider_id=ProviderId.OPENAI,
        display_name="OpenAI",
        is_local=False,
        default_endpoint="https://api.openai.com/v1",
        requires_api_key=True,
    ),
    ProviderMetadata(
        provider_id=ProviderId.GEMINI,
        display_name="Google Gemini",
        is_local=False,
        default_endpoint="https://generativelanguage.googleapis.com/v1beta",
        requires_api_key=True,
    ),
    ProviderMetadata(
        provider_id=ProviderId.ANTHROPIC,
        display_name="Anthropic Claude",
        is_local=False,
        default_endpoint="https://api.anthropic.com/v1",
        requires_api_key=True,
    ),
    ProviderMetadata(
        provider_id=ProviderId.GROQ,
        display_name="Groq",
        is_local=False,
        default_endpoint="https://api.groq.com/openai/v1",
        requires_api_key=True,
    ),
    ProviderMetadata(
        provider_id=ProviderId.OPENROUTER,
        display_name="OpenRouter",
        is_local=False,
        default_endpoint="https://openrouter.ai/api/v1",
        requires_api_key=True,
    ),
)


class ProviderRegistry:
    """Central registry resolving AI provider adapters, credentials, and offline policy."""

    def __init__(
        self,
        *,
        credential_store: CredentialStore,
        transport: HttpTransport | None = None,
    ) -> None:
        self._credentials = credential_store
        self._transport: HttpTransport = transport or UrllibHttpTransport()
        self._adapters: dict[ProviderId, AIProviderAdapter] = {}
        for meta in PROVIDER_METADATA_LIST:
            if meta.provider_id == ProviderId.OLLAMA:
                self._adapters[meta.provider_id] = OllamaAdapter(meta, self._transport)
            elif meta.provider_id == ProviderId.GEMINI:
                self._adapters[meta.provider_id] = GeminiAdapter(meta, self._transport)
            elif meta.provider_id == ProviderId.ANTHROPIC:
                self._adapters[meta.provider_id] = AnthropicAdapter(meta, self._transport)
            else:
                self._adapters[meta.provider_id] = OpenAICompatibleAdapter(meta, self._transport)

    def all_metadata(self) -> tuple[ProviderMetadata, ...]:
        return PROVIDER_METADATA_LIST

    def get_metadata(self, provider_id: ProviderId) -> ProviderMetadata:
        return self._adapters[provider_id].metadata

    def get_adapter(self, provider_id: ProviderId) -> AIProviderAdapter:
        if provider_id not in self._adapters:
            raise AIProviderError(f"Unsupported provider: {provider_id}")
        return self._adapters[provider_id]

    def get_api_key(self, provider_id: ProviderId) -> str | None:
        return self._credentials.get_secret(credential_target_for_provider(provider_id.value))

    def set_api_key(self, provider_id: ProviderId, api_key: str) -> None:
        self._credentials.set_secret(credential_target_for_provider(provider_id.value), api_key)

    def delete_api_key(self, provider_id: ProviderId) -> None:
        self._credentials.delete_secret(credential_target_for_provider(provider_id.value))

    def has_api_key(self, provider_id: ProviderId) -> bool:
        return self._credentials.has_secret(credential_target_for_provider(provider_id.value))

    def _enforce_offline(self, provider_id: ProviderId, config: ModelGenerationConfig) -> None:
        meta = self.get_metadata(provider_id)
        if config.offline_mode:
            validate_http_url(
                config.endpoint or meta.default_endpoint,
                offline_mode=True,
            )

    def list_models(self, config: ModelGenerationConfig) -> list[ModelDescriptor]:
        self._enforce_offline(config.provider_id, config)
        adapter = self.get_adapter(config.provider_id)
        return adapter.list_models(config, api_key=self.get_api_key(config.provider_id))

    def test_connection(self, config: ModelGenerationConfig) -> ConnectionTestResult:
        started = time.perf_counter()
        try:
            self._enforce_offline(config.provider_id, config)
            models = self.list_models(config)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return ConnectionTestResult(
                ok=True,
                provider_id=config.provider_id,
                endpoint=config.endpoint,
                models=models,
                latency_ms=round(elapsed_ms, 1),
                message=f"Connected · {len(models)} model(s) detected ({elapsed_ms:.0f} ms).",
            )
        except OfflineModeError as exc:
            return ConnectionTestResult(
                ok=False,
                provider_id=config.provider_id,
                endpoint=config.endpoint,
                message=str(exc),
            )
        except AIProviderError as exc:
            return ConnectionTestResult(
                ok=False,
                provider_id=config.provider_id,
                endpoint=config.endpoint,
                message=str(exc),
            )

    def generate(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        cancellation_token: CancellationToken | None = None,
    ) -> str:
        self._enforce_offline(config.provider_id, config)
        adapter = self.get_adapter(config.provider_id)
        return adapter.generate(
            messages,
            config,
            api_key=self.get_api_key(config.provider_id),
            cancellation_token=cancellation_token,
        )

    def stream(
        self,
        messages: Sequence[InferenceMessage],
        config: ModelGenerationConfig,
        *,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[StreamChunk]:
        self._enforce_offline(config.provider_id, config)
        adapter = self.get_adapter(config.provider_id)
        return adapter.stream(
            messages,
            config,
            api_key=self.get_api_key(config.provider_id),
            cancellation_token=cancellation_token,
        )
