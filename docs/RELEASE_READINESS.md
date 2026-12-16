# Orbit Phase 8 Release Readiness

**Current state:** Phase 8 implementation and local verification complete. Orbit `0.1.0` is not installer-ready and has not been publicly released. Phases 9–10 remain out of scope.

## Verified in this workspace

- Full Windows suite: `.venv\Scripts\python.exe -m unittest discover -s tests -v`
- Safe CLI smoke checks: `.venv\Scripts\python.exe main.py --status` and `--json`
- Credential Manager round-trip used a generated synthetic test credential and passed; the test removes its entry afterward.
- Automated checks cover default-deny policies, Chat isolation, explicit approval, revocation, Emergency Stop, injection-shaped nested arguments, MCP schema validation, UI shutdown, and SQLite settings.
- Website source reflects Phase 8 and still shows the installer as unavailable.
- `wrangler.jsonc` and the existing Cloudflare deployment configuration were not changed; no deployment was initiated.

## Required before distribution

- [ ] Phase 9: create a least-privilege Windows installer; verify standard-user install, launch, upgrade, uninstall, data retention, and clean removal.
- [ ] Test install and startup on supported clean Windows 10 and Windows 11 machines, including high-DPI and multi-monitor UI behavior.
- [ ] Audit packaged dependencies, executable contents, file/registry writes, network behavior, and privilege requests.
- [ ] Re-run security and hardware-sensor tests against the packaged build using isolated synthetic accounts/devices.
- [ ] Define signing, checksum generation, release provenance, rollback, and incident-response processes.
- [ ] Phase 10: obtain release approval, publish a GitHub Release, and update the live website through the existing deployment path.

## Limits of Phase 8 evidence

- The full suite uses synthetic data and mocked/fake external transports; it does not certify third-party services or account actions.
- No physical microphone/camera, destructive user workflow, installer, upgrade/uninstall, signing, or live Cloudflare deployment was tested.
- Startup timing, working-set delta, and Python allocation figures in [PROGRESS.md](../PROGRESS.md) are local context-creation measurements after imports, not total-process RAM or representative steady-state CPU profiling. The process CPU timer resolution was too coarse for meaningful comparisons.
