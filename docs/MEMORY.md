# Personal AI Memory & Context Retrieval (Phase 7)

Orbit provides a local-first SQLite Personal Memory system (`app/memory/personal_memory.py`) with strict privacy controls and optional local embedding ranking.

## Categories & Scopes

- **Memory Categories**: `user_preferences`, `project_info`, `conversations`, `completed_tasks`, `pending_tasks`, `frequent_apps`, `frequent_folders`, `custom_instructions`, `learned_workflows`, `preferred_models`.
- **Scopes**: `short_term` (default 24h expiry) and `long_term` (configurable 1–365 day retention).

## Privacy & Security Controls

- **Disabled by Default**: `memory_enabled` defaults to `False`. No memories are saved or injected until enabled by the user.
- **Temporary Chats**: Enabling **Temp** in Orbit Chat skips saving conversation history and memory entries completely.
- **Zero Secret Storage**: API keys, bearer tokens, passwords, and sensitive credentials are blocked by regex/guard validation and `redact_sensitive_text()`.
- **Cloud Sharing Guard**: `memory_allow_cloud` defaults to `False`; relevant memories are never sent to remote cloud AI endpoints unless explicitly enabled and `Capability.NETWORK_REQUEST` is allowed.

## Retrieval & Embeddings

- **Keyword + Recency Ranking**: Works 100% locally with zero external dependencies using keyword overlap, timestamp decay, duplicate hash collapsing, and configurable `memory_context_limit`.
- **Optional Local Embeddings**: Users can point `LocalHttpEmbeddingProvider` to a loopback LM Studio / Ollama `/v1/embeddings` server. Orbit never downloads embedding models automatically and falls back cleanly to keyword ranking when unavailable.

## Universal Search (`app/memory/universal_search.py`)

Accessible from Orbit Chat (**Search**) and **Settings -> Memory -> Search**. Searches only user-selected `allowed_directories`, local SQLite history/workflows, installed applications (when `APP_CONTROL` is permitted), and optionally connected Google Drive / Gmail (when enabled and authorized). Never indexes the entire computer.
