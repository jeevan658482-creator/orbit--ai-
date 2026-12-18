# Changelog

## 0.1.0 (unreleased)


### Internal preview artifact record (2026-12-17)

Public downloads remain closed. These checksums identify the internal candidate only, not a published release.

- `Orbit-Setup.exe` (95,981,526 bytes): `9fe8ebffbfaeba97c49a9275c3f4a7ab04c16c15041fe1ecb423094db6f68df1`
- `Orbit-Portable.zip` (111,366,757 bytes): `d369490d92b16e349ccf37bdb0895556e725193543055fc83f6ae0685644359e`

### Release validation

- Disable unsupported microphone and camera controls in the packaged preview UI and explain why they are unavailable. Offline text-to-speech stays available.

- Resolved packaged release-blocker checks: excluded FFmpeg DLLs (`ffmpegmediaplugin.dll` + 5 FFmpeg DLLs) from Windows builds, added exact version-matched Qt/PySide6 `6.12.1` LGPLv3 source notices and replacement info in `ThirdParty.txt`, disabled unverified physical microphone/camera capture and external Python worker plugins fail-closed in packaged `Orbit.exe`, and hardened SQLite privacy (`PRAGMA secure_delete = ON`, `wal_checkpoint(TRUNCATE)` on close, protected Windows user-only ACL on `%LOCALAPPDATA%\Orbit`).
- Refined the Lemon AI-inspired floating UI: narrowed compact Chat (`560x186`) and Pop (`620x590`) windows, moved utility controls cleanly off cramped header bars, eliminated button label clipping (`History`, Pop controls), and styled high-contrast dark/light `OnboardingDialog` without overlapping Chat/Pop on launch.
- Added automated non-clipping, onboarding non-overlap, packaged sensor/plugin fail-closed, and SQLite privacy regression tests (75 total tests) and rebuilt/verified `Orbit-Setup.exe` (`95,981,526` bytes).
- Verified the existing unsigned build after interactive installation.
- Wait for Chat and Escape UI state in tests, guarantee shutdown on assertion failure and isolate clipboard writes.

### Phase 10 — beta preparation

- Reject provider redirects, URL credentials and remote cleartext endpoints. Loopback connections bypass proxy settings. Server error bodies are omitted from provider error messages.
- Removed unused Qt PDF and virtual keyboard components and mock speech plugin from Windows builds.
- Updated the preview website, installation and privacy guides, and added real Chat and Pop screenshots. No public binary release.

### Phase 9 - Windows testing

- Added a windowed one-directory build, per-user installer, startup opt-in, portable archive, checksums and manual Windows workflow.
- Added model setup guidance and included the previously ignored Windows credential module in source control scope.
- Blocked frozen plugin worker recursion and replaced live desktop capture in the permission test with synthetic RGB data.

### Phase 8 — UI Refinement, Security and Optimization
- Refined floating Chat and desktop dot sizing/spacing, theme colors, screen-edge clamping, hover/status indication, dot-menu Emergency Stop, and the `Ctrl+K` Universal Search shortcut.
- Hardened nested action argument validation against policy overrides, untrusted objects, and shell operators; escaped Google Drive search literals.
- Routed MCP and plugin tool execution only through Pop's brokered registry, enforced tool names and argument schemas (including empty schemas), and required `SHELL_COMMAND` for stdio and `NETWORK_REQUEST` for remote MCP servers. Connection-management calls fail closed without needed session grants.
- Tuned SQLite WAL/cache/temp storage and added shutdown query optimization/checkpointing.
- Added Phase 8 tests for nested injection cases, brokered MCP authorization/schema validation, UI behavior, emergency stop, and SQLite/startup allocation thresholds. Full suite passed on Windows (72 tests); Credential Manager used a synthetic round-trip.
- Updated website and release-readiness documentation. No installer was built and no Cloudflare deployment was initiated.

### Phase 7 — Memory, Teach Mode, Workflows and Extensions
- Implemented local-first SQLite Personal Memory & Context Retrieval (`app/memory/personal_memory.py`, `app/memory/storage.py`) across all 10 memory categories, short/long-term scopes, duplicate detection, secret refusal, Temporary Chat exclusion (`OrbitChatWindow.is_temporary`), keyword + optional local HTTP embedding ranking, and cloud-provider sharing guards.
- Implemented scoped Universal Search (`app/memory/universal_search.py`, `UniversalSearchDialog`) across user-selected `allowed_directories`, conversations, task history, workflows, installed apps, documents, source code, and connected Google Drive/Gmail without whole-disk indexing.
- Implemented Pop Teach Mode (`app/workflows/teach_mode.py`), Reusable JSON Workflow Engine (`app/workflows/models.py`, `app/workflows/engine.py`) with validation, conditions, variables, dry-run, pause/resume/cancel, AI draft generation, and untrusted import gating, plus Local Task Scheduler & loop/cooldown-protected Event Triggers (`app/workflows/scheduler.py`).
- Implemented Orbit Extensions (`app/plugins/manager.py`) with manifest compatibility/permission review and isolated subprocess workers, JSON-RPC 2.0 `MCPClientManager` (`app/integrations/mcp_client.py`), and 6 specialized Pop profiles (`app/agent/profiles.py`).
- Added functional Settings sub-tabs (**Memory**, **Workflows**, **Automations**, **Extensions**, **Search**) via `app/ui/phase7_panel.py`, wired Pop Profiles + Teach tab in `PopAgentWindow`, Search + Temp Chat + memory retrieval in `OrbitChatWindow`, and lightweight scheduler ticking in `OrbitDesktopApp`.
- Created `docs/MEMORY.md`, `docs/TEACH_MODE.md`, `docs/WORKFLOWS.md`, `docs/AUTOMATIONS.md`, `docs/PLUGINS.md`, `docs/MCP_SETUP.md`; updated project docs, `website/index.html`, and added `tests/test_phase7_memory_workflows_extensions.py`.

