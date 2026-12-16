# Changelog

## 0.1.0 (unreleased)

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
