# Orbit architecture

Current implementation status for Windows 10 and 11 (Phases 1–5 implemented; Phases 6–10 planned).

## Boundaries

- `main.py` composes services via `create_application_context()` and launches the single-instance PySide6 desktop shell (`--status` and `--json` run without GUI).
- `app/core` owns task contracts, `CancellationToken`, `TaskLifecycleManager`, `EmergencyStopController`, `SingleInstanceGuard`, and `OrbitContext`.
- `app/ui` presents Lemon AI-inspired PySide6 windows (`OrbitChatWindow`, `PopAgentWindow`, `FloatingDotWidget`, `SystemTrayManager`, `SettingsWindow`, `TrustedPermissionDialog`) on the UI thread, delegating AI streaming, provider probes, manual tools, and `PopAgentEngine` execution to background `QThread` workers (`ChatStreamWorker`, `ProviderProbeWorker`, `ToolExecutionWorker`, `AgentTaskWorker`).
- `app/hotkeys` registers customizable global shortcuts (`Alt+Space` Chat, `Alt+Shift+Space` Pop, `Ctrl+Alt+Esc` Emergency Stop) with Windows and internal conflict detection.
- `app/settings` persists non-secret preferences, allowlists, and protected folder lists under `%LOCALAPPDATA%\Orbit\settings.json`.

## Chat Isolation & AI Providers

- `app/chat` (`ChatService`, `RegistryChatProvider`) has no tool executor, sensor handles, or authority to invoke Pop. Model replies are tagged `UntrustedContent(TrustSource.MODEL_OUTPUT)` and HTML-escaped before Markdown rendering.
- `app/models` normalizes model discovery, timeouts, cancellation, offline mode, and SSE/NDJSON streaming for local providers (**LM Studio** default at `http://127.0.0.1:1234/v1`, **Ollama**, **Custom OpenAI-compatible**) and BYOK cloud providers (**OpenAI**, **Google Gemini**, **Anthropic Claude**, **Groq**, **OpenRouter**).
- `app/security` enforces trust boundaries, risk classification, `ProtectedPathGuard`, `ProtectedAppGuard`, `PromptInjectionGuard`, redacted auditing (`CompositeAuditSink` -> SQLite), and Windows Credential Manager BYOK storage (`advapi32.dll`).

## Pop Autonomous Execution Engine (Phase 5)

1. `app/agent/understanding.py` (`ObjectiveAnalyzer`) normalizes user instructions, flags sensitive intents, and rejects policy-override attempts.
2. `app/agent/capabilities.py` (`detect_detailed_capabilities`) reports model support for text reasoning, structured output, native tool calling, vision, and streaming.
3. `app/agent/planner.py` (`AITaskPlanner`) & `app/agent/parser.py` (`StructuredPlanParser`) generate and validate structured `TaskPlan` steps against `ToolRegistry`, rejecting arbitrary code or shell syntax.
4. `app/agent/observation.py` (`EnvironmentObserver`) prefers structured Windows UI Automation (`pywinauto`), active window metadata, and isolated `Playwright` browser snapshots (`app/automation/browser.py`) over screenshots.
5. `app/agent/selector.py` (`ToolSelector`), `app/agent/evaluator.py` (`PermissionEvaluator` enforcing Manual / Assisted [default] / Autonomous modes), and `app/automation/executor.py` (`BrokeredToolExecutor`) gate every action through `PermissionManager`.
6. `app/agent/verifier.py` (`ResultVerifier`) & `app/agent/recovery.py` (`ErrorRecoveryManager`) verify outcomes, save `TaskCheckpoint`s, perform bounded retries/replanning, and enforce `AgentExecutionLimits` (max actions, retries, duration, AI requests, and tokens).

## Storage & Distribution

- `app/memory` (`LocalStorage`) manages per-user SQLite chat conversations, non-secret preferences, redacted `audit_events`, and `task_runs` history (without screenshots) under `%LOCALAPPDATA%\Orbit\orbit.db`.
- `website/` and `wrangler.jsonc` host the static landing page (Cloudflare Workers Static Assets).
