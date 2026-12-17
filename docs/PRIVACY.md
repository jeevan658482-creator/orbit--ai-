# Orbit privacy guide

The Windows app stores preferences in `%LOCALAPPDATA%\Orbit\settings.json`. SQLite in that directory (`orbit.db`) enables `PRAGMA secure_delete = ON` (zeroing freed pages on deletion), truncates `-wal` journal files on clean shutdown (`PRAGMA wal_checkpoint(TRUNCATE)`), and restricts `%LOCALAPPDATA%\Orbit` Windows directory permissions (`SYSTEM`, `Administrators`, and the signed-in user only, removing inherited `Users`/`Everyone` read access). Conversations, personal memories, workflows, task history, schedules and audit records remain unencrypted at rest inside the database; protect your Windows account (and use BitLocker / Windows EFS where full-disk encryption is required). The portable and installed editions share this profile.

Use Temp to omit a conversation from saved chat history. Temp still sends your prompt to the selected model. Personal memory is opt-in. Keep cloud memory sharing off unless intended. Credentials use Windows Credential Manager. Never put secrets into prompts, URLs, workflow arguments or plugin configuration.

Offline Mode restricts AI requests to loopback. A local model server is separate software and can have its own network behavior. Cloud AI, remote speech and integrations may send personal content to their servers. Review the provider, payload and permissions. Offline Mode is not a system firewall.

Microphone and camera start behind denied capabilities. Use the activity indicators and stop capture when finished. Approved tasks, Teach Mode, triggers and integrations can process data within their granted scope. Review configured automations before leaving Orbit in the tray. Emergency stop cancels active work and requires reset. It cannot retract sent data.

The static website includes local artwork and screenshots captured in a disposable profile. It has no third-party analytics scripts. Hosting and linked services may process request metadata. See [removal instructions](UNINSTALLATION.md) for data and credential cleanup.
