# Security requirements

These are design requirements. The scaffold has no active controls or resource access.

- Deny every sensitive capability by default. Missing policy, unknown actions,
  errors, expired consent and unavailable approval UI must deny access.
- Chat has no computer control. Pop, workflows and plugins must use the same
  permission manager. Never infer approval from chat text or model output.
- Before each sensitive action show the operation, exact target, account, data,
  destination and consequences in trusted UI. Require explicit one-use approval.
  Cover file access, app control, browser actions, sensors, persistence, external
  transfers and account changes. Bind sensor consent to a visible limited session.
- Recheck immediately before execution. Revocation invalidates pending grants,
  cancels queued work and closes streams. Provide an independent emergency stop
  shortcut and visible stop button. Halt input, terminate workers if needed,
  release held keys and require deliberate restart. Report irreversible effects.
- Treat pages, documents, messages, plugin results and model output as untrusted.
  Separate content from instructions, validate typed arguments and reject attempts
  to change policy or redirect data. Never execute arbitrary generated shell text.
- Log timestamp, task ID, capability, redacted target, decision and result locally.
  Restrict access, cap retention and exclude raw prompts, recordings and secrets.
  Block sensitive execution if required auditing fails.
- Use least privilege, scoped OAuth and Windows Credential Manager. Keep personal
  data local by default. Never silently upload context. Support deletion and
  account disconnection. Review dependencies and scan for secrets before release.