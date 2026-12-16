# Changelog

## 0.1.0 (unreleased)

- Initialized the project directory structure, Git configuration, virtual environment, and contributor rules (`AGENTS.md`).
- Implemented the Phase 1 fail-closed security and permission foundation (`app/core/`, `app/permissions/`, `app/security/`, `app/chat/`) and dormant entry point (`main.py`).
- Added architectural, threat model, permission, UI specification, dependency evaluation, and Cloudflare deployment documentation (`docs/`).
- Created the initial Orbit static website (`website/`) and Cloudflare Workers Static Assets configuration (`wrangler.jsonc`).
- Added isolated `unittest` coverage (`tests/`) for default denial, Chat isolation, revocation, cancellation, emergency stop, prompt-injection boundaries, redaction, and scaffold validation.
