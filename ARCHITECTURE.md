# Orbit architecture

Proposed design for Windows 10 and 11. No runtime components exist yet.

## Boundaries

main.py will compose services. app/core owns task contracts, lifecycle and cancellation.
app/ui presents PySide6 windows and trusted approval dialogs on the UI thread.
app/hotkeys registers separate Chat and Pop shortcuts using app/settings preferences.
A shortcut only opens a mode. It cannot grant access.

app/chat receives conversation text and a narrow inference interface. It has no
executor, plugin loader, sensor handles or authority to start Pop. Keep privileged
operations in a separate standard-user broker. Accept requests only from the
authenticated Pop session over restricted local IPC.

app/models normalizes streaming, timeouts and errors for LM Studio, Ollama and
optional cloud providers. Default to local inference with no automatic cloud fallback.
app/security handles trust boundaries, redaction and credential references.

## Pop execution path

1. app/agent proposes typed steps from the user goal. app/workflows expands recipes.
2. app/permissions validates each step against policy and obtains trusted user consent.
3. The broker rechecks scope, target, expiry and cancellation immediately before use.
4. app/automation uses Windows UI Automation, PyAutoGUI or Playwright.
   app/sensors handles screen, microphone and camera sessions. app/integrations
   adapts installed apps, Google Workspace and Microsoft Office.
5. Return bounded results to the planner. Record redacted decisions and outcomes.
   Stop on unexpected state and require fresh approval for changed effects.

Plugins declare versioned capabilities in plugins/. Run untrusted code only in
isolated workers with brokered requests. Disable plugins if isolation is unavailable.
Keep blocking inference and adapter work off the UI thread.

## Storage and distribution

app/memory manages per-user SQLite memory and task history under LocalAppData.
Keep audit records separate from model context. app/settings stores preferences
without secrets. assets/ contains bundled resources. scripts/ and installer/ will
support PyInstaller and Inno Setup. website/ is an independent static download site.
tests/ holds isolated tests and docs/ holds design decisions.