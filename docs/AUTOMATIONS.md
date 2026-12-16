# Local Scheduled Tasks & Event Triggers (Phase 7)

Orbit provides a lightweight SQLite-backed task scheduler and loop-protected event automation runner (`app/workflows/scheduler.py`).

> **Important Requirement**: Local scheduled tasks and event triggers execute **only while Orbit (or its authorized scheduler tick) is running**. Orbit never silently registers Windows startup entries.

## Scheduled Tasks

- **Supported Frequencies**: `once`, `daily`, `weekly`, `monthly`, and `interval_minutes`.
- **Actions**: Run approved reusable workflows or emit local tray/UI reminders.
- **Explicit Approval**: New or AI-requested schedules (`request_scheduled_task`) cannot be enabled until explicitly approved by the user in **Settings -> Memory -> Automations**.

## Controlled Event Triggers

- **Supported Trigger Types**: `startup` (Orbit app startup), `app_opened`, `folder_file_created` (authorized folders), `scheduled_time`, and `workflow_completed`.
- **Loop & Recursion Protection**: Enforces `MAX_TRIGGER_DEPTH = 3`, cycle detection (`visited_workflows`), per-trigger `cooldown_seconds` (minimum 5s), and immediate halt under `Ctrl+Alt+Esc` Emergency Stop. Never runs continuous whole-computer activity monitoring.
