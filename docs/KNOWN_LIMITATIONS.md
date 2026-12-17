# Orbit 0.1.0 test build

- Unsigned executable and installer. Reputation prompts are possible. No paid signing or protection changes were made.
- This one-directory build requires its _internal folder. The ZIP shares per-user data with Setup. SQLite contents and preferences are local files without application-level encryption. Keep secrets out of free-text fields.
- Third-party Python worker plugins (`isolated_subprocess`) are source-only: packaged `Orbit.exe` builds mark them incompatible at discovery, block enablement fail-closed, and register zero tools. External MCP services and browser binaries require separate configuration. Optional `faster-whisper` engines, FFmpeg multimedia plugins, and browsers are excluded.
- **Physical Microphone & Camera Disabled in Packaged v0.1.0-beta:** Because live hardware microphone/camera testing previously timed out/hung without completing and could not be hardware-certified across devices, physical microphone and camera enumeration/capture are disabled cleanly in packaged `Orbit.exe` beta builds (`ORBIT_ENABLE_EXPERIMENTAL_SENSORS` is off by default). Native offline Windows SAPI text-to-speech (`QtTextToSpeech`) remains enabled.
- The installer manages startup through a Windows shortcut. The old Settings preference does not change Windows startup. Check Startup Apps after changes.
- Credential removal is separate from local database deletion. The uninstaller does not erase exported content, credentials or backups.
- Local performance measurements describe one machine. No clean-machine or 8 GB hardware certification. The suite uses fake provider transports. A separate local LM Studio chat ran live. Cloud accounts and physical devices were not tested.
- The source status summary still describes Phase 8 runtime functionality. Phase 9 concerns distribution.
- Dependency licenses and notices are bundled. Review source availability, redistribution obligations and dependency provenance before public distribution.

- Public beta and installer downloads are on hold. Only same-version reinstall and silent removal have been tested. Physical hotkey and interactive deletion validation require a disposable Windows session.
- Endpoint redirects, remote HTTP and query-based credentials are unsupported. Use the final HTTPS base URL and Save Key.

## Final verification

The local hardware test process required termination and did not report results. Physical camera and microphone behavior remains unverified. One local Pop planning request exceeded 150 seconds. A longer retry completed on the isolated fixture. Installed shortcut automation is separate from physical input. See [the evidence](RELEASE_READINESS.md).
