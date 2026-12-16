# Orbit Development Progress

Current version: `0.1.0` | Current milestone: **Phase 5 Complete (Pop Autonomous AI Agent & Task Execution Engine)**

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

## Known Limitations (Phase 5)
- **Sensors & OAuth Deferred**: Microphone, camera, and Google Workspace / Microsoft Office OAuth integrations remain unimplemented until **Phase 6**.
- **Teach Mode & Plugins Deferred**: Reusable workflows, Teach Mode, and isolated plugin workers are deferred to **Phase 7**.
- **Mocked Live Provider & Browser Tests**: In the sandboxed test environment, AI model planning/replanning, `Playwright` browser sessions, `Popen`, `send2trash`, and `PyAutoGUI` physical input calls were exercised with scripted/mocked adapters, while file operations (`tempfile.TemporaryDirectory()`), SQLite `task_runs`/`audit_events`, and `mss` region capture ran against real local OS/filesystem APIs.
- **Playwright Browser Binary**: `playwright` Python package (`1.66.0`) is installed without downloading extra Chromium binaries automatically; live browser sessions use installed Microsoft Edge (`msedge`) or Chrome channels when available.
