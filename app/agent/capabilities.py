"""Detailed AI model capability detection and limitation reporting for Pop."""

from __future__ import annotations

from dataclasses import dataclass

from app.models.contracts import ModelDescriptor, ProviderId
from app.models.providers import infer_model_capabilities


@dataclass(frozen=True, slots=True)
class DetailedModelCapabilities:
    """Capability matrix reported for the active Pop reasoning model."""

    provider_id: ProviderId
    model_id: str
    supports_text_reasoning: bool = True
    supports_structured_output: bool = True
    supports_native_tool_calling: bool = False
    supports_vision: bool = False
    supports_streaming: bool = True
    limitations_summary: str = ""


def detect_detailed_capabilities(
    *,
    provider_id: ProviderId,
    model_id: str,
    descriptor: ModelDescriptor | None = None,
) -> DetailedModelCapabilities:
    """Inspect provider + model metadata and report supported features and limitations."""
    clean_model = model_id.strip()
    if not clean_model:
        return DetailedModelCapabilities(
            provider_id=provider_id,
            model_id="",
            supports_text_reasoning=False,
            supports_structured_output=False,
            supports_native_tool_calling=False,
            supports_vision=False,
            supports_streaming=False,
            limitations_summary=(
                "No AI model configured; Pop will use deterministic local plan validation only "
                "until a model is selected in Settings -> AI Providers."
            ),
        )

    if descriptor is not None:
        tools = descriptor.supports_tools
        vision = descriptor.supports_vision
    else:
        tools, vision = infer_model_capabilities(clean_model, provider_id)

    lowered = clean_model.lower()
    native_tool_calling = tools and (
        provider_id in {ProviderId.OPENAI, ProviderId.GEMINI, ProviderId.ANTHROPIC, ProviderId.GROQ, ProviderId.OPENROUTER}
        or any(tok in lowered for tok in ("qwen", "llama-3", "llama3", "mistral", "tool", "gpt-oss", "command"))
    )

    notes: list[str] = []
    if not native_tool_calling:
        notes.append("Native tool calling uncertain; using validated JSON structured-output parsing.")
    if not vision:
        notes.append("Vision unsupported; Pop will prefer Windows UI Automation accessibility text.")
    if not notes:
        notes.append("Supports text reasoning, structured output, tool calling, vision, and streaming.")

    return DetailedModelCapabilities(
        provider_id=provider_id,
        model_id=clean_model,
        supports_text_reasoning=True,
        supports_structured_output=True,
        supports_native_tool_calling=native_tool_calling,
        supports_vision=vision,
        supports_streaming=True,
        limitations_summary=" ".join(notes),
    )
