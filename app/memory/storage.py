"""Local SQLite persistence for Orbit Chat history and non-secret preferences."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4


def harden_private_directory_acl(directory: Path) -> bool:
    """Restrict a user-private Orbit data folder on Windows to SYSTEM, Administrators, and current user."""
    if os.name != "nt":
        return False
    try:
        resolved = directory.resolve()
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.LPWSTR),
        ]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        advapi32.GetSecurityDescriptorDacl.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.BOOL),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.BOOL),
        ]
        advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
        advapi32.SetNamedSecurityInfoW.argtypes = [
            wintypes.LPWSTR,
            ctypes.c_int,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return False
        try:
            size = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            if not size.value:
                return False
            buf = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(token, 1, buf, size.value, ctypes.byref(size)):
                return False
            sid_ptr = ctypes.c_void_p.from_buffer_copy(buf.raw[: ctypes.sizeof(ctypes.c_void_p)])
            sid_str_ptr = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(sid_str_ptr)):
                return False
            try:
                user_sid = sid_str_ptr.value
            finally:
                kernel32.LocalFree(sid_str_ptr)
        finally:
            kernel32.CloseHandle(token)

        if not user_sid:
            return False
        sddl = f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{user_sid})"
        sd = ctypes.c_void_p()
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
            return False
        try:
            present = wintypes.BOOL()
            defaulted = wintypes.BOOL()
            dacl = ctypes.c_void_p()
            if not advapi32.GetSecurityDescriptorDacl(
                sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            ):
                return False
            # DACL_SECURITY_INFORMATION (0x00000004) | PROTECTED_DACL_SECURITY_INFORMATION (0x80000000)
            rc = advapi32.SetNamedSecurityInfoW(str(resolved), 1, 0x80000004, None, None, dacl, None)
            return rc == 0
        finally:
            kernel32.LocalFree(sd)
    except Exception:
        return False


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


@dataclass(frozen=True, slots=True)
class TaskRunRecord:
    """Persisted Pop task execution record (never stores screenshots)."""

    task_id: str
    instruction: str
    plan_steps: list[dict[str, object]]
    status: str
    autonomy_mode: str
    model_id: str
    approved_actions: list[str]
    completed_actions: list[str]
    error_summary: str
    duration_seconds: float
    final_result: str
    created_at: str
    updated_at: str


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
            if self._db_path == default_database_path():
                harden_private_directory_acl(self._db_path.parent)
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
            self._conn.execute("PRAGMA secure_delete = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
            self._conn.execute("PRAGMA temp_store = MEMORY;")
            self._conn.execute("PRAGMA cache_size = -4096;")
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

                CREATE TABLE IF NOT EXISTS task_runs (
                    task_id TEXT PRIMARY KEY,
                    instruction TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    autonomy_mode TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    approved_actions_json TEXT NOT NULL,
                    completed_actions_json TEXT NOT NULL,
                    error_summary TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    final_result TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_task_runs_updated
                    ON task_runs(updated_at DESC);

                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    keywords_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL DEFAULT '[]',
                    source_mode TEXT NOT NULL DEFAULT 'orbit_chat',
                    access_count INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    expires_at TEXT DEFAULT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_memories_cat_updated
                    ON memories(category, updated_at DESC);

                CREATE INDEX IF NOT EXISTS idx_memories_hash
                    ON memories(category, content_hash);

                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    source TEXT NOT NULL,
                    approved INTEGER NOT NULL DEFAULT 0,
                    trusted INTEGER NOT NULL DEFAULT 0,
                    definition_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    workflow_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    completed_steps_json TEXT NOT NULL,
                    variables_json TEXT NOT NULL,
                    error_summary TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_workflow_runs_started
                    ON workflow_runs(started_at DESC);

                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    schedule_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    frequency TEXT NOT NULL,
                    run_spec TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    approved INTEGER NOT NULL DEFAULT 0,
                    last_run_at TEXT DEFAULT NULL,
                    next_run_at TEXT DEFAULT NULL,
                    last_status TEXT NOT NULL DEFAULT 'idle',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS event_triggers (
                    trigger_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    trigger_type TEXT NOT NULL,
                    target_pattern TEXT NOT NULL,
                    workflow_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    approved INTEGER NOT NULL DEFAULT 0,
                    cooldown_seconds INTEGER NOT NULL DEFAULT 30,
                    last_fired_at TEXT DEFAULT NULL,
                    fire_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mcp_servers (
                    server_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    transport_type TEXT NOT NULL,
                    endpoint_or_command TEXT NOT NULL,
                    args_json TEXT NOT NULL DEFAULT '[]',
                    auth_vault_target TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 0,
                    approved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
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

    def save_task_run(
        self,
        *,
        task_id: str,
        instruction: str,
        plan_steps: list[dict[str, object]],
        status: str,
        autonomy_mode: str,
        model_id: str,
        approved_actions: list[str],
        completed_actions: list[str],
        error_summary: str,
        duration_seconds: float,
        final_result: str,
    ) -> None:
        now = self._now_iso()
        with self._lock:
            if self._closed:
                return
            self._conn.execute(
                """
                INSERT INTO task_runs (
                    task_id, instruction, plan_json, status, autonomy_mode, model_id,
                    approved_actions_json, completed_actions_json, error_summary,
                    duration_seconds, final_result, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    instruction = excluded.instruction,
                    plan_json = excluded.plan_json,
                    status = excluded.status,
                    autonomy_mode = excluded.autonomy_mode,
                    model_id = excluded.model_id,
                    approved_actions_json = excluded.approved_actions_json,
                    completed_actions_json = excluded.completed_actions_json,
                    error_summary = excluded.error_summary,
                    duration_seconds = excluded.duration_seconds,
                    final_result = excluded.final_result,
                    updated_at = excluded.updated_at
                """,
                (
                    task_id,
                    instruction,
                    json.dumps(plan_steps, ensure_ascii=True),
                    status,
                    autonomy_mode,
                    model_id,
                    json.dumps(approved_actions, ensure_ascii=True),
                    json.dumps(completed_actions, ensure_ascii=True),
                    error_summary,
                    float(duration_seconds),
                    final_result,
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def _row_to_task_run(self, r: sqlite3.Row) -> TaskRunRecord:
        return TaskRunRecord(
            task_id=r["task_id"],
            instruction=r["instruction"],
            plan_steps=json.loads(r["plan_json"]),
            status=r["status"],
            autonomy_mode=r["autonomy_mode"],
            model_id=r["model_id"],
            approved_actions=json.loads(r["approved_actions_json"]),
            completed_actions=json.loads(r["completed_actions_json"]),
            error_summary=r["error_summary"],
            duration_seconds=float(r["duration_seconds"]),
            final_result=r["final_result"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def list_task_runs(self, limit: int = 100) -> list[TaskRunRecord]:
        with self._lock:
            if self._closed:
                return []
            rows = self._conn.execute(
                "SELECT * FROM task_runs ORDER BY updated_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [self._row_to_task_run(r) for r in rows]

    def get_task_run(self, task_id: str) -> TaskRunRecord | None:
        with self._lock:
            if self._closed:
                return None
            row = self._conn.execute(
                "SELECT * FROM task_runs WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return self._row_to_task_run(row) if row is not None else None

    def delete_task_run(self, task_id: str) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute("DELETE FROM task_runs WHERE task_id = ?", (task_id,))
            self._conn.commit()

    def clear_task_runs(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute("DELETE FROM task_runs")
            self._conn.commit()

    def execute_query(self, sql: str, params: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            if self._closed:
                return []
            return self._conn.execute(sql, params).fetchall()

    def execute_write(self, sql: str, params: tuple[object, ...] = ()) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.execute(sql, params)
            self._conn.commit()

    def optimize(self) -> None:
        """Run lightweight SQLite WAL checkpoint and query planner optimization."""
        with self._lock:
            if self._closed:
                return
            self._conn.execute("PRAGMA optimize;")
            self._conn.execute("PRAGMA wal_checkpoint(PASSIVE);")

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
            self._conn.close()
