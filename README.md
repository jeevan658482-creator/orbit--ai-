# Orbit

**Think with Orbit. Act with Pop.**

`orbit-ai` | Version `0.1.0` | Windows 10 & 11 (PC only)

Repository: <https://github.com/jeevan658482-creator/orbit--ai->

> **Phase 6 Status:** Microphone push-to-talk + speech recognition + native Windows offline TTS, permission-gated camera preview/capture, the universal `ApplicationConnector` framework (`Google Workspace` OAuth 2.0 PKCE, `Microsoft Office` OpenXML + Windows COM detection, `Web Browsers` detection/isolation, `Development Tools`, and manual `InstalledAppDiscoveryService`), and the 8-category **Integrations Dashboard** are now implemented alongside Phases 1–5. Teach Mode / plugins (Phase 7) and the Windows installer (Phase 9) remain planned.

## Implemented Capabilities (Phases 1–6)

- **Orbit Chat (`Alt + Space`)**: Floating Lemon AI-inspired chat with async streaming, Markdown/code rendering, SQLite conversation history, Stop/Regenerate/Copy/New/Clear, push-to-talk **Mic** input (with visible recording indicator, level meter, and async transcription once permitted), **Speak / Stop Voice** offline Windows TTS, and local-first + BYOK AI providers (LM Studio default at `http://127.0.0.1:1234/v1`, Ollama, Custom OpenAI-compatible, OpenAI, Gemini, Claude, Groq, OpenRouter). Zero computer-control privileges.
- **Pop Agent (`Alt + Shift + Space`)**:
  - Full reasoning & execution cycle: Objective Analysis -> Plan Generation (with optional review before execution) -> Permission Evaluation -> Tool Selection -> Brokered Execution -> Observation -> Result Verification -> Bounded Retry / Replanning -> Checkpoints -> SQLite Task History.
  - Three autonomy modes: **Manual**, **Assisted** (default), and **Autonomous** (within explicit app, directory, permission, action, retry, duration, AI-request, and token limits).
  - Voice task instructions, permission-gated Camera preview & single-image capture with visible activity indicator and vision capability validation.
  - **71 registered tools** (`BrokeredToolExecutor`): Windows apps/UIA, `PyAutoGUI` mouse/keyboard, clipboard, allowlisted files + Recycle Bin, on-demand `mss` screen capture, isolated `Playwright` browser sessions, and application connectors (`Google Workspace`, `Microsoft Office`, `Web Browsers`, `Development Tools`).
- **Integrations Dashboard (`Settings -> Integrations`)**: Live status monitoring, configuration, testing, enable/disable toggles, and disconnect controls across 8 categories: Google Workspace, Microsoft Office, Browsers, Development Tools, Microphone & Voice, Camera, Local AI Providers, and manual Installed Application Discovery.
- **Emergency Stop (`Ctrl + Alt + Esc`)**: Global kill switch halting tasks, closing browser/capture sessions, stopping microphone/camera/TTS streams, releasing held inputs, and requiring explicit user confirmation to reset.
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
- [Application Integrations](docs/INTEGRATIONS.md)
- [Google Workspace Setup](docs/GOOGLE_SETUP.md)
- [Voice & TTS Setup](docs/VOICE_SETUP.md)
- [Camera & Vision Setup](docs/CAMERA_SETUP.md)
