# Orbit 0.1.0 Windows x64 test builds

Internal testing only. No public release, website activation or paid signing. See [outstanding checks](RELEASE_CHECKLIST.md).

## Local validation on 2026-12-16

The initial 72-test sandbox run reported a live BitBlt access failure and a Credential Manager error. The capture fixture now supplies synthetic pixels while retaining the broker and vision assertions. The next run had one vault error (1312). Two Windows user-session runs passed all 72 tests with zero failures, errors or skips. The final run took 52.614 seconds. External providers and device control were not exercised live.

PyInstaller 6.22.3 with Python 3.14.10 and Inno Setup 7.1.1 produced an unsigned 9,052,062-byte launcher, 292,496,288-byte application directory, 106,220,605-byte installer and 123,409,804-byte portable ZIP. See dist/SHA256SUMS.txt for this build. ZIP integrity and static bundle checks passed after removing accidental dependency source files from license collection. The checks include unpacked Python module key patterns. This is a limited scan.

The local PowerShell policy restricted script execution. Script syntax parsed successfully and the underlying commands ran directly. Manual GitHub Actions has not run.

A silent current-user install into a temporary Orbit build folder created Start Menu and desktop links pointing to the installed executable. Startup stayed off. The installed UI showed Chat, onboarding, the floating dot, Pop and Settings, then exited with code zero via WM_QUIT. Same-version reinstall, status command and silent uninstall succeeded. Test shortcuts were removed. The synthetic database under redirected LocalAppData survived with integrity_check OK. This does not exercise the real profile deletion prompt.

One installed run measured 5.149 seconds to the welcome window, 177,135,616 bytes working set and 1.56% of one logical core over five idle seconds. Posted Windows hotkey messages reopened Chat in 29 ms and opened Pop in 44 ms. These are single observations with polling latency. Physical key presses and the tray menu still need manual verification.

A separate packaged accessibility check confirmed EMERGENCY STOPPED and Reset Stop after the synthetic stop message. The first probe assumed a fixed window size and failed under DPI scaling. The process-scoped retry passed.

## Historical Phase 8 record

### Phase 8 checks

- Full Windows suite: `.venv\Scripts\python.exe -m unittest discover -s tests -v`
- Safe CLI smoke checks: `.venv\Scripts\python.exe main.py --status` and `--json`
- Credential Manager round-trip used a generated synthetic test credential and passed; the test removes its entry afterward.
- Automated checks cover default-deny policies, Chat isolation, explicit approval, revocation, Emergency Stop, injection-shaped nested arguments, MCP schema validation, UI shutdown, and SQLite settings.
- Website source reflects Phase 8 and still shows the installer as unavailable.
- `wrangler.jsonc` and the existing Cloudflare deployment configuration were not changed; no deployment was initiated.
