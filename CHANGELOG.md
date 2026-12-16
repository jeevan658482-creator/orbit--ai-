# Changelog

## 0.1.0 (unreleased)

### Phase 3 — AI Provider Integration & Functional Orbit Chat
- Implemented modular AI provider adapters (`app/models/`) for **LM Studio** (default at `http://127.0.0.1:1234/v1`), **Ollama**, **Custom OpenAI-Compatible**, **OpenAI**, **Google Gemini**, **Anthropic Claude**, **Groq**, and **OpenRouter** using standard-library HTTP/HTTPS streaming and `CancellationToken` abort support.
- Added native Windows Credential Manager storage (`app/security/credentials.py`) via `advapi32.dll` for BYOK API keys (never stored in settings JSON, SQLite, or logs).
- Added local SQLite storage (`app/memory/storage.py`) under `%LOCALAPPDATA%\Orbit\orbit.db` for conversation history, titles, messages, and non-secret preferences, including delete-conversation and clear-all-history controls.
- Upgraded `SettingsWindow` AI Providers tab with provider selection, configurable endpoints, secure API key entry/deletion, async model detection & connection testing, connection status badge, temperature, max tokens, timeout, and Offline Mode.
- Upgraded `OrbitChatWindow` with async background `QThread` streaming, Stop generation, Regenerate, Copy response, New Chat, Clear Chat, History drawer, XSS-safe Markdown + fenced code block rendering (`app/ui/markdown_render.py`), model switching, loading indicator, and connection error display.
- Added Pop Agent Phase 3 planning foundations (`app/agent/contracts.py`) for reasoning drafts, typed tool calls, and model capability detection (`tools`/`vision`) without enabling computer control.
- Added Phase 3 unit and UI tests (`tests/test_phase3_ai_and_storage.py`).

### Phase 2 — Desktop UI and Global Shortcuts
- Added `PySide6>=6.12.0` to `requirements.txt` and `pyproject.toml`.
- Added persistent non-secret settings (`app/settings/`) under `%LOCALAPPDATA%\Orbit\settings.json`.
- Implemented Windows global shortcut registration, `WM_HOTKEY` dispatch, and OS/internal conflict detection (`app/hotkeys/`).
- Implemented single-instance guard and activation forwarding (`app/core/single_instance.py`).
- Built Lemon AI-inspired PySide6 desktop surfaces (`app/ui/`): `OrbitChatWindow` (`Alt+Space`), `PopAgentWindow` (`Alt+Shift+Space`), `FloatingDotWidget`, `SystemTrayManager`, `TrustedPermissionDialog`, and 8-tab `SettingsWindow` with Light/Dark themes.
- Updated `main.py` to launch the desktop shell while preserving `--json` and `--status` CLI diagnostics.

### Phase 1 — Initialization & Security Foundation
- Initialized project structure, Git configuration, virtual environment, contributor rules (`AGENTS.md`), documentation (`docs/`), fail-closed security/permission core (`app/core/`, `app/permissions/`, `app/security/`, `app/chat/`), static website (`website/`), and `wrangler.jsonc`.
