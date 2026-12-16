# Removing Orbit

Exit Orbit using Quit Orbit in the tray. Select Orbit in Windows Installed apps and choose Uninstall. Answer No to keep settings and history. Silent removal also keeps them. Answer Yes only to remove settings.json and the SQLite database and sidecars under %LOCALAPPDATA%\Orbit. This removes local conversations, tasks, memories, workflows and audit history together. Check for remaining files if Windows reports a lock.

Remove saved keys through Settings first or remove the relevant Orbit/ai, Orbit/oauth and Orbit/mcp entries separately in Windows Credential Manager. Exported files, backups and external provider data remain. For portable use remove only the extracted program directory. Its profile is shared with installed Orbit.
