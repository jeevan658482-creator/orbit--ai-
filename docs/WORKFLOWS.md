# Reusable Workflow Engine (Phase 7)

Orbit's Workflow Engine (`app/workflows/engine.py`, `app/workflows/models.py`) stores, validates, and runs structured JSON multi-step workflows inside Pop.

## Features

- Create workflows manually, from **Teach Mode**, from **AI Drafts** (`AITaskPlanner`), or by importing JSON.
- Manage workflows: duplicate, rename, edit, delete, import, export, validate, dry-run, execute, pause, resume, and cancel.
- Supports sequential steps, `${variable}` parameter substitution, `WorkflowCondition` branching (`equals`, `not_equals`, `contains`, `exists`), step output capture (`capture_var`), bounded retries, timeouts, checkpoints, and SQLite execution history (`workflow_runs`).

## Validation & Security

- Every step's `tool_name` and arguments are validated against `ToolRegistry` and `PromptInjectionGuard`.
- Workflows containing executable code or shell metacharacters (`eval`, `exec`, `os.system`, `subprocess`, `powershell`, `&&`, `;`, `` ` ``) are rejected.
- Imported and AI-drafted workflows are persisted with `approved=False` and `trusted=False` (for imports) until explicitly reviewed and approved by the user.
- Every live step runs through `BrokeredToolExecutor` -> `PermissionManager` and halts immediately on `Ctrl+Alt+Esc` Emergency Stop.
