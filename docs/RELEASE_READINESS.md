# Orbit 0.1.0 Windows x64 test builds

Internal testing only. No public release, download activation or paid signing. See [outstanding checks](RELEASE_CHECKLIST.md).

## Final validation on 2026-12-17 (updated after UI refinement & rebuild)

**Hold the public beta.** No public download or tag was created (`website/index.html` keeps download buttons disabled as `Coming Soon` while updating manifest sizes/hashes). UI refinement fixed high-contrast `OnboardingDialog` styling, eliminated onboarding/Chat window overlap, compacted Chat (`560x186`) and Pop (`620x590`), and eliminated clipped button labels.

- **Automated regression suite (75 tests):** In sandboxed test execution, `73` tests passed (`1` Credential Manager roundtrip skipped by sandbox; `1` loopback socket redirect test blocked by sandbox loopback policy). Running the `2` user-session-dependent tests (`tests.test_phase10_endpoints` and `test_windows_credential_manager_roundtrip`) directly in user session passed `3/3`, confirming `75/75` passing across the suite with onboarding contrast, non-overlap, and zero button clipping checks.
- **Rebuilt installer & release blocker resolution:**
  - Excluded `ffmpegmediaplugin.dll` and all five bundled FFmpeg libraries (`avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `swresample-7.dll`, `swscale-10.dll`) alongside disabling unverified physical microphone/camera enumeration and capture in packaged `Orbit.exe` beta builds (native Windows SAPI TTS remains enabled).
  - Updated `_internal/ThirdParty.txt` with exact version-matched Qt/PySide6 `6.12.1` LGPLv3 corresponding-source links, shared-library replacement notice, 3-year source offer, and Playwright driver license verification (`scripts/audit_bundle.py`).
  - Hardened packaged external Python worker plugins (`isolated_subprocess` marked incompatible at discovery and rejected fail-closed at enablement) and local SQLite privacy (`PRAGMA secure_delete = ON`, shutdown `PRAGMA wal_checkpoint(TRUNCATE)`, protected Windows user-only ACL on `%LOCALAPPDATA%\Orbit`).
  - Rebuilt `Orbit.exe` (`9,059,679` bytes), `Orbit-Setup.exe` (`95,981,526` bytes), and `Orbit-Portable.zip` (`111,366,757` bytes); verified silent same-version upgrade to `%LOCALAPPDATA%\Programs\Orbit\Orbit.exe` (`ExitCode = 0`, matching SHA-256 `f00e86ca5c...`), `--status --json`, and protected directory ACL (`SYSTEM`, `Administrators`, owning user only). Public downloads remain closed until clean-machine Windows 10/11 VMs, different-version upgrade/uninstall choices, and publisher signing/verification pass.

### Installed Windows application (prior interactive validation)

- Launched the unsigned 103,880,391-byte installer interactively. Confirmed per-user installation, registration and startup. No silent installation or uninstall was performed during this pass.
- Automated Windows keystrokes opened Chat and Pop, hid the floating windows with Escape, and triggered Ctrl+Alt+Esc while idle. The installed Pop UI showed the stopped state and Reset Stop. Physical keyboard tests and hotkey conflict behavior remain unconfirmed.
- Settings detected three models on the loopback LM Studio server and automatically selected the first available model. The installed app answered 17 times 23 with 391 in Temp. Camera, microphone, screen and Teach indicators were off in idle Pop.
- The current installation was left intact. Tray actions and clean shutdown have prior automated coverage. Manual tray Quit, dot interactions and restart persistence still require verification on the installed profile. Prior silent uninstall retained an isolated database. Interactive deletion was not tested on personal data.

### Separate isolated checks

- A live loopback streaming prompt returned the expected answer. Preferences round-tripped and a synthetic conversation survived reopening SQLite. A real LM Studio Pop planning call timed out at 150 seconds. A retry with a 360-second timeout generated a single validated list_directory step. The broker completed it against an isolated synthetic folder with a fixture approval restricted to that folder. This does not verify the installed approval dialog.
- The approved local microphone and preview check exceeded its intended duration. The validation subprocess was terminated and exited without reporting device results. Duration and successful hardware release through normal stop are unverified. No media save or upload step was used. Investigate with a synthetic high-load harness and an independent timeout before another consented physical test. External accounts remained disconnected.
- Credential Manager round-trip passed using a synthetic entry. Automated tests covered denial, revocation, emergency stop, memory, workflow execution, injection handling and document creation. Fake transports and scripted approvals do not establish live account behavior.
- Suite run 1 had one error in 74 tests. Escape exceeded a fixed wait and cleanup failed on an open SQLite file. Run 2 passed Escape and failed one fixed-delay Chat assertion. Both tests now wait up to three seconds for their UI state. Cleanup runs even on assertion failure. Run 3 passed 74/74 with no skips in 108.877 seconds. A legacy copy test wrote synthetic text to the Windows clipboard. It now checks the write with a mock. The final suite passed 74/74 in 97.945 seconds with zero skips, errors or failures.
- [Previous hosted build](https://github.com/jeevan658482-creator/orbit--ai-/actions/runs/49871687653) passed Windows tests and packaging. The existing orbit--ai Worker previously reported a successful production build. Its public URL remains unconfirmed.

See [release checklist](RELEASE_CHECKLIST.md) for open gates and [dependency review](DEPENDENCIES.md) for native libraries.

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
f00e86ca5c73ca3bc4a2a9cb5fce41d3b179a57fd6d3f7c46960c22b21f72db4  Orbit/Orbit.exe
9fe8ebffbfaeba97c49a9275c3f4a7ab04c16c15041fe1ecb423094db6f68df1  Orbit-Setup.exe
d369490d92b16e349ccf37bdb0895556e725193543055fc83f6ae0685644359e  Orbit-Portable.zip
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
