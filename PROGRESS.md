# Orbit Development Progress

Current version: `0.1.0` | Current milestone: **Phase 3 Complete (AI Provider Integration & Functional Orbit Chat)**

## Completed Phases

### Phase 1: Initialization, Architecture & Security Foundation
- Project layout, Git remote (`orbit--ai-`), `.gitignore`, `.venv`, and `AGENTS.md`.
- Core contracts, `CancellationToken`, `EmergencyStopController`, and `TaskLifecycleManager` (`app/core/`).
- Centralized fail-closed `PermissionManager`, risk classification, `ProtectedPathGuard`, `PromptInjectionGuard`, secret redaction, and `AuditLogger`.
- Initial Orbit static website (`website/`) and Cloudflare Workers Static Assets config (`wrangler.jsonc`).

### Phase 2: Desktop UI and Global Shortcuts
- `PySide6>=6.12.0` floating desktop UI (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, 8-tab `SettingsWindow`), Light/Dark themes, single-instance lock, and Windows `RegisterHotKey` global shortcuts (`Alt+Space`, `Alt+Shift+Space`, `Ctrl+Alt+Backspace`).

### Phase 3: AI Provider Integration & Functional Orbit Chat
- Modular AI provider adapters (`app/models/`):
  - Local: **LM Studio** (default `http://127.0.0.1:1234/v1`), **Ollama** (`http://127.0.0.1:11434`), **Custom OpenAI-Compatible**.
  - Cloud BYOK: **OpenAI**, **Google Gemini**, **Anthropic Claude**, **Groq**, **OpenRouter**.
- Native Windows Credential Manager BYOK storage (`app/security/credentials.py`) using `advapi32.dll`.
- Functional AI Provider Settings tab (provider & endpoint config, secure key save/clear, async model detection & connection testing, connection status badge, temperature, max tokens, timeout, Offline Mode, default model).
- Asynchronous streaming `OrbitChatWindow` (`QThread` + `ChatStreamWorker`) with Stop generation, Regenerate, Copy response, New Chat, Clear Chat, History sidebar, XSS-safe Markdown/code block rendering, model switching, loading indicator, and error banners.
- Local SQLite persistence (`app/memory/storage.py`) under `%LOCALAPPDATA%\Orbit\orbit.db` for chat history, titles, messages, and non-secret preferences.
- Pop Agent Phase 3 foundation contracts (`app/agent/contracts.py`) for reasoning plans, boundary-validated structured tool calls, and model capability detection (`tools`/`vision`).

## Test Summary (Latest Run)
- Unit & UI suite (`.venv\Scripts\python.exe -m unittest discover -s tests -v`): **34 tests ran — 33 passed, 1 skipped** (`test_windows_credential_manager_roundtrip` skipped in restricted sandbox where `CredWriteW` returns `WinError 5`; `test_windows_credential_manager_ctypes_logic_with_fake_vault` verifies the `ctypes` vault logic deterministically).
- All provider HTTP/streaming tests ran against deterministic mocked `HttpTransport` fixtures because live LM Studio and external internet endpoints are unavailable in the sandbox.

## Known Limitations (Phase 3)
- **Live Provider Verification**: Live LM Studio / Ollama / Cloud API calls were not executed in the sandboxed environment; connectivity and streaming formats were tested via mocked HTTP/SSE/NDJSON responses.
- **Pop Execution Disabled**: Pop Agent generates non-executing `TaskPlan` previews only; computer control, shell execution, browser automation, and sensors remain disabled until Phases 4–6.
- **Attachments / Voice / Screen Context**: Chat UI buttons remain explicitly labeled as unimplemented/denied until Phases 4–6.
- **Windows Login Startup**: Settings checkbox stores preference only until Phase 9 installer integration.
