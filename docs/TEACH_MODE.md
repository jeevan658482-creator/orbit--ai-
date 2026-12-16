# Pop Teach Mode (Phase 7)

Teach Mode (`app/workflows/teach_mode.py`) allows users to deliberately demonstrate a bounded workflow for Pop to review and convert into a reusable automation.

## Safeguards & Boundaries

- **Explicit Start & Stop Only**: Requires `Capability.APP_CONTROL` and selecting an authorized target application plus explicit `TeachScope` permissions (`app_open`, `window_nav`, `ui_interactions`, `mouse_clicks`, `safe_shortcuts`, `file_operations`, `browser_navigation`, `connector_operations`).
- **Never a Hidden Keylogger**: Displays a visible red `Teach: RECORDING` badge in Pop and emits indicator events whenever active.
- **Automatic Sensitive Exclusion**: Automatically pauses recording and drops events whenever a protected process (`cmd.exe`, `powershell.exe`, `regedit.exe`, password vaults) is focused, or whenever a password, OTP/MFA, passcode, token, or private-message field is encountered.
- **Semantic Preference**: Raw `click_mouse` events are automatically lifted to semantic `read_accessible_elements` actions whenever accessible UI element metadata is provided.

## Reviewing & Saving

Users can review, edit summaries/arguments, or delete individual recorded steps in **Pop -> Teach & Workflows**, then save the demonstration as an unapproved `WorkflowDefinition` (`source="teach_mode"`) requiring validation and explicit approval before execution.
