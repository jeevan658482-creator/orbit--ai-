# Orbit 0.1.0 Windows x64 test builds

Internal testing only. No public release, download activation or paid signing. See [outstanding checks](RELEASE_CHECKLIST.md).

## Phase 10 candidate on 2026-12-16

**Hold public binaries.** The site is a preview. The intended tag is v0.1.0-beta. Native component provenance and corresponding source delivery, clean Windows testing, interactive data removal, real keyboard verification and cross-version migration are open. See [dependencies](DEPENDENCIES.md).

- Full local suite passed 74/74 in 53.899 seconds with no errors, failures or skips. Status reported all 19 sensitive capabilities denied and Chat without computer control. Tests cover synthetic credential storage, cancellation, revocation, injection, permissions, workflows, plugins, MCP, sensor and redirect boundaries. These checks cannot prove the absence of all bypasses or monitoring.
- A disposable source UI session streamed a real answer from an existing LM Studio model over loopback. The tray was available and visible. Programmatic actions opened Pop and Chat, engaged stop and quit. No cloud keys or physical sensors were used.
- The rebuilt current-user installer passed initial installation, desktop and Start Menu shortcuts, startup off, same-version reinstall, status launch and silent uninstall. The isolated app showed onboarding, Chat, dot, Pop and Settings. Synthetic WM_HOTKEY dispatch produced the visible emergency-stop and reset controls. WM_QUIT exited successfully. One installed run took 5.69 seconds to welcome with 173,486,080 bytes working set, 1.875% of one logical core over five seconds idle and 25/49 ms Chat/Pop response.
- The unsigned directory totals 287,319,337 bytes. All 478 files matched the portable ZIP. File, key-pattern and local path scans passed. No separate model, user profile, database or external plugin payload was identified. Scanning is limited and cannot establish that every component is safe.
- Microsoft Edge at 320, 390, 768, 900 and 1440 pixels passed navigation, screenshot switching, theme, FAQ, width and disabled-download checks. See the GitHub commit checks for remote build status.

The first hosted run after the site redesign passed 73 of 74 tests. The website capitalization check failed and packaging was skipped. The page now uses the expected Coming Soon wording. Added checks for the existing Worker name, both disabled buttons and missing direct download links. The complete corrected local suite passed 74/74 in 54.783 seconds.

### Internal SHA-256 manifest

```
e39c2358f30d9d5e8846654c567438e9b136cb9509031eff6bdcc19322fafbe7  Orbit/Orbit.exe
1471204c679b3396dbbbf1fcb66ce4245fc8e2f37388dfbf5dc7a5d71136ea36  Orbit-Setup.exe
e5dbe7e9a88ef9c7bd65957d87b7231e165bc8dec94e145e823e3e14b9869d1f  Orbit-Portable.zip
```

## Historical Phase 9 validation on 2026-12-16

The initial 72-test sandbox run reported a live BitBlt access failure and a Credential Manager error. The capture fixture now supplies synthetic pixels while retaining the broker and vision assertions. The next run had one vault error (1312). Two Windows user-session runs passed all 72 tests with zero failures, errors or skips. The final run took 52.614 seconds. External providers and device control were not exercised live.

PyInstaller 6.22.3 with Python 3.14.10 and Inno Setup 7.1.1 produced an unsigned 9,052,062-byte launcher, 292,496,288-byte application directory, 106,220,605-byte installer and 123,409,804-byte portable ZIP. The Phase 10 binaries supersede these sizes. ZIP integrity and static bundle checks passed after removing accidental dependency source files from license collection. The checks include unpacked Python module key patterns. This is a limited scan.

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
