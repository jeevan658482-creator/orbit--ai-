# Orbit roadmap

`0.1.0` tracks foundational milestones on Windows 10 and 11.

1. **[Complete — Phase 1]** Define permission contracts, threat model, redacted audit events, and cancellation. Verify default denial, Chat isolation, revocation, and emergency stop.
2. **[Complete — Phase 2]** Build Lemon AI-inspired floating PySide6 Orbit Chat, independent Pop Agent panel, optional floating dot, system tray, Settings window, single-instance lock, and customizable conflict-checked global shortcuts (`Alt+Space`, `Alt+Shift+Space`).
3. **[Complete — Phase 3]** Implement modular AI provider adapters (LM Studio default, Ollama, Custom OpenAI-compatible, OpenAI, Gemini, Claude, Groq, OpenRouter), Windows Credential Manager BYOK storage, offline mode, streaming Orbit Chat with Markdown/code rendering, SQLite conversation history, and Pop planning foundation contracts.
4. **[Complete — Phase 4]** Implement centralized execution-layer permission enforcement, `ToolRegistry`, `BrokeredToolExecutor`, Windows UIA/`PyAutoGUI` app/window/input/clipboard tools, allowlisted file management with Recycle Bin deletion, on-demand `mss` screen capture + vision boundary checks, `Ctrl+Alt+Esc` Emergency Stop, Pop inline Permission Card & Dry-Run mode, and functional Permission Dashboard + SQLite audit log.
5. **[Complete — Phase 5]** Implement Pop autonomous reasoning & execution engine (`ObjectiveAnalyzer`, `AITaskPlanner`, `StructuredPlanParser`, `EnvironmentObserver`, `ToolSelector`, `PermissionEvaluator`, `ResultVerifier`, `ErrorRecoveryManager`, `PopAgentEngine`), Manual/Assisted (default)/Autonomous modes, model capability detection, isolated `Playwright` browser automation, SQLite `task_runs` history, and upgraded Pop floating UI with plan review, progress, elapsed time, pause/resume/stop, and final summaries.
6. **[Planned — Phase 6]** Add individually approved microphone and camera sessions with visible indicators, plus Google Workspace and Microsoft Office integrations with scoped OAuth.
7. **[Planned — Phase 7]** Add personal memory, Teach Mode, isolated plugins with versioned manifests, and reusable multi-step workflows.
8. **[Planned — Phases 8–10]** Performance optimization, security review, PyInstaller + Inno Setup Windows installer, GitHub Releases, and public launch.
