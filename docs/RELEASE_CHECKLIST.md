# Orbit 0.1.0 validation

## Phase 9 local evidence

- [x] Check remote, ignored source and generated output paths.
- [x] Run all 72 tests in a Windows user session including synthetic Credential Manager round-trip.
- [x] Build windowed x64 executable, per-user Setup, portable ZIP and SHA-256 manifest.
- [x] Check bundle contents, Qt platform support, private file types and common key formats. Test ZIP integrity.
- [x] Install to a temporary directory, open UI, verify shortcuts, reinstall and silently uninstall with startup off.
- [x] Measure startup, idle resources and synthetic hotkey response.

## Phase 10 local evidence

- [x] All 74 tests passed, including redirect and offline boundary checks.
- [x] Live LM Studio chat on a disposable profile and native tray actions triggered programmatically.
- [x] Rebuilt installer smoke test, all 478 ZIP files checked and candidate hashes regenerated.
- [x] Preview site tested at five widths with disabled downloads.

## Final local review

- [x] Interactive per-user installation, startup, installed file comparison and artifact hashes.
- [x] Installed Chat and Pop keyboard automation, Escape and emergency stop. Physical validation remains separate.
- [x] Installed local model detection and synthetic Temp chat. Isolated real-model plan and constrained folder execution succeeded on retry.

## Before public distribution

- [x] Exclude FFmpeg (`ffmpegmediaplugin.dll` + 5 FFmpeg DLLs) from packaged builds; bundle exact Qt 6.12.1 / PySide6 6.12.1 LGPLv3 notices, replacement instructions, 3-year source offer, and Playwright driver license; enforce `audit_bundle.py` zero-FFmpeg check.
- [x] Disable unverified physical microphone/camera capture and `isolated_subprocess` Python worker plugins fail-closed in packaged `Orbit.exe` beta builds; harden SQLite (`PRAGMA secure_delete = ON`, WAL truncate on close, Windows user-only directory ACL).
- [ ] Verify clean Windows 10 and Windows 11 x64 standard accounts without Python (including CI artifacts) before activating public downloads.
- [ ] Verify planning within the app timeout on target hardware, physical keyboard conflicts, tray menu Quit, high DPI, multiple monitors, and different-version upgrade/rollback & interactive uninstall data deletion.
- [ ] Validate authorized live cloud provider / Google Workspace test accounts and define publisher signing, incident response, and rollback ownership before public distribution.
