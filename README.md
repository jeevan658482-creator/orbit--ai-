# Orbit

**Think with Orbit. Act with Pop.**

`orbit-ai` | Version `0.1.0` | Windows 10 & 11 (PC only)

Repository: <https://github.com/jeevan658482-creator/orbit--ai->

> **Phase 8 Status:** Phases 1–7 remain implemented. Phase 8 adds Lemon AI-inspired UI refinements, MCP argument and broker hardening, recursive injection checks, SQLite tuning, and expanded security/performance/UI verification. The Windows installer and public release remain planned for Phases 9–10.

## Implemented Capabilities (Phases 1–8)

- **Orbit Chat (`Alt + Space`)**: Floating Lemon AI-inspired chat with async streaming, Markdown/code rendering, SQLite conversation history, **Temporary Chat** (`Temp`), Stop/Regenerate/Copy/New/Clear, **Universal Search**, push-to-talk **Mic** input + **Speak / Stop Voice** offline Windows TTS, relevant **Personal Memory** context retrieval (respecting cloud sharing guard), and local-first + BYOK AI providers (LM Studio default at `http://127.0.0.1:1234/v1`, Ollama, Custom OpenAI-compatible, OpenAI, Gemini, Claude, Groq, OpenRouter). Zero computer-control privileges.
- **Pop Agent (`Alt + Shift + Space`)**:
  - Full reasoning & execution cycle with **6 specialized Pop profiles** (`General`, `Coding`, `Research`, `Productivity`, `File Management`, `Study`), **Manual** / **Assisted** (default) / **Autonomous** modes, checkpoints, and SQLite Task History.
  - **Teach Mode & Workflows**: Deliberate recording with visible red indicator, automatic pause/exclusion on protected apps and password/OTP fields, semantic action preference, editable step review, JSON workflows with conditions/variables/retries/dry-run, and local scheduled tasks + loop-guarded event triggers.
  - Voice task instructions, permission-gated Camera preview & single-image capture with visible activity indicator, and **76 registered tools** (`BrokeredToolExecutor`): Windows apps/UIA, `PyAutoGUI` mouse/keyboard, clipboard, allowlisted files + Recycle Bin, `mss` capture, isolated `Playwright` browsers, application connectors, and approved plugins/MCP tools.
- **Settings Dashboard (`Settings -> Permissions`, `Integrations`, `Memory`)**: Permission policies (all 19 default `denied`), 8-category Integrations Dashboard, and functional **Memory**, **Workflows**, **Automations**, **Extensions** (Plugins + MCP), and **Search** panels.
- **Phase 8 verification**: Recursive argument-boundary checks, brokered MCP tools, per-server schema validation, explicit stdio shell capability requirements, SQLite WAL/cache tuning, floating UI/dot refinement, and emergency-stop regression tests.

> **Release status:** Source and automated checks are available, but there is no tested installer or published release yet. Do not treat this repository state as installer-ready.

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
- [Release Readiness](docs/RELEASE_READINESS.md)
- [Project Roadmap](PROJECT_PLAN.md)
- [Architecture Overview](ARCHITECTURE.md)
- [Security Requirements](SECURITY.md)
- [Contributor & Agent Instructions](AGENTS.md)
- [Threat Model](docs/THREAT_MODEL.md)
- [Permission & Safety Specification](docs/PERMISSIONS.md)
- [UI & Interaction Design](docs/UI_AND_INTERACTION.md)
- [Cloudflare Website Deployment](docs/CLOUDFLARE_DEPLOYMENT.md)
- [Dependency Evaluation](docs/DEPENDENCIES.md)
- [Application Integrations](docs/INTEGRATIONS.md)
- [Google Workspace Setup](docs/GOOGLE_SETUP.md)
- [Voice & TTS Setup](docs/VOICE_SETUP.md)
- [Camera & Vision Setup](docs/CAMERA_SETUP.md)
- [Personal Memory & Universal Search](docs/MEMORY.md)
- [Pop Teach Mode](docs/TEACH_MODE.md)
- [Reusable Workflows](docs/WORKFLOWS.md)
- [Scheduled Tasks & Event Triggers](docs/AUTOMATIONS.md)
- [Orbit Plugins & Extensions](docs/PLUGINS.md)
- [MCP Client Setup](docs/MCP_SETUP.md)
