# Orbit 0.1.0 validation

## Phase 9 local evidence

- [x] Check remote, ignored source and generated output paths.
- [x] Run all 72 tests in a Windows user session including synthetic Credential Manager round-trip.
- [x] Build windowed x64 executable, per-user Setup, portable ZIP and SHA-256 manifest.
- [x] Check bundle contents, Qt platform support, private file types and common key formats. Test ZIP integrity.
- [x] Install to a temporary directory, open UI, verify shortcuts, reinstall and silently uninstall with startup off.
- [x] Measure startup, idle resources and synthetic hotkey response.

## Before public distribution

- [ ] Run manual CI and verify its output independently on clean Windows 10 and 11 x64 standard accounts without Python.
- [ ] Test real keyboard conflicts, tray menu and Quit, high DPI, multiple monitors and integrated graphics.
- [ ] Exercise interactive Setup, startup opt-in, a different-version upgrade, rollback and both uninstall data choices with disposable profiles.
- [ ] Validate packaged provider and permission settings, hardware, licensed model and browser integrations with authorized test accounts.
- [ ] Review third-party terms, source availability, provenance and unsigned binary warnings. Define signing, incident response and rollback ownership.
- [ ] Require explicit approval before Phase 10 or any public download.
