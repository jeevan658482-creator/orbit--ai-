# Installing Orbit for internal tests

Use a standard Windows 10 or 11 x64 account. Target hardware has 8–16 GB RAM and integrated graphics. Python, VS Code and local model downloads are unnecessary. Check Get-FileHash .\Orbit-Setup.exe against a trusted manifest. The installer is unsigned. Keep Windows protections enabled and stop if blocked.

Exit any running copy from the tray. Run Setup, review the license and select a dedicated application folder. Keep the default per-user directory for upgrades. Start Menu is included. Desktop and sign-in startup are optional. Launch from the final page or Start. For a portable test extract the entire ZIP first. Both editions share the same Windows profile data.

Alt+Space opens Chat. Alt+Shift+Space opens Pop. Ctrl+Alt+Esc triggers emergency stop. Review shortcut conflicts and customize them in Settings. Keep Permissions denied until needed. Use Temp to avoid saving a chat and review Memory before enabling it.

In AI Providers, start an existing LM Studio or Ollama model server, check its localhost endpoint and select Detect Models or type its model ID. Offline Mode restricts requests to local providers. For OpenAI, Gemini, Claude, Groq, OpenRouter or a trusted compatible API, verify the endpoint, use Save Key, select the model and Test Connection. Cloud providers receive requests and may charge you. Never put keys in URLs. No subscription is included.

## Endpoint and upgrade checks

Use the final base URL without login information, query or fragment. Remote endpoints require HTTPS. Requests will not follow redirects. Save keys separately in Settings. Close Orbit before running Setup again. Only a same-version reinstall has been tested. Back up local data before a version change. See [getting started](GETTING_STARTED.md) and [troubleshooting](TROUBLESHOOTING.md).
