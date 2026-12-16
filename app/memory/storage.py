"""Local SQLite persistence for Orbit Chat history and non-secret preferences."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4


def default_database_path() -> Path:
    """Return per-user SQLite database path outside the Git repository."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Orbit" / "orbit.db"
    return Path.home() / ".orbit" / "orbit.db"


_FORBIDDEN_PREFERENCE_FRAGMENTS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "api-key",
    "secret",
    "token",
    "password",
    "passwd",
    "credential",
)


@dataclass(frozen=True, slots=True)
class ConversationRecord:
    """Saved conversation metadata."""

    conversation_id: str
    title: str
    provider_id: str
    model_id: str
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class StoredMessageRecord:
    """Saved conversation turn."""

    message_id: int
    conversation_id: str
    role: str
    content: str
    model_id: str
    created_at: str


def summarize_title(prompt: str, max_len: int = 48) -> str:
    """Create a concise conversation title from the first user message."""
    single_line = " ".join(prompt.strip().split())
    if not single_line:
        return "New Chat"
    if len(single_line) <= max_len:
        return single_line
    return single_line[: max_len - 1].rstrip() + "…"


class LocalStorage:
    """Thread-safe local SQLite store for chat history and non-secret preferences."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            self._db_path = default_database_path()
        elif isinstance(db_path, str):
            self._db_path = Path(db_path)
        else:
            self._db_path = db_path
        self._lock = Lock()
        self._closed = False
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._initialize_schema()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _initialize_schema(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    model_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_messages_conversation
                    ON messages(conversation_id, id);

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    capability TEXT NOT NULL,
                    redacted_target TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    result TEXT NOT NULL,
                    actor TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_audit_events_id
                    ON audit_events(id DESC);
                """
            )
            self._conn.commit()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_conversation(
        self,
        *,
        title: str = "New Chat",
        provider_id: str = "lm_studio",
        model_id: str = "",
        conversation_id: str | None = None,
    ) -> ConversationRecord:
        cid = conversation_id or f"conv_{uuid4().hex[:12]}"
        now = self._now_iso()
        clean_title = title.strip() or "New Chat"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO conversations (id, title, provider_id, model_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, clean_title, provider_id, model_id, now, now),
            )
            self._conn.commit()
        return ConversationRecord(
            conversation_id=cid,
            title=clean_title,
            provider_id=provider_id,
            model_id=model_id,
            created_at=now,
            updated_at=now,
        )

    def get_conversation(self, conversation_id: str) -> ConversationRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, title, provider_id, model_id, created_at, updated_at FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
        if row is None:
            return None
        return ConversationRecord(
            conversation_id=row["id"],
            title=row["title"],
            provider_id=row["provider_id"],
            model_id=row["model_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_conversations(self, limit: int = 100) -> list[ConversationRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, provider_id, model_id, created_at, updated_at
                FROM conversations
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            ConversationRecord(
                conversation_id=r["id"],
                title=r["title"],
                provider_id=r["provider_id"],
                model_id=r["model_id"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    def update_conversation_title(self, conversation_id: str, title: str) -> None:
        clean = title.strip() or "New Chat"
        with self._lock:
            if self._closed:
                return
            self._conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (clean, self._now_iso(), conversation_id),
            )
            self._conn.commit()

    def append_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        model_id: str = "",
        provider_id: str | None = None,
    ) -> StoredMessageRecord:
        now = self._now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, model_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_id, role, content, model_id, now),
            )
            if provider_id is not None:
                self._conn.execute(
                    "UPDATE conversations SET updated_at = ?, provider_id = ?, model_id = ? WHERE id = ?",
                    (now, provider_id, model_id, conversation_id),
                )
            else:
                self._conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?",
                    (now, conversation_id),
                )
            self._conn.commit()
            msg_id = int(cur.lastrowid or 0)
        return StoredMessageRecord(
            message_id=msg_id,
            conversation_id=conversation_id,
            role=role,
            content=content,
            model_id=model_id,
            created_at=now,
        )

    def get_messages(self, conversation_id: str) -> list[StoredMessageRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, conversation_id, role, content, model_id, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                """,
                (conversation_id,),
            ).fetchall()
        return [
            StoredMessageRecord(
                message_id=int(r["id"]),
                conversation_id=r["conversation_id"],
                role=r["role"],
                content=r["content"],
                model_id=r["model_id"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def delete_last_assistant_message(self, conversation_id: str) -> bool:
        """Delete the trailing assistant turn so the user can regenerate cleanly."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, role FROM messages
                WHERE conversation_id = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (conversation_id,),
            ).fetchone()
            if row is None or row["role"] != "assistant":
                return False
            self._conn.execute("DELETE FROM messages WHERE id = ?", (int(row["id"]),))
            self._conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (self._now_iso(), conversation_id),
            )
            self._conn.commit()
            return True

    def delete_conversation(self, conversation_id: str) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            self._conn.commit()

    def clear_all_conversations(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute("DELETE FROM messages")
            self._conn.execute("DELETE FROM conversations")
            self._conn.commit()

    def set_preference(self, key: str, value: object) -> None:
        clean_key = key.strip()
        if not clean_key:
            raise ValueError("Preference key must not be empty.")
        lowered = clean_key.lower()
        if any(frag in lowered for frag in _FORBIDDEN_PREFERENCE_FRAGMENTS):
            raise ValueError("Secrets or API keys must never be stored in SQLite preferences.")
        encoded = json.dumps(value, ensure_ascii=True)
        with self._lock:
            if self._closed:
                return
            self._conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (clean_key, encoded, self._now_iso()),
            )
            self._conn.commit()

    def get_preference(self, key: str, default: object = None) -> object:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM preferences WHERE key = ?",
                (key.strip(),),
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return default

    def append_audit_event(
        self,
        *,
        timestamp: str,
        task_id: str,
        capability: str,
        redacted_target: str,
        decision: str,
        result: str,
        actor: str,
        max_rows: int = 2000,
    ) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute(
                """
                INSERT INTO audit_events (timestamp, task_id, capability, redacted_target, decision, result, actor)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (timestamp, task_id, capability, redacted_target, decision, result, actor),
            )
            self._conn.execute(
                """
                DELETE FROM audit_events
                WHERE id NOT IN (
                    SELECT id FROM audit_events ORDER BY id DESC LIMIT ?
                )
                """,
                (max(10, int(max_rows)),),
            )
            self._conn.commit()

    def list_audit_events(self, limit: int = 100) -> list[dict[str, str]]:
        with self._lock:
            if self._closed:
                return []
            rows = self._conn.execute(
                """
                SELECT timestamp, task_id, capability, redacted_target, decision, result, actor
                FROM audit_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            {
                "timestamp": r["timestamp"],
                "task_id": r["task_id"],
                "capability": r["capability"],
                "redacted_target": r["redacted_target"],
                "decision": r["decision"],
                "result": r["result"],
                "actor": r["actor"],
            }
            for r in rows
        ]

    def clear_audit_events(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute("DELETE FROM audit_events")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()
