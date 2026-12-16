# Orbit architecture

Current implementation status for Windows 10 and 11 (Phases 1–8 implemented; Phases 9–10 planned).

## Boundaries

- `main.py` composes services via `create_application_context()` and launches the single-instance PySide6 desktop shell (`--status` and `--json` run without GUI).
- `app/core` owns task contracts, `CancellationToken`, `TaskLifecycleManager`, `EmergencyStopController`, `SingleInstanceGuard`, and `OrbitContext`.
- `app/ui` presents Lemon AI-inspired PySide6 windows (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, `SettingsWindow`, `IntegrationsDashboardWidget`, `Phase7DashboardWidget`, `UniversalSearchDialog`, `TrustedPermissionDialog`) on the UI thread, delegating AI streaming, provider probes, speech transcription, manual tools, and `PopAgentEngine` execution to background `QThread` workers (`ChatStreamWorker`, `ProviderProbeWorker`, `SpeechTranscribeWorker`, `ToolExecutionWorker`, `AgentTaskWorker`).
- `app/hotkeys` registers customizable global shortcuts (`Alt+Space` Chat, `Alt+Shift+Space` Pop, `Ctrl+Alt+Esc` Emergency Stop) with Windows and internal conflict detection.
- `app/settings` persists non-secret preferences, allowlists, and protected folder lists under `%LOCALAPPDATA%\Orbit\settings.json`.

## Chat Isolation & AI Providers

- `app/chat` (`ChatService`, `RegistryChatProvider`) has no tool executor, sensor handles, or authority to invoke Pop. Model replies are tagged `UntrustedContent(TrustSource.MODEL_OUTPUT)` and HTML-escaped before Markdown rendering.
- `app/models` normalizes model discovery, timeouts, cancellation, offline mode, and SSE/NDJSON streaming for local providers (**LM Studio** default at `http://127.0.0.1:1234/v1`, **Ollama**, **Custom OpenAI-compatible**) and BYOK cloud providers (**OpenAI**, **Google Gemini**, **Anthropic Claude**, **Groq**, **OpenRouter**).
- `app/security` enforces trust boundaries, risk classification, `ProtectedPathGuard`, `ProtectedAppGuard`, `PromptInjectionGuard`, redacted auditing (`CompositeAuditSink` -> SQLite), and Windows Credential Manager BYOK storage (`advapi32.dll`).

## Pop Autonomous Execution Engine (Phase 5)

1. `app/agent/understanding.py` (`ObjectiveAnalyzer`) normalizes user instructions, flags sensitive intents, and rejects policy-override attempts.
2. `app/agent/capabilities.py` (`detect_detailed_capabilities`) reports model support for text reasoning, structured output, native tool calling, vision, and streaming.
3. `app/agent/planner.py` (`AITaskPlanner`) & `app/agent/parser.py` (`StructuredPlanParser`) generate and validate structured `TaskPlan` steps against `ToolRegistry`, rejecting arbitrary code or shell syntax.
4. `app/agent/observation.py` (`EnvironmentObserver`) prefers structured Windows UI Automation (`pywinauto`), active window metadata, and isolated `Playwright` browser snapshots (`app/automation/browser.py`) over screenshots.
5. `app/agent/selector.py` (`ToolSelector`), `app/agent/evaluator.py` (`PermissionEvaluator` enforcing Manual / Assisted [default] / Autonomous modes), and `app/automation/executor.py` (`BrokeredToolExecutor`) gate every action through `PermissionManager`.
6. `app/agent/verifier.py` (`ResultVerifier`) & `app/agent/recovery.py` (`ErrorRecoveryManager`) verify outcomes, save `TaskCheckpoint`s, perform bounded retries/replanning, and enforce `AgentExecutionLimits` (max actions, retries, duration, AI requests, and tokens).

## Voice, Camera & Application Integrations (Phase 6)

