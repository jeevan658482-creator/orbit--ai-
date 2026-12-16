# Orbit architecture

Current design and implementation status for Windows 10 and 11 (Phases 1–3 implemented; Phases 4–10 planned).

## Boundaries

- `main.py` composes services and launches the single-instance PySide6 desktop shell (`--status` and `--json` run without GUI).
- `app/core` owns task contracts, `CancellationToken`, `TaskLifecycleManager`, `EmergencyStopController`, `SingleInstanceGuard`, and `OrbitContext`.
- `app/ui` presents Lemon AI-inspired PySide6 floating windows (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, `SettingsWindow`, and `TrustedPermissionDialog`) on the UI thread, delegating network I/O to background `QThread` workers (`ChatStreamWorker`, `ProviderProbeWorker`).
- `app/hotkeys` registers customizable Chat, Pop, and Emergency Stop global shortcuts (`Alt+Space`, `Alt+Shift+Space`, `Ctrl+Alt+Backspace`) with Windows and internal conflict detection. A shortcut only opens or stops a mode; it never grants access.
- `app/settings` persists non-secret preferences under `%LOCALAPPDATA%\Orbit\settings.json`.

## Chat Isolation & AI Providers

- `app/chat` (`ChatService`, `RegistryChatProvider`) receives conversation text and a narrow inference interface. It has no executor, plugin loader, sensor handles, or authority to start Pop. Model replies are tagged as `UntrustedContent(TrustSource.MODEL_OUTPUT)` and escaped before Markdown HTML rendering.
- `app/models` normalizes model discovery, timeouts, cancellation, offline-mode policy, and SSE/NDJSON streaming for local providers (**LM Studio** default at `http://127.0.0.1:1234/v1`, **Ollama**, **Custom OpenAI-compatible**) and optional BYOK cloud providers (**OpenAI**, **Google Gemini**, **Anthropic Claude**, **Groq**, **OpenRouter**). Default to local inference with no automatic cloud fallback.
- `app/security` handles trust boundaries, risk classification, prompt-injection guards, protected-path guards, local redacted auditing, and Windows Credential Manager storage (`advapi32.dll` `CredWriteW`/`CredReadW`/`CredDeleteW`) so secrets are never written to JSON, SQLite, or logs.

## Pop Foundation & Planned Execution Path

1. `app/agent` provides Phase 3 foundational contracts (`ModelCapabilities`, `ToolDefinition`, boundary-validated `StructuredToolCall`, `TaskPlan`, `Phase3PlanningFoundation`) without executing tools or OS commands.
2. `app/permissions` validates every capability request fail-closed (all 18 sensitive capabilities default to `denied`), requires explicit trusted UI consent for high-risk actions, and rechecks validity via `verify_before_execution`.
3. Future phases (Phases 4–6) will connect `app/automation` (UIA, PyAutoGUI, Playwright), `app/sensors` (screen, mic, camera with visible indicators), and `app/integrations` (Google Workspace, Microsoft Office, dev tools) behind a restricted standard-user broker.

## Storage & Distribution

- `app/memory` (`LocalStorage`) manages per-user SQLite chat conversations, messages, and non-secret preferences under `%LOCALAPPDATA%\Orbit\orbit.db` (outside the Git repository).
- `website/` and `wrangler.jsonc` host the static landing page (Cloudflare Workers Static Assets). `installer/` and `scripts/` will support Phase 9 Windows packaging.
