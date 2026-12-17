# Orbit Dependency Evaluation Plan

The original Phase 1 plan below is historical. See [current validation](RELEASE_READINESS.md) and the build manifest for actual dependencies.

Planned candidates for upcoming phases (to be verified for Windows 11 / Python compatibility, licensing, maintenance, and security before installation):

| Phase | Capability | Candidate Package | License | Notes |
| --- | --- | --- | --- | --- |
| Phase 2 | Desktop UI | `PySide6` | LGPLv3 | Native Qt6 bindings for Windows 10/11; check Python 3.14 wheel availability before pinning. |
| Phase 3 | AI HTTP Clients | `httpx` | BSD-3-Clause | Async/sync HTTP for LM Studio, Ollama, and opt-in BYOK cloud APIs. |
| Phase 4 | Screen Capture | `mss` | MIT | Fast multi-monitor capture without heavy runtime overhead. |
| Phase 4 | Input & UIA | `pyautogui`, `pywinauto` | BSD-3-Clause | Evaluate Windows UI Automation stability and DPI scaling on Windows 11. |
| Phase 4 | Browser Automation | `playwright` | Apache-2.0 | Isolated browser contexts; never read user profile credential stores. |
| Phase 4+ | Credential Storage | `keyring` (Windows Credential Manager) or native `ctypes` Advapi32 | MIT / Stdlib | Prefer Windows Credential Manager; evaluate `ctypes` vs `keyring`. |
| Phase 8 | Testing | `pytest` | MIT | Standard library `unittest` is used in Phase 1; `pytest` may be added when needed. |

## Windows candidate review

The local PyPI JSON checks for 38 installed distributions returned no active listed advisories for those versions. This excludes standalone DLLs, runtime components and unlisted vulnerabilities. Inventory includes CPython 3.14.10, Qt 6.12.1, FFmpeg 9.0.2 and Playwright Node 26.15.0. Validate native advisories against those builds and identify the exact FFmpeg configuration before distribution. PyInstaller uses its bootloader exception. Python package metadata and bundled notices include MIT, PSF, Apache, BSD and LGPL terms.

Complete the review of [Qt source and replacement obligations](https://www.qt.io/development/open-source-lgpl-obligations) and [FFmpeg redistribution](https://ffmpeg.org/legal.html). Provide version-matched corresponding source or a valid delivery arrangement, applicable notices and build information. A generic upstream link is insufficient evidence. No public redistribution clearance has been established.

## Candidate recheck & LGPL update on 2026-12-17

All 38 local package versions were checked again using public PyPI version metadata. No active listed advisories were returned.

- **FFmpeg Exclusion:** `installer/Orbit.spec` excludes `ffmpegmediaplugin.dll` and all five bundled FFmpeg libraries (`avcodec-63.dll`, `avformat-63.dll`, `avutil-61.dll`, `swresample-7.dll`, `swscale-10.dll`) alongside disabling unverified physical camera/microphone capture in packaged beta builds (`scripts/audit_bundle.py` fails the build if any FFmpeg DLL is present).
- **Qt 6.12.1 / PySide6 6.12.1 LGPLv3 Notices:** `installer/Orbit.spec` generates `_internal/ThirdParty.txt` with exact version-matched corresponding source URLs (`https://download.qt.io/archive/qt/6.12/6.12.1/single/`, `https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/`), explicit LGPLv3 shared-library replacement notice for `_internal/PySide6/`, and a 3-year written source delivery offer, bundled alongside `LGPL-3.0-only.txt`, `GPL-3.0-only.txt`, `python/LICENSE.txt`, and `playwright/driver/LICENSE`. Clean-machine verification and publisher signing ownership remain open release checks.
