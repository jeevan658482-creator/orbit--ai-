# Orbit Development Progress

Current version: `0.1.0` | Current milestone: **Phase 4 Complete (Computer Control & Permission Security Foundation)**

## Completed Phases

### Phase 1: Initialization, Architecture & Security Foundation
- Project layout, Git remote (`orbit--ai-`), `.gitignore`, `.venv`, and `AGENTS.md`.
- Core contracts, `CancellationToken`, `EmergencyStopController`, `TaskLifecycleManager`, fail-closed `PermissionManager`, guards, redacted `AuditLogger`, and static website (`website/`, `wrangler.jsonc`).

### Phase 2: Desktop UI and Global Shortcuts
- `PySide6>=6.12.0` floating desktop UI (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, 8-tab `SettingsWindow`), Light/Dark themes, single-instance lock, and Windows `RegisterHotKey` global shortcuts (`Alt+Space`, `Alt+Shift+Space`).

### Phase 3: AI Provider Integration & Functional Orbit Chat
- Modular local-first & BYOK AI providers (`LM Studio` default at `http://127.0.0.1:1234/v1`, `Ollama`, `Custom OpenAI`, `OpenAI`, `Gemini`, `Claude`, `Groq`, `OpenRouter`), Windows Credential Manager BYOK storage, SQLite chat history, streaming Orbit Chat with Markdown/code rendering, and Pop planning foundations.

### Phase 4: Computer Control & Permission Security Foundation
- **Centralized Permission Enforcement**: All 19 `Capability` categories default to `denied`, session grants enforce `session_ttl_seconds` expiration, Orbit Chat has zero execution privileges, and `BrokeredToolExecutor` enforces permissions inside the execution layer itself.
- **Computer Control & Windows UIA (`app/automation/`)**:
  - `apps_and_windows.py`: Native Win32 running app & foreground window detection, Start Menu installed app listing, authorized app launching (`shell=False`, `ProtectedAppGuard`), and `pywinauto` UIA window focus + accessible element reading.
  - `input_control.py`: Bounded `PyAutoGUI` mouse move/click/scroll, cancellable typing, allowlisted shortcuts, and emergency-stop modifier/mouse release.
  - `clipboard.py`: Win32 clipboard read/write tagged as `UntrustedContent`.
  - `files.py`: Allowlisted canonical directory operations (`list`, `search`, `read`, `create`, `edit`, `rename/move`, `delete_to_recycle_bin` via `send2trash`) with traversal and protected-folder blocking.
- **On-Demand Screen Understanding (`app/sensors/screen.py`)**: `mss` full-screen, active-window, and region capture with active session indicator, vision capability check, and explicit confirmation before any external cloud upload.
- **Emergency Stop (`Ctrl + Alt + Esc`)**: Halts tasks, cancels pending tools/dialogs, stops screen capture, releases held inputs, and requires explicit confirmation to reset.
- **Pop UI & Permission Dashboard**: Inline Permission Card (`Allow Once` / `Allow for Session` / `Deny`), Dry-Run mode, Screenshot Preview, manual single-tool runner, authorized apps & allowed/protected folders editors, SQLite audit log viewer, Clear Local Activity History, and Disable All Agent Capabilities.

## Known Limitations (Phase 4)
- **Manual Single-Action Mode Only**: Autonomous multi-step Pop planning/execution loop and Playwright browser automation are deferred to **Phase 5**.
- **Sensors & OAuth Deferred**: Microphone, camera, and Google Workspace / Microsoft Office OAuth integrations are deferred to **Phase 6**.
- **Live Provider Verification**: External AI APIs and live LM Studio were not reachable in the sandboxed environment; provider adapters were verified with deterministic HTTP mocks.
- **Sandbox Test Exceptions**: Live Windows Credential Manager writes (`CredWriteW`) fail with `WinError 5` inside the restricted sandbox and are skipped there while `ctypes` vault logic is verified with a fake `advapi32` test; real `Popen`, `send2trash`, and `PyAutoGUI` input calls are mocked in unit tests to avoid altering host desktop state.