- `app/sensors` adds permission-gated `MicrophoneService` (QtMultimedia PCM16 push-to-talk with live RMS indicators), `SpeechRecognizerService` (local Whisper HTTP, optional local `faster-whisper`, or explicitly consented BYOK cloud STT), `TextToSpeechService` (offline `QtTextToSpeech` SAPI synthesis), and `CameraService` (QtMultimedia single-frame capture, visible active badge, vision checks, explicit external consent, and resource release).
- `app/integrations` implements `ApplicationConnector` & `ConnectorRegistry` across `GoogleWorkspaceConnector` (Drive, Docs, Sheets, Slides, Gmail, Calendar over OAuth 2.0 PKCE + Credential Manager tokens), `MicrosoftOfficeConnector` (Word `.docx`, Excel `.xlsx`, PowerPoint `.pptx` via `python-docx`, `openpyxl`, `python-pptx` + Windows COM detection), `BrowserConnector` (Chrome, Edge, Brave, Firefox detection + ephemeral isolated sessions), `DevToolsConnector` (VS Code, Git, GitHub CLI, Windows Terminal, Python, Docker, WSL, LM Studio, Ollama), manual `InstalledAppDiscoveryService`, and `MCPClientManager` (JSON-RPC 2.0 over HTTP/stdio). Discovered MCP actions register dynamically in `ToolRegistry` and execute through `BrokeredToolExecutor`; stdio tools require the shell capability in addition to integration permission.

## Personal Memory, Search, Teach Mode, Workflows & Extensions (Phase 7)

- `app/memory` adds `PersonalMemoryService` (10 memory categories, short/long-term scopes, duplicate hashing, keyword + optional local HTTP embedding ranking, cloud-sharing block by default) and `UniversalSearchService` (scoped strictly to user-authorized folders, conversations, task history, workflows, apps, and connected Drive/Gmail).
- `app/workflows` implements `TeachModeService` (visible indicator, auto-pause/exclude on protected apps and password/OTP fields, semantic step preference), `WorkflowEngine` (JSON schemas with conditions, `${var}` substitution, retries, timeouts, dry-run, pause/cancel, AI draft generation, untrusted import gate), and `AutomationSchedulerService` (local once/daily/weekly/monthly/interval schedules + loop/cooldown-protected event triggers).
- `app/plugins` implements lazy manifest-based `PluginManager` with Orbit version compatibility checks, permission reviews, isolated subprocess workers (`shell=False`, stripped env), and `UntrustedContent(TrustSource.PLUGIN_OUTPUT)` tagging. Discovered plugin tools execute through `BrokeredToolExecutor`; `app/agent/profiles.py` provides 6 specialized Pop profiles on the single shared `PopAgentEngine`.

## Storage & Distribution

- `app/memory` (`LocalStorage`) manages per-user SQLite chat conversations, non-secret preferences, redacted `audit_events`, and `task_runs` history (without screenshots) under `%LOCALAPPDATA%\Orbit\orbit.db`.
- Phase 8 configures SQLite WAL, `synchronous=NORMAL`, in-memory temp storage, a bounded 4 MiB page cache, and a passive WAL checkpoint/`PRAGMA optimize` on shutdown. This is a local baseline, not a substitute for end-user hardware profiling.
- `website/` and `wrangler.jsonc` host the static landing page (Cloudflare Workers Static Assets).

## Phase 9 Windows packaging

The executable loads Qt, SQLite, Playwright drivers, embedded Python themes and libraries from the sibling _internal tree. The spec generates the icon and PE metadata from project inputs. The installer writes program files under LocalAppData/Programs/Orbit and optional per-user shortcuts. The tray startup shortcut passes --mode tray. Settings and SQLite remain outside that tree across upgrades. Chats, memory, workflows, audit and tasks occupy separate logical tables in orbit.db. SQLite temporary storage uses memory and runtime scratch files use the Windows user temp directory. API keys use Windows Credential Manager. The frozen process cannot serve as an arbitrary Python worker.

## Phase 10 distribution boundaries

Provider and speech requests use an opener that rejects redirects. Loopback bypasses system proxies. Configured endpoints require HTTPS outside loopback and exclude URL credentials, query and fragment. Offline Mode remains an AI provider control.

The existing orbit--ai Worker serves website/ only. Screenshots come from a disposable Windows profile, with an unsent Pop task and a local model reply. No model traffic goes through the website. The public repository workflow tests and builds without uploading candidate binaries. Activation requires independent asset verification.
