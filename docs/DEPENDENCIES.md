# Orbit Dependency Evaluation Plan

Per `PROJECT_PLAN.md` and `README.md`, **Phase 1 has zero third-party runtime dependencies** (`requirements.txt` and `pyproject.toml` remain clean until each phase's compatibility and security review).

Planned candidates for upcoming phases (to be verified for Windows 11 / Python compatibility, licensing, maintenance, and security before installation):

| Phase | Capability | Candidate Package | License | Notes |
| --- | --- | --- | --- | --- |
| Phase 2 | Desktop UI | `PySide6` | LGPLv3 | Native Qt6 bindings for Windows 10/11; check Python 3.14 wheel availability before pinning. |
| Phase 3 | AI HTTP Clients | `httpx` | BSD-3-Clause | Async/sync HTTP for LM Studio, Ollama, and opt-in BYOK cloud APIs. |
| Phase 4 | Screen Capture | `mss` | MIT | Fast multi-monitor capture without heavy runtime overhead. |
| Phase 4 | Input & UIA | `pyautogui`, `pywinauto` | BSD-3-Clause | Evaluate Windows UI Automation stability and DPI scaling on Windows 11. |
| Phase 4 | Browser Automation | `playwright` | Apache-2.0 | Isolated browser contexts; never read user profile credential stores. |
| Phase 4+ | Credential Storage | `keyring` (Windows Credential Manager) or native `ctypes` Advapi32 | MIT / Stdlib | Prefer Windows Credential Manager; evaluate `ctypes` vs `keyring`. |
| Phase 8 | Testing | `pytest` | MIT | Standard library `unittest` is used in Phase 1; `pytest` may be added when needed. |
