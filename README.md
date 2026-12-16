# Orbit

**Think with Orbit. Act with Pop.**

`orbit-ai` | Version `0.1.0` | Windows 10 & 11 (PC only)

Repository: <https://github.com/jeevan658482-creator/orbit--ai->

> **Phase 3 Status:** Modular local-first & BYOK cloud AI providers, Windows Credential Manager API key storage, streaming Orbit Chat with Markdown rendering and SQLite conversation history, and Pop Agent planning foundations are implemented. Autonomous computer control (Phases 4–5), sensors/integrations (Phase 6), and Windows installer (Phase 9) are not enabled yet.

## Supported AI Providers

- **Local (Local-First Default)**: LM Studio (`http://127.0.0.1:1234/v1` default), Ollama (`http://127.0.0.1:11434`), Custom OpenAI-Compatible endpoints.
- **Cloud (Opt-In BYOK via Windows Credential Manager)**: OpenAI, Google Gemini, Anthropic Claude, Groq, OpenRouter.
- **Offline Mode**: Blocks non-local cloud requests while allowing localhost providers.

## Quick Start

Launch the Orbit desktop shell (single instance, starts Orbit Chat + tray + floating dot + global shortcuts):

```powershell
.venv\Scripts\python.exe main.py
```

Launch directly into a specific surface (`chat`, `pop`, `settings`, or `tray`):

```powershell
.venv\Scripts\python.exe main.py --mode pop
.venv\Scripts\python.exe main.py --mode settings
.venv\Scripts\python.exe main.py --mode tray
```

Print status summary without launching UI:

```powershell
.venv\Scripts\python.exe main.py --status
.venv\Scripts\python.exe main.py --json
```

Run the test suite:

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
