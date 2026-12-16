# Changelog

## 0.1.0 (unreleased)

### Phase 4 — Computer Control & Permission Security Foundation
- Added `mss>=10.2.0`, `PyAutoGUI>=0.9.54`, `pywinauto>=0.6.9`, `pywin32>=312`, and `send2trash>=2.2.0` to `requirements.txt` and `pyproject.toml`.
- Added `Capability.EXTERNAL_INTEGRATIONS`, `ProtectedAppGuard`, canonical `ProtectedPathGuard.validate_allowed_path`, session grant expiration (`session_ttl_seconds`), `disable_all_capabilities()`, and SQLite-backed `audit_events` (`SqliteAuditSink` + `CompositeAuditSink`).
- Implemented centralized `ToolRegistry` (`app/automation/registry.py`) and `BrokeredToolExecutor` (`app/automation/executor.py`) enforcing permissions, boundaries, execution limits, and timeouts inside the execution layer.
- Implemented Windows app/window discovery, authorized app launching (`shell=False`), and `pywinauto` UI Automation element reading (`app/automation/apps_and_windows.py`), bounded `PyAutoGUI` mouse/keyboard controls + input release (`app/automation/input_control.py`), Win32 clipboard access (`app/automation/clipboard.py`), and allowlisted file management with Recycle Bin deletion (`app/automation/files.py`).
- Implemented on-demand `mss` full-screen, active-window, and region capture with vision capability checks and explicit external-upload authorization (`app/sensors/screen.py`).
- Updated default Emergency Stop shortcut to `Ctrl+Alt+Esc` and connected cleanup hooks for input release, capture session stop, and pending UI prompt cancellation.
- Upgraded `PopAgentWindow` with manual tool preview/runner, inline Permission Card (`Allow Once` / `Allow for Session` / `Deny`), Dry-Run mode, Screen Access indicator, and Screenshot Preview; upgraded `SettingsWindow` with functional Permission Dashboard (capabilities, authorized apps, allowed directories, protected folders, recent actions, clear history, disable all).
- Added comprehensive Phase 4 security, automation, file, screen, emergency stop, and UI tests (`tests/test_phase4_automation_and_security.py`).

### Phase 3 — AI Provider Integration & Functional Orbit Chat
- Implemented modular AI provider adapters (`app/models/`), Windows Credential Manager BYOK storage (`app/security/credentials.py`), SQLite chat history (`app/memory/storage.py`), async streaming Orbit Chat with Markdown/code rendering, AI Provider Settings, and Pop planning foundations (`app/agent/contracts.py`).

### Phase 2 — Desktop UI and Global Shortcuts
- Added `PySide6>=6.12.0` floating desktop UI (`app/ui/`), Light/Dark themes, single-instance lock, tray, floating dot, Settings window, and conflict-checked global shortcuts (`Alt+Space`, `Alt+Shift+Space`).

### Phase 1 — Initialization & Security Foundation
- Initialized project structure, contributor rules (`AGENTS.md`), documentation (`docs/`), fail-closed security/permission core (`app/core/`, `app/permissions/`, `app/security/`), static website (`website/`), and `wrangler.jsonc`.
