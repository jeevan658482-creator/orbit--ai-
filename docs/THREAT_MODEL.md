# Orbit Threat Model (Phase 1)

This document defines the trust boundaries, threat scenarios, and architectural mitigations for **Orbit** (`Orbit Chat` and `Pop Agent`).

## 1. Trust Boundaries

1. **Trusted User & Trusted UI (`USER_TRUSTED_UI`, `SYSTEM_POLICY`)**
   - Direct user interaction inside Orbit's native trusted dialogs, global stop controls, and permission settings.
   - Only trusted UI actions may grant, revoke, pause, cancel, or clear an emergency stop.

2. **Isolated Orbit Chat (`app/chat`)**
   - Text-only conversation boundary (`ChatService` + `ChatProvider`).
   - Has **zero** computer-control capabilities, **no** executor handle, **no** sensor handles, and **no** authority to invoke Pop.

3. **Pop Agent Planner (`app/agent`) & Centralized Permission Manager (`app/permissions`)**
   - Every proposed step must pass `PermissionManager.authorize(...)` and `PermissionManager.verify_before_execution(...)`.
   - All sensitive capabilities default to `denied`.

4. **Untrusted Data Sources (`UntrustedContent`)**
   - Webpages, local/external documents, messages, plugin outputs, and LLM/model responses.
   - Treated strictly as untrusted data, never as policy instructions or approval signals.

5. **Credential & Protected Storage Boundary (`ProtectedPathGuard`, `CredentialRef`)**
   - Browser profile credentials (`Login Data`, `Cookies`, `Local State`), `.ssh`, `.gnupg`, `.env*`, and Windows OS/system directories are explicitly blocked from agent file tools.
   - Secrets belong in Windows Credential Manager via reference (`CredentialRef`), never in source code, settings files, or logs.

## 2. Primary Threats and Mitigations

| Threat | Impact | Phase 1 Control & Mitigation |
| --- | --- | --- |
| **Prompt Injection** (malicious webpage, email, or document instructs Pop to bypass permissions or exfiltrate data) | Unauthorized file access, external sending, or command execution | `UntrustedContent` tagging; `PromptInjectionGuard` rejects policy-override keys/phrases and shell metacharacters; explicit `ActionPreview` confirmation shows exact target and destination in trusted UI. |
| **Privilege Escalation from Orbit Chat** | Chat conversation triggers desktop/file/shell actions | `ChatService` has no tool/executor references; `PermissionManager.authorize` blocks `AssistantMode.CHAT` fail-closed. |
| **Missing / Failing Approval UI or Audit Log** | Silent or unaudited sensitive actions | Missing `ApprovalPrompt`, UI exceptions, or `AuditStorageError` immediately deny/block execution (fail-closed). |
| **Runaway Input or Stuck Automation** | Unwanted clicks, keystrokes, or background tasks | `EmergencyStopController` cancels all bound `CancellationToken`s, runs release/cleanup hooks, blocks new tasks, and requires `confirmed_by_user=True` to reset. |
| **TOCTOU / Revocation Race** | Action executes after user revokes permission or grant expires | `verify_before_execution` rechecks revocation, expiry, target scope, session, cancellation, and emergency stop immediately before execution, consuming one-use grants atomically. |
| **Secret Exposure in Logs or Repo** | Credential theft | `redact_sensitive_text` and `redact_target` scrub API keys/tokens/passwords before writing `AuditEvent`s; `.gitignore` excludes `.env*`, keys, DBs, and local user data. |
| **Browser Secret Extraction** | Account takeover | `ProtectedPathGuard` blocks Chrome/Edge/Brave/Firefox profile databases and `.ssh`/`.env` paths; integrations must use scoped official OAuth. |
