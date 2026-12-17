# Orbit Development Progress

Current version 0.1.0 | Phase 10 preview. Public beta on hold. See [current results](docs/RELEASE_READINESS.md).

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

### Phase 8: UI Refinement, Security and Optimization
- **Lemon AI-inspired interfaces**: Refined spacing, compact Chat dimensions, Ctrl+K Universal Search, screen-edge clamping for floating windows/dot, hover/status feedback and an Emergency Stop item on the dot menu; Settings theme colors now apply to the dot, which reflects Pop activity and returns to idle only after explicit Emergency Stop reset.
- **Security hardening**: Recursive checks reject nested policy overrides, untrusted objects, and command shell operators; MCP stdio requires `SHELL_COMMAND`, remote MCP requires `NETWORK_REQUEST`, and unbrokered connection management fails closed. MCP and plugin tool calls have no public direct-execution route, are registered in the broker, and validate declared names/required/allowed arguments (including empty schemas). Universal Search escapes Google Drive query literals.
- **Central policy and stop verification**: Full tests cover default-deny policies, Chat isolation, explicit trusted approval, revocation, cancellation, Emergency Stop, and brokered MCP denial/approval. Sensor/device services remain idle until explicitly activated; shutdown stops services and optimizes storage.
- **SQLite/performance baseline**: WAL mode, `synchronous=NORMAL`, in-memory temp tables, a bounded 4 MiB cache, and passive checkpoint/`PRAGMA optimize` on shutdown. Five local post-import context-start samples had a 0.0249 s mean (the first was 0.0625 s; later samples were 0.0142–0.0178 s); additional working set peaked at 1.035 MiB and new Python allocations averaged 62,798 bytes. Imports were already loaded; process CPU samples were quantized at roughly 15.6 ms, so this is not a steady-state CPU profile.
- **Verification**: Full Windows test suite passed: 72 tests, 0 failures, 0 skips. Windows Credential Manager round-trip passed with a generated synthetic secret. CLI `--status` and `--json` smoke checks passed; no physical sensor, external service, install/upgrade, or installer test was run.

## Historical limitations at the end of Phase 8
- **Installer not ready**: No PyInstaller/Inno Setup package, install/upgrade/uninstall validation, signing, or release checksum has been produced. Those belong to Phase 9; public distribution belongs to Phase 10.
- **Deployment unchanged**: Website source is updated, but no Cloudflare settings, deployment configuration, or live deployment were changed. The existing Workers Static Assets configuration remains in place.
- **External integrations**: MCP, embeddings, cloud AI, Google Workspace, and other external services remain user-configured and were not contacted during these checks; Phase 8 tests use synthetic/fake transports.
- **Performance scope**: The recorded timing/allocation values describe this Windows development environment and context creation after imports, not steady-state CPU, complete process memory, or representative end-user workloads.
- **Safety scope**: Hardware activation, remote account actions, and destructive real-user workflows were not smoke-tested; tests use synthetic data and fake adapters.
- **Embeddings & MCP Servers Tested Offline/Mocked**: Local embedding ranking and MCP `initialize` / `tools/list` / `resources/list` / `tools/call` were verified in automated tests using fake embedding vectors and `_MockMcpTransport`; live embedding servers or external MCP servers require user configuration.
- **Scheduler Runtime Scope**: Local scheduled tasks and event triggers execute via `AutomationSchedulerService` only while Orbit is running; Windows login startup remains unchecked by default and is never enabled silently.
- **Isolated Plugin Subprocesses**: Tested end-to-end on real Python subprocesses in `TemporaryDirectory` using `shell=False` and sanitized environment variables; downloaded external plugins still start disabled (`approved=False`) until reviewed.

## Phase 10 — beta preparation

Rebuilt and tested unsigned x64 packages. The local Windows suite passed 74 tests. A synthetic question received a real LM Studio reply in Chat. Native tray actions ran programmatically. The website uses real app screenshots and keeps public downloads closed. Clean machines, physical shortcuts, version migration, interactive data removal and native redistribution review remain outstanding.

## Final beta validation, 2026-12-17

Resolved software, LGPL, sensor-gating, plugin-gating, and SQLite privacy release gates: excluded FFmpeg DLLs (`ffmpegmediaplugin.dll` + 5 FFmpeg DLLs) and bundled exact Qt/PySide6 `6.12.1` LGPLv3 notices/replacement details; disabled unverified physical microphone/camera enumeration/capture and external Python worker plugins fail-closed in packaged `Orbit.exe`; enabled SQLite `PRAGMA secure_delete = ON`, WAL truncation on close, and Windows user-only ACL protection on `%LOCALAPPDATA%\Orbit`. Rebuilt `Orbit.exe`, `Orbit-Setup.exe` (`95,981,526` bytes), and `Orbit-Portable.zip` (`111,366,757` bytes), verified same-version upgrade and regression suite (`75/75`). Public beta downloads remain closed (`Coming Soon`) pending clean-machine Windows 10/11 VMs without Python, different-version upgrade/interactive uninstall, live authorized cloud accounts, and publisher signing/verification. See [results](docs/RELEASE_READINESS.md).
