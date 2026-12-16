# Orbit architecture

Current design and implementation status for Windows 10 and 11 (Phases 1–4 implemented; Phases 5–10 planned).

## Boundaries

- `main.py` composes services via `create_application_context()` and launches the single-instance PySide6 desktop shell (`--status` and `--json` run without GUI).
- `app/core` owns task contracts, `CancellationToken`, `TaskLifecycleManager`, `EmergencyStopController`, `SingleInstanceGuard`, and `OrbitContext`.
- `app/ui` presents Lemon AI-inspired PySide6 windows (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, `SettingsWindow`, `TrustedPermissionDialog`) on the UI thread, delegating streaming, provider probes, and manual tool execution to background `QThread` workers.
- `app/hotkeys` registers customizable global shortcuts (`Alt+Space` Chat, `Alt+Shift+Space` Pop, `Ctrl+Alt+Esc` Emergency Stop) with Windows and internal conflict detection.
- `app/settings` persists non-secret preferences, allowlists, and protected folder lists under `%LOCALAPPDATA%\Orbit\settings.json`.

## Chat Isolation & AI Providers

- `app/chat` (`ChatService`, `RegistryChatProvider`) has no tool executor, sensor handles, or authority to invoke Pop. Model replies are tagged `UntrustedContent(TrustSource.MODEL_OUTPUT)` and HTML-escaped before Markdown rendering.
- `app/models` normalizes model discovery, timeouts, cancellation, offline mode, and SSE/NDJSON streaming for local providers (**LM Studio** default at `http://127.0.0.1:1234/v1`, **Ollama**, **Custom OpenAI-compatible**) and BYOK cloud providers (**OpenAI**, **Google Gemini**, **Anthropic Claude**, **Groq**, **OpenRouter**).
- `app/security` enforces trust boundaries, risk classification, `ProtectedPathGuard`, `ProtectedAppGuard`, `PromptInjectionGuard`, redacted auditing (`CompositeAuditSink` -> SQLite), and Windows Credential Manager BYOK storage (`advapi32.dll`).

## Pop Brokered Execution Path (Phase 4)

1. In Phase 4, Pop supports **manually approved individual tool actions only** (autonomous multi-step execution arrives in Phase 5).
2. `app/automation/registry.py` (`ToolRegistry`) registers typed Windows tools: running/installed app discovery, authorized app launch (`shell=False`), active window & `pywinauto` UIA element reading, `PyAutoGUI` mouse/keyboard controls, Win32 clipboard read/write, and allowlisted file operations (`ControlledFileManager` + `send2trash` Recycle Bin).
3. `app/sensors/screen.py` (`ScreenCaptureService`) provides on-demand `mss` full-screen, active-window, and region capture with active indicators, vision capability detection, and explicit consent before any external upload.
4. `app/automation/executor.py` (`BrokeredToolExecutor`) enforces `AssistantMode.POP`, `EmergencyStopController`, `ExecutionLimits`, argument validation, `PermissionManager.authorize`, `dry_run` simulation, `PermissionManager.verify_before_execution`, action timeouts, and SQLite audit logging.

## Storage & Distribution

- `app/memory` (`LocalStorage`) manages per-user SQLite chat history, non-secret preferences, and redacted `audit_events` under `%LOCALAPPDATA%\Orbit\orbit.db` (outside Git).
- `website/` and `wrangler.jsonc` host the static landing page (Cloudflare Workers Static Assets).
