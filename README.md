# Orbit

**Think with Orbit. Act with Pop.**

`orbit-ai` | Version `0.1.0` | Windows 10 & 11 (PC only)

Repository: <https://github.com/jeevan658482-creator/orbit--ai->

> **Phase 4 Status:** Centralized permission manager, `BrokeredToolExecutor`, `ToolRegistry`, Windows UI Automation (`pywinauto`), `PyAutoGUI` mouse/keyboard controls, clipboard controls, allowlisted file management (with Recycle Bin), on-demand `mss` screen capture, `Ctrl+Alt+Esc` Emergency Stop, Pop manual tool approval UI + Dry-Run mode, and the functional Permission Dashboard are implemented. Autonomous multi-step task execution (Phase 5), microphone/camera/OAuth integrations (Phase 6), and Windows installer (Phase 9) are not enabled yet.

## Supported Features (Phases 1–4)

- **Orbit Chat (`Alt + Space`)**: Floating Lemon AI-inspired chat with async streaming, Markdown/code rendering, SQLite conversation history, Stop/Regenerate/Copy/New/Clear, and local-first + BYOK AI providers (LM Studio default at `http://127.0.0.1:1234/v1`, Ollama, Custom OpenAI-compatible, OpenAI, Gemini, Claude, Groq, OpenRouter). Zero computer-control privileges.
- **Pop Agent (`Alt + Shift + Space`)**: Manually approved individual computer-control actions via `BrokeredToolExecutor`, inline Permission Card (`Allow Once` / `Allow for Session` / `Deny`), Dry-Run mode, Screen Access indicator + screenshot preview, Pause/Resume/Stop, and Activity History.
- **Emergency Stop (`Ctrl + Alt + Esc`)**: Global customizable kill switch that halts tasks, cancels pending tools, stops screen capture, releases held mouse/keyboard inputs, and requires explicit user confirmation to reset.
- **Permission Dashboard (`Settings -> Permissions`)**: Configure capability levels (`Denied` by default), session expiration, authorized apps, allowed file directories, extra protected folders, inspect/clear SQLite audit logs, and disable all agent capabilities.

## Quick Start

```powershell
.venv\Scripts\python.exe main.py
```

Optional launch flags:
- `.venv\Scripts\python.exe main.py --mode pop`
- `.venv\Scripts\python.exe main.py --mode settings`
- `.venv\Scripts\python.exe main.py --mode tray`
- `.venv\Scripts\python.exe main.py --status` / `--json`

Run all unit & UI tests:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Preview the static website locally:

```powershell
.venv\Scripts\python.exe -m http.server 8080 --directory website
```

## Documentation

- [Progress & Known Limitations](PROGRESS.md)
- [Project Roadmap](PROJECT_PLAN.md)
- [Architecture Overview](ARCHITECTURE.md)
- [Security Requirements](SECURITY.md)
- [Contributor & Agent Instructions](AGENTS.md)
- [Threat Model](docs/THREAT_MODEL.md)
- [Permission & Safety Specification](docs/PERMISSIONS.md)
- [UI & Interaction Design](docs/UI_AND_INTERACTION.md)
- [Cloudflare Website Deployment](docs/CLOUDFLARE_DEPLOYMENT.md)
- [Dependency Evaluation](docs/DEPENDENCIES.md)
