# Orbit Development Progress

Current version: `0.1.0` | Current milestone: **Phase 6 Complete (Voice, Camera and Application Integrations)**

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

## Known Limitations & Environment Notes (Phase 6)
- **Teach Mode & Plugins Deferred**: Reusable workflows, Teach Mode, and isolated plugin workers remain deferred to **Phase 7**.
- **Voice & Camera Hardware Verification**: Real hardware enumeration ran via `PySide6.QtMultimedia` (`2` audio inputs and `0` video inputs detected on this workstation) and `PySide6.QtTextToSpeech` (`3` offline Windows voices detected); audio capture, STT transcription, and camera frame capture in automated tests used synthetic backends and mocked HTTP servers where physical camera/cloud endpoints were absent.
- **Cloud OAuth & Remote APIs**: Google Workspace OAuth 2.0 PKCE flows and Drive/Docs/Gmail REST actions were verified against scripted mock HTTP transports (`InMemoryCredentialStore` inside sandbox; real Credential Manager writes are blocked in the sandbox by `WinError 5`); live Google Cloud Workspace credentials require user OAuth client setup per [docs/GOOGLE_SETUP.md](docs/GOOGLE_SETUP.md).
- **Local Office & Dev Tools**: Real local OpenXML generation/editing (`.docx`, `.xlsx`, `.pptx`) and `git init`/`git status` ran on disk inside isolated temporary directories; desktop Microsoft Office COM and Chrome/Edge/Brave/Firefox profile credentials are never accessed or required.
