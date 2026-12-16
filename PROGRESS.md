# Orbit Development Progress

Current version: `0.1.0` | Current milestone: **Phase 7 Complete (Memory, Teach Mode, Workflows and Extensions)**

## Completed Phases

### Phase 1: Initialization, Architecture & Security Foundation
- Project layout, Git remote (`orbit--ai-`), `.gitignore`, `.venv`, and `AGENTS.md`.
- Core contracts, `CancellationToken`, `EmergencyStopController`, `TaskLifecycleManager`, fail-closed `PermissionManager`, guards, redacted `AuditLogger`, and static website (`website/`, `wrangler.jsonc`).

### Phase 2: Desktop UI and Global Shortcuts
- `PySide6>=6.12.0` floating desktop UI (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, 8-tab `SettingsWindow`), Light/Dark themes, single-instance lock, and Windows `RegisterHotKey` global shortcuts (`Alt+Space`, `Alt+Shift+Space`).

### Phase 3: AI Provider Integration & Functional Orbit Chat
- Modular local-first & BYOK AI providers (`LM Studio` default at `http://127.0.0.1:1234/v1`, `Ollama`, `Custom OpenAI`, `OpenAI`, `Gemini`, `Claude`, `Groq`, `OpenRouter`), Windows Credential Manager BYOK storage, SQLite chat history, and streaming Orbit Chat with Markdown/code rendering.

### Phase 4: Computer Control & Permission Security Foundation
- Centralized execution-layer permission enforcement (`BrokeredToolExecutor`, `ToolRegistry`), Windows UIA/`PyAutoGUI`/Win32 app, window, mouse, keyboard, and clipboard tools, allowlisted file management with Recycle Bin (`send2trash`), on-demand `mss` screen capture, `Ctrl+Alt+Esc` Emergency Stop, Pop inline Permission Card & Dry-Run mode, and functional Permission Dashboard + SQLite `audit_events`.

### Phase 5: Pop Autonomous AI Agent & Task Execution Engine
- **Modular Reasoning Cycle (`app/agent/`)**: `ObjectiveAnalyzer`, `DetailedModelCapabilities` / `detect_detailed_capabilities`, `AITaskPlanner`, `StructuredPlanParser`, `EnvironmentObserver`, `ToolSelector`, `PermissionEvaluator`, `ResultVerifier`, `ErrorRecoveryManager` (checkpoints + bounded retries/replanning), and `PopAgentEngine` with action, retry, duration, AI-request, and token limits.
- **Autonomy Modes**: `Manual`, `Assisted` (default), and `Autonomous` (bounded), all enforced through `PermissionManager` and `BrokeredToolExecutor`.
- **Isolated Browser Automation (`app/automation/browser.py`)**: 5 `Playwright` browser tools (`browser_open_url`, `browser_get_page_info`, `browser_click_element`, `browser_fill_input`, `browser_close`) using ephemeral incognito contexts with HTTP/HTTPS validation and webpage `UntrustedContent` tagging.
- **SQLite Task History (`app/memory/storage.py`)**: Persists task instructions, plans, statuses, approved/completed actions, errors, durations, and final results in `task_runs` (without screenshots).
- **Upgraded Pop UI**: Plan review (`Plan`), autonomy selector, model badge, live step list, progress bar, elapsed timer, pause/resume/stop, expandable activity log, persisted Task History deletion, and final task summary.

### Phase 6: Voice, Camera and Application Integrations
- **Sensors & Speech (`app/sensors/`)**: Permission-gated `MicrophoneService` (push-to-talk + RMS level indicator + WAV output), `SpeechRecognizerService` (local Whisper HTTP, optional local `faster-whisper` without auto-downloads, explicitly consented BYOK cloud STT), `TextToSpeechService` (offline Windows `QtTextToSpeech`), and `CameraService` (device detection, preview, single-frame capture, visible active indicator, vision verification, and immediate resource release).
- **Connectors & App Discovery (`app/integrations/`)**: Universal `ApplicationConnector` / `ConnectorRegistry` covering `GoogleWorkspaceConnector` (OAuth 2.0 PKCE for Drive, Docs, Sheets, Slides, Gmail, Calendar), `MicrosoftOfficeConnector` (`.docx`/`.xlsx`/`.pptx` generation/editing + Windows Office detection), `BrowserConnector` (Chrome/Edge/Brave/Firefox detection + ephemeral isolated operations + CAPTCHA/auth gate protection), `DevToolsConnector` (VS Code, Git, GitHub CLI, Windows Terminal, Python, Docker, WSL, LM Studio, Ollama), and manual `InstalledAppDiscoveryService`.
- **UI & Pop Wiring**: All connectors registered in `ToolRegistry` (`71` total tools); functional 8-category `IntegrationsDashboardWidget` in Settings; Push-to-Talk + TTS in Orbit Chat; Voice + Camera tabs/indicators in Pop Agent.

### Phase 7: Memory, Teach Mode, Workflows and Extensions
- **Personal Memory & Universal Search (`app/memory/`)**: SQLite `memories` across 10 categories, keyword + optional local HTTP embedding retrieval, duplicate hashing, secret rejection, disabled-by-default & Temporary Chat modes, cloud sharing opt-in guard, and scoped `UniversalSearchService` + `UniversalSearchDialog`.
- **Teach Mode, Workflows & Automations (`app/workflows/`)**: Deliberate `TeachModeService` (visible indicator, auto-pause on protected apps and password/OTP fields, semantic step preference), JSON `WorkflowEngine` (sequential/conditional steps, `${var}` substitution, retries, timeouts, dry-run, pause/cancel, AI drafts, untrusted import gate), and `AutomationSchedulerService` (once/daily/weekly/monthly/interval schedules + loop/cooldown-protected triggers).
- **Plugins, MCP & Pop Profiles (`app/plugins/`, `app/integrations/mcp_client.py`, `app/agent/profiles.py`)**: Manifest-based lazy `PluginManager` with isolated subprocess workers, JSON-RPC 2.0 `MCPClientManager` with CredentialStore token storage and `TrustSource.PLUGIN_OUTPUT` tagging, 6 specialized Pop profiles, `76` registered tools in `ToolRegistry`, and functional Settings sub-tabs (**Memory**, **Workflows**, **Automations**, **Extensions**, **Search**).

## Known Limitations & Environment Notes (Phase 7)
- **Verification & Windows Installer Deferred**: Security audit hardening, performance profiling, and PyInstaller + Inno Setup packaging remain planned in **Phases 8–9**.
- **Embeddings & MCP Servers Tested Offline/Mocked**: Local embedding ranking and MCP `initialize` / `tools/list` / `resources/list` / `tools/call` were verified in automated tests using fake embedding vectors and `_MockMcpTransport`; live embedding servers or external MCP servers require user configuration.
- **Scheduler Runtime Scope**: Local scheduled tasks and event triggers execute via `AutomationSchedulerService` only while Orbit is running; Windows login startup remains unchecked by default and is never enabled silently.
- **Isolated Plugin Subprocesses**: Tested end-to-end on real Python subprocesses in `TemporaryDirectory` using `shell=False` and sanitized environment variables; downloaded external plugins still start disabled (`approved=False`) until reviewed.
