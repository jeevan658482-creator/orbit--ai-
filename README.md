# Orbit

**Think with Orbit. Act with Pop.**

`orbit-ai` | Version `0.1.0` | Windows 10 & 11 (PC only)

Repository: <https://github.com/jeevan658482-creator/orbit--ai->

> **Phase 5 Status:** Pop's modular autonomous reasoning & execution engine (`PopAgentEngine`), three autonomy modes (`Manual`, `Assisted` [default], `Autonomous`), model capability detection, isolated Playwright browser automation, step verification, bounded error recovery/checkpointing, and SQLite task history are implemented on top of Phases 1–4. Microphone, camera, official Google Workspace / Office OAuth integrations (Phase 6), Teach Mode / plugins (Phase 7), and the Windows installer (Phase 9) are not enabled yet.

## Implemented Capabilities (Phases 1–5)

- **Orbit Chat (`Alt + Space`)**: Floating Lemon AI-inspired chat with async streaming, Markdown/code rendering, SQLite conversation history, Stop/Regenerate/Copy/New/Clear, and local-first + BYOK AI providers (LM Studio default at `http://127.0.0.1:1234/v1`, Ollama, Custom OpenAI-compatible, OpenAI, Gemini, Claude, Groq, OpenRouter). Zero computer-control privileges.
- **Pop Agent (`Alt + Shift + Space`)**:
  - Full reasoning & execution cycle: Objective Analysis -> Plan Generation (with optional review before execution) -> Permission Evaluation -> Tool Selection -> Brokered Execution -> Observation -> Result Verification -> Bounded Retry / Replanning -> Checkpoints -> SQLite Task History.
  - Three autonomy modes: **Manual**, **Assisted** (default), and **Autonomous** (within explicit app, directory, permission, action, retry, duration, AI-request, and token limits).
  - **28 registered tools** (`BrokeredToolExecutor`): Windows apps/UIA, `PyAutoGUI` mouse/keyboard, clipboard, allowlisted files + Recycle Bin, on-demand `mss` screen capture, and isolated `Playwright` browser sessions.
- **Emergency Stop (`Ctrl + Alt + Esc`)**: Global kill switch halting tasks, closing browser/capture sessions, releasing held inputs, and requiring explicit user confirmation to reset.
- **Permission Dashboard (`Settings -> Permissions`)**: Configure all 19 capability policies (default `denied`), session TTL, authorized apps, allowed directories, protected folders, inspect/clear SQLite audit logs, and disable all agent capabilities.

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
