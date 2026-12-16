# Instructions for Codex, Antigravity and other coding tools

Work only inside Orbit. Preserve user edits and inspect git status before changes.
Phases 1–7 are implemented; wait for an explicit feature request before implementing
Phase 8+ security/packaging tasks. Read ARCHITECTURE.md, SECURITY.md and PROJECT_PLAN.md.

Use the project virtual environment, typed Python interfaces and small modules.
Keep UI independent of adapters. Never give Chat control tools or bypass Pop policy.
Do not install dependencies, download models, alter system settings, publish or
contact external services without authorization. Never commit secrets or user data.

Use synthetic fixtures and fake adapters. Test denial, cancellation, revocation,
emergency stop and injection attempts before enabling a capability. Run
.venv\Scripts\python.exe -m unittest discover -s tests when tests exist.
Report checks and limitations. Update documentation and CHANGELOG.md when behavior changes.
