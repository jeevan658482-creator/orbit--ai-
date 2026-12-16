# Orbit

**Think with Orbit. Act with Pop.**

`orbit-ai` | Version `0.1.0` | Windows 10 & 11 (PC only)

Repository: <https://github.com/jeevan658482-creator/orbit--ai->

> **Phase 1 Status:** Initialization scaffold, security & permission foundation, architecture documentation, and initial static website. There is no desktop GUI runtime, AI model connection, computer control, or downloadable installer yet.

## Overview

- **Orbit Chat** (`Alt + Space`, planned): Floating conversational AI assistant with zero autonomous computer-control privileges.
- **Pop Agent** (`Alt + Shift + Space`, planned): Permission-controlled autonomous task assistant for authorized Windows workflows.

## Quick Start (Phase 1)

Use the project virtual environment:

```powershell
.venv\Scripts\python.exe main.py
.venv\Scripts\python.exe main.py --json
```

Run the Phase 1 security and scaffold test suite:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests
```

Preview the static website locally:

```powershell
.venv\Scripts\python.exe -m http.server 8080 --directory website
```

To recreate `.venv` if needed:

```powershell
python -m venv .venv
```

## Documentation

- [Project Roadmap](PROJECT_PLAN.md)
- [Architecture Overview](ARCHITECTURE.md)
- [Security Requirements](SECURITY.md)
- [Contributor & Agent Instructions](AGENTS.md)
- [Threat Model](docs/THREAT_MODEL.md)
- [Permission & Safety Specification](docs/PERMISSIONS.md)
- [UI & Interaction Design](docs/UI_AND_INTERACTION.md)
- [Cloudflare Website Deployment](docs/CLOUDFLARE_DEPLOYMENT.md)
- [Dependency Evaluation](docs/DEPENDENCIES.md)
