# Orbit Permission & Safety Architecture

## Permission Levels

Every capability in `app/core/contracts.py` (`Capability`) is governed by `PermissionManager` using four levels:

- `denied` (**default** for all sensitive capabilities)
- `ask_every_time`
- `allow_for_session`
- `always_allow`

Missing policy entries, unknown capabilities, or disabled/errored approval UI always resolve to `denied`.

## Autonomy Levels

- `manual` (**default**): Every step requires explicit user initiation and confirmation.
- `assisted`: Pop may propose multi-step plans; sensitive actions still require trusted UI approval.
- `autonomous_bounded`: Pop may execute pre-approved low/medium-risk steps within strict scope, time, and step budgets; high-risk and explicit-confirmation operations still pause for one-use user approval.

## Mandatory Explicit Confirmation

Even if a capability is configured for session or persistent allowance, `classify_action` forces `requires_explicit_confirmation = True` (one-use grant) for:

- Destructive file operations (`files_delete`)
- Sending emails or external messages (`external_send`)
- Purchases and payments (`payment_action`)
- Software installations (`software_install`)
- External publishing (`SensitiveOperationType.EXTERNAL_PUBLISH`)
- Security-sensitive Windows settings (`system_settings`)
- Command execution (`shell_command`)

Every approval prompt presents an `ActionPreview` containing:
- `operation`
- `capability`
- `target`
- `account`
- `data_summary`
- `destination`
- `consequences`
- `risk_level` and `reversible`

## Pre-Execution Recheck, Revocation & Dry-Run

1. **Immediate Recheck**: `PermissionManager.verify_before_execution(...)` runs right before any adapter executes to verify the grant was not revoked, has not expired, matches the exact target/capability/session, and neither task cancellation nor emergency stop is active.
2. **Revocation**: `revoke_capability`, `revoke_grant`, and `revoke_all` immediately invalidate active grants and cancel bound `CancellationToken`s.
3. **Dry-Run Mode**: Setting `PermissionPolicy(dry_run=True)` audits and simulates authorization checks without issuing executable grants.
4. **Fail-Closed Auditing**: If `AuditLogger.record(...)` raises `AuditStorageError`, sensitive authorization and execution are blocked.