### Phase 6 — Voice, Camera and Application Integrations
- Added `python-docx>=1.2.0`, `openpyxl>=3.1.5`, `python-pptx>=1.0.2`, and `Pillow>=13.0.0` to `requirements.txt` and `pyproject.toml`.
- Implemented permission-controlled sensor & voice services (`app/sensors/`): `MicrophoneService` (`QtMultimedia` push-to-talk, RMS level meter, WAV encoding, Emergency Stop cleanup), `SpeechRecognizerService` (local Whisper HTTP, optional local `faster-whisper` without auto-downloading models, and explicitly consented BYOK cloud STT), `TextToSpeechService` (native offline `QtTextToSpeech` Windows voices), and `CameraService` (preview, single-frame capture, visible active indicator, vision checks, explicit external upload consent, and automatic hardware release).
- Implemented the universal connector architecture (`app/integrations/`): `GoogleWorkspaceConnector` (Drive, Docs, Sheets, Slides, Gmail, Calendar over OAuth 2.0 PKCE + Credential Manager tokens), `MicrosoftOfficeConnector` (`.docx`/`.xlsx`/`.pptx` creation/read/edit inside allowlists + Windows Office/COM detection), `BrowserConnector` (Chrome, Edge, Brave, Firefox detection, isolated ephemeral navigation/search/download/upload, CAPTCHA/auth gate blocking), `DevToolsConnector` (VS Code, Git, GitHub CLI, Windows Terminal, Python, Docker, WSL, LM Studio, Ollama), and manual `InstalledAppDiscoveryService`.
- Wired all connectors cleanly into `ToolRegistry` (`register_connector_tools`), `OrbitContext`, `OrbitSettings`, `OrbitChatWindow` (Mic + RMS bar + async STT + Speak/Stop Voice), `PopAgentWindow` (Voice task + Camera tab + visible indicators), and an 8-category `IntegrationsDashboardWidget` inside Settings.
- Created `docs/INTEGRATIONS.md`, `docs/GOOGLE_SETUP.md`, `docs/VOICE_SETUP.md`, `docs/CAMERA_SETUP.md`; updated project docs, `website/index.html`, and added `tests/test_phase6_voice_camera_integrations.py`.

### Phase 5 — Pop Autonomous AI Agent & Task Execution Engine
- Added `playwright>=1.66.0` to `requirements.txt` and `pyproject.toml` and implemented isolated ephemeral browser automation (`app/automation/browser.py`: `browser_open_url`, `browser_get_page_info`, `browser_click_element`, `browser_fill_input`, `browser_close`) with HTTP/HTTPS URL validation and zero access to user browser profiles or credentials.
- Implemented Pop's modular reasoning & execution engine (`app/agent/`): `ObjectiveAnalyzer`, `DetailedModelCapabilities` / `detect_detailed_capabilities`, `StructuredPlanParser`, `EnvironmentObserver`, `AITaskPlanner`, `ToolSelector`, `PermissionEvaluator`, `ResultVerifier`, `ErrorRecoveryManager` (checkpoints + bounded retries/replanning), and `PopAgentEngine` with configurable action, retry, duration, AI-request, and token limits.
- Implemented three autonomy modes (`Manual`, `Assisted` [default], `Autonomous`) enforced over `PermissionManager` and `BrokeredToolExecutor`.
- Added SQLite `task_runs` persistence (`app/memory/storage.py`) with inspect, delete, and clear controls (never stores screenshots or sensitive application content).
- Upgraded `PopAgentWindow` (`app/ui/pop_window.py`) and `AgentTaskWorker` (`app/ui/workers.py`) with plan review (`Plan`), autonomy selector, model badge, step progress bar, elapsed timer, pause/resume/stop, expandable activity history, SQLite task history controls, and final task summary.
- Updated `website/index.html` and project documentation (`README.md`, `AGENTS.md`, `ARCHITECTURE.md`, `SECURITY.md`, `PROJECT_PLAN.md`, `PROGRESS.md`).
- Added comprehensive Phase 5 tests (`tests/test_phase5_agent_engine.py`) covering all 12 core scenarios plus UI plan review/execution.

### Phase 4 — Computer Control & Permission Security Foundation
- Implemented `ToolRegistry`, `BrokeredToolExecutor`, `ProtectedAppGuard`, Windows UIA/`PyAutoGUI`/Win32 automation, allowlisted file management (`send2trash`), on-demand `mss` screen capture, `Ctrl+Alt+Esc` Emergency Stop, Pop inline Permission Card + Dry-Run mode, and functional Permission Dashboard.

### Phase 3 — AI Provider Integration & Functional Orbit Chat
- Implemented modular AI provider adapters (`app/models/`), Windows Credential Manager BYOK storage (`app/security/credentials.py`), SQLite chat history (`app/memory/storage.py`), async streaming Orbit Chat with Markdown/code rendering, AI Provider Settings, and Pop planning foundations.

### Phase 2 — Desktop UI and Global Shortcuts
- Added `PySide6>=6.12.0` floating desktop UI (`app/ui/`), Light/Dark themes, single-instance lock, tray, floating dot, Settings window, and conflict-checked global shortcuts (`Alt+Space`, `Alt+Shift+Space`).

### Phase 1 — Initialization & Security Foundation
- Initialized project structure, contributor rules (`AGENTS.md`), documentation (`docs/`), fail-closed security/permission core (`app/core/`, `app/permissions/`, `app/security/`), static website (`website/`), and `wrangler.jsonc`.
