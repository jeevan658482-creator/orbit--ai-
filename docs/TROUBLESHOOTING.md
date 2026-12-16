# Troubleshooting Orbit

| Symptom | What to check |
| --- | --- |
| Download says Coming soon | No public beta is available. Avoid third-party installer mirrors. |
| Windows blocks Setup | Keep Windows protections enabled. Verify the origin and hash. Stop if blocked. |
| Portable launch fails | Extract the whole ZIP. Keep Orbit.exe beside _internal. Check Windows x64 compatibility. |
| No welcome panel | Use tray Settings. Startup in tray mode does not open onboarding. |
| No models or no reply | Start your local inference server, check model availability and server port, then retry Detect Models. A model listing alone does not prove generation works. |
| Endpoint rejected | Enter the final base URL without credentials, query or fragment. Use HTTPS outside loopback. Redirects are blocked. Check Offline Mode and use Save Key. |
| Credential Manager error | Use an interactive Windows user session. Do not store keys in files. |
| Shortcut conflict | Use tray Settings → Shortcuts. Test a free combination before starting Pop. |
| Action blocked | Inspect the requested scope, allowlists, current grants and emergency-stop state. Do not broadly grant permissions to fix a failure. |
| Installation or removal reports locked files | Quit via the tray, back up needed data and retry. Do not delete a shared profile folder blindly. |

Report reproducible problems with Windows and Orbit versions. Redact paths, account identifiers, conversation text, keys and tokens. See [security reporting](../SECURITY.md).
