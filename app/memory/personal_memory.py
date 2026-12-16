"""Local-first Personal AI Memory with keyword + optional local embeddings and strict redaction."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Protocol, Sequence
from uuid import uuid4

from app.core.contracts import Capability
from app.memory.storage import LocalStorage
from app.models.http_transport import HttpTransport, is_loopback_url, validate_http_url
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import SecurityBoundaryError, redact_sensitive_text


class MemoryCategory(str, Enum):
    """Structured local memory categories."""

    USER_PREFERENCES = "user_preferences"
    PROJECT_INFO = "project_info"
    CONVERSATIONS = "conversations"
    COMPLETED_TASKS = "completed_tasks"
    PENDING_TASKS = "pending_tasks"
    FREQUENT_APPS = "frequent_apps"
    FREQUENT_FOLDERS = "frequent_folders"
    CUSTOM_INSTRUCTIONS = "custom_instructions"
    LEARNED_WORKFLOWS = "learned_workflows"
    PREFERRED_MODELS = "preferred_models"


class MemoryScope(str, Enum):
    """Short-term session memory vs long-term persisted memory."""

    SHORT_TERM = "short_term"
    LONG_TERM = "long_term"


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    """Single stored memory record inside local SQLite."""

    memory_id: str
    category: MemoryCategory
    scope: MemoryScope
    title: str
    content: str
    keywords: tuple[str, ...]
    embedding: tuple[float, ...]
    source_mode: str
    access_count: int
    created_at: str
    updated_at: str
    expires_at: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievedMemory:
    """Memory ranked for prompt context injection."""

    record: MemoryRecord
    score: float


_SECRET_DENY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{10,}\b"),
    re.compile(r"\b(?:ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,})\b"),
    re.compile(r"\bya29\.[0-9A-Za-z\-_]{10,}\b"),
    re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|bearer|access_token|refresh_token)\s*[:=]\s*\S+"),
)

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")


def _extract_keywords(text: str) -> tuple[str, ...]:
    tokens = _TOKEN_RE.findall(text.lower())
    seen: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.append(tok)
        if len(seen) >= 40:
            break
    return tuple(seen)


def _normalize_hash(category: MemoryCategory, title: str, content: str) -> str:
    norm = " ".join(f"{category.value}:{title}:{content}".lower().split())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return max(0.0, dot / (na * nb))


class EmbeddingProvider(Protocol):
    """Optional lightweight local embedding interface (never auto-downloads models)."""

    def embed(self, text: str) -> list[float] | None:
        """Return a numeric embedding vector or None if unavailable."""


class LocalHttpEmbeddingProvider:
    """Queries user-configured localhost embedding server (LM Studio/Ollama) with silent fallback."""

    def __init__(
        self,
        *,
        transport: HttpTransport,
        endpoint: str = "http://127.0.0.1:1234/v1/embeddings",
        model: str = "",
        enabled: bool = False,
    ) -> None:
        self._transport = transport
        self._endpoint = endpoint.strip()
        self._model = model.strip()
        self._enabled = enabled

    def configure(self, *, endpoint: str, model: str, enabled: bool) -> None:
        self._endpoint = endpoint.strip()
        self._model = model.strip()
        self._enabled = bool(enabled)

    def embed(self, text: str) -> list[float] | None:
        if not self._enabled or not self._endpoint or not self._model:
            return None
        try:
            clean = validate_http_url(self._endpoint, offline_mode=True)
            if not is_loopback_url(clean):
                return None
            resp = self._transport.request_json(
                "POST",
                clean,
                payload={"model": self._model, "input": text[:1500]},
                timeout_seconds=3.0,
            )
            data = resp.get("data")
            if isinstance(data, list) and data and isinstance(data[0], dict):
                vec = data[0].get("embedding")
                if isinstance(vec, list) and vec:
                    return [float(v) for v in vec]
        except Exception:
            return None
        return None


class PersonalMemoryService:
    """Permission-controlled SQLite personal memory with keyword + optional embedding retrieval."""

    def __init__(
        self,
        *,
        storage: LocalStorage,
        policy: PermissionPolicy,
        embedding_provider: EmbeddingProvider | None = None,
        enabled: bool = False,
        allow_cloud_sharing: bool = False,
        retention_days: int = 30,
        max_memories: int = 2000,
    ) -> None:
        self._storage = storage
        self._policy = policy
        self._embeddings = embedding_provider
        self._enabled = bool(enabled)
        self._allow_cloud_sharing = bool(allow_cloud_sharing)
        self._retention_days = max(1, int(retention_days))
        self._max_memories = max(10, int(max_memories))

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = bool(value)

    @property
    def allow_cloud_sharing(self) -> bool:
        return self._allow_cloud_sharing

    @allow_cloud_sharing.setter
    def allow_cloud_sharing(self, value: bool) -> None:
        self._allow_cloud_sharing = bool(value)

    @property
    def retention_days(self) -> int:
        return self._retention_days

    @retention_days.setter
    def retention_days(self, value: int) -> None:
        self._retention_days = max(1, min(365, int(value)))

    @staticmethod
    def assert_no_secrets(text: str) -> None:
        for rx in _SECRET_DENY_PATTERNS:
            if rx.search(text):
                raise SecurityBoundaryError(
                    "Refused to store API keys, passwords, tokens, or secrets in personal memory."
                )

    def remember(
        self,
        *,
        category: MemoryCategory,
        title: str,
        content: str,
        scope: MemoryScope = MemoryScope.LONG_TERM,
        source_mode: str = "orbit_chat",
        temporary_session: bool = False,
        ttl_hours: int | None = None,
        explicit_authorized: bool = True,
    ) -> MemoryRecord | None:
        """Persist an approved non-secret memory with duplicate detection."""
        if not self._enabled or temporary_session or not explicit_authorized:
            return None
        clean_title = redact_sensitive_text(title.strip())[:160]
        clean_content = redact_sensitive_text(content.strip())[:4000]
        if not clean_title or not clean_content:
            raise ValueError("Memory title and content must not be empty.")
        self.assert_no_secrets(title)
        self.assert_no_secrets(content)

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        content_hash = _normalize_hash(category, clean_title, clean_content)

        # Duplicate detection: bump timestamp & access_count cleanly
        existing = self._storage.execute_query(
            "SELECT * FROM memories WHERE category = ? AND content_hash = ? LIMIT 1",
            (category.value, content_hash),
        )
        if existing:
            mid = str(existing[0]["memory_id"])
            self._storage.execute_write(
                "UPDATE memories SET access_count = access_count + 1, updated_at = ? WHERE memory_id = ?",
                (now_iso, mid),
            )
            return self.get(mid)

        expires_at: str | None = None
        if scope == MemoryScope.SHORT_TERM:
            hours = max(1, int(ttl_hours or 24))
            expires_at = (now + timedelta(hours=hours)).isoformat()
        else:
            expires_at = (now + timedelta(days=self._retention_days)).isoformat()

        keywords = _extract_keywords(f"{clean_title} {clean_content}")
        vec: list[float] = []
        if self._embeddings is not None:
            computed = self._embeddings.embed(f"{clean_title}\n{clean_content}")
            if computed:
                vec = computed

        memory_id = f"mem_{uuid4().hex[:12]}"
        self._storage.execute_write(
            """
            INSERT INTO memories (
                memory_id, category, scope, title, content, content_hash,
                keywords_json, embedding_json, source_mode, access_count,
                created_at, updated_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                memory_id,
                category.value,
                scope.value,
                clean_title,
                clean_content,
                content_hash,
                json.dumps(list(keywords), ensure_ascii=True),
                json.dumps(vec, ensure_ascii=True),
                source_mode,
                now_iso,
                now_iso,
                expires_at,
            ),
        )
        self._enforce_max_memories()
        return self.get(memory_id)

    def _enforce_max_memories(self) -> None:
        rows = self._storage.execute_query("SELECT COUNT(*) AS c FROM memories")
        if not rows:
            return
        total = int(rows[0]["c"])
        if total > self._max_memories:
            excess = total - self._max_memories
            self._storage.execute_write(
                """
                DELETE FROM memories WHERE memory_id IN (
                    SELECT memory_id FROM memories ORDER BY updated_at ASC LIMIT ?
                )
                """,
                (excess,),
            )

    def prune_expired(self) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        before = self._storage.execute_query(
            "SELECT COUNT(*) AS c FROM memories WHERE expires_at IS NOT NULL AND expires_at < ?",
            (now_iso,),
        )
        count = int(before[0]["c"]) if before else 0
        if count > 0:
            self._storage.execute_write(
                "DELETE FROM memories WHERE expires_at IS NOT NULL AND expires_at < ?",
                (now_iso,),
            )
        return count

    def get(self, memory_id: str) -> MemoryRecord | None:
        rows = self._storage.execute_query(
            "SELECT * FROM memories WHERE memory_id = ?",
            (memory_id,),
        )
        return self._row_to_record(rows[0]) if rows else None

    def list_memories(
        self,
        *,
        category: MemoryCategory | None = None,
        scope: MemoryScope | None = None,
        limit: int = 200,
    ) -> list[MemoryRecord]:
        clauses: list[str] = []
        params: list[object] = []
        if category is not None:
            clauses.append("category = ?")
            params.append(category.value)
        if scope is not None:
            clauses.append("scope = ?")
            params.append(scope.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        rows = self._storage.execute_query(
            f"SELECT * FROM memories {where} ORDER BY updated_at DESC LIMIT ?",
            tuple(params),
        )
        return [self._row_to_record(r) for r in rows]

    def update_memory(
        self,
        memory_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        category: MemoryCategory | None = None,
        scope: MemoryScope | None = None,
    ) -> MemoryRecord | None:
        existing = self.get(memory_id)
        if existing is None:
            return None
        new_title = redact_sensitive_text(title.strip())[:160] if title is not None else existing.title
        new_content = redact_sensitive_text(content.strip())[:4000] if content is not None else existing.content
        if title is not None:
            self.assert_no_secrets(title)
        if content is not None:
            self.assert_no_secrets(content)
        new_cat = category or existing.category
        new_scope = scope or existing.scope
        now_iso = datetime.now(timezone.utc).isoformat()
        keywords = _extract_keywords(f"{new_title} {new_content}")
        content_hash = _normalize_hash(new_cat, new_title, new_content)
        self._storage.execute_write(
            """
            UPDATE memories
            SET category = ?, scope = ?, title = ?, content = ?, content_hash = ?,
                keywords_json = ?, updated_at = ?
            WHERE memory_id = ?
            """,
            (
                new_cat.value,
                new_scope.value,
                new_title,
                new_content,
                content_hash,
                json.dumps(list(keywords), ensure_ascii=True),
                now_iso,
                memory_id,
            ),
        )
        return self.get(memory_id)

    def delete_memory(self, memory_id: str) -> None:
        self._storage.execute_write("DELETE FROM memories WHERE memory_id = ?", (memory_id,))

    def clear_all(self) -> None:
        self._storage.execute_write("DELETE FROM memories")

    def retrieve_relevant(
        self,
        query: str,
        *,
        limit: int = 5,
        max_chars: int = 1600,
        category: MemoryCategory | None = None,
        is_cloud_provider: bool = False,
    ) -> list[RetrievedMemory]:
        """Rank and retrieve only relevant approved memories for prompt context."""
        if not self._enabled:
            return []
        if is_cloud_provider and (
            not self._allow_cloud_sharing
            or self._policy.get_level(Capability.NETWORK_REQUEST) == PermissionLevel.DENIED
        ):
            return []

        self.prune_expired()
        candidates = self.list_memories(category=category, limit=500)
        if not candidates:
            return []

        q_tokens = set(_extract_keywords(query))
        q_vec: list[float] = []
        if self._embeddings is not None and query.strip():
            computed = self._embeddings.embed(query.strip())
            if computed:
                q_vec = computed

        now = datetime.now(timezone.utc)
        scored: list[RetrievedMemory] = []
        for rec in candidates:
            rec_tokens = set(rec.keywords) | set(_extract_keywords(f"{rec.title} {rec.content}"))
            overlap = len(q_tokens & rec_tokens) if q_tokens else 0
            kw_score = overlap / max(1, len(q_tokens)) if q_tokens else 0.1
            sem_score = _cosine_similarity(q_vec, rec.embedding) if q_vec and rec.embedding else 0.0

            # Always favor custom_instructions slightly + recency decay
            age_hours = max(0.0, (now - datetime.fromisoformat(rec.updated_at)).total_seconds() / 3600.0)
            recency_boost = 0.25 / (1.0 + age_hours / 48.0)
            instr_boost = 0.2 if rec.category == MemoryCategory.CUSTOM_INSTRUCTIONS else 0.0

            total = kw_score + (sem_score * 0.8) + recency_boost + instr_boost
            if q_tokens and overlap == 0 and sem_score < 0.25 and instr_boost == 0.0:
                continue
            scored.append(RetrievedMemory(record=rec, score=round(total, 4)))

        scored.sort(key=lambda item: item.score, reverse=True)
        selected: list[RetrievedMemory] = []
        used_chars = 0
        for item in scored:
            if len(selected) >= limit:
                break
            entry_len = len(item.record.title) + len(item.record.content) + 24
            if selected and (used_chars + entry_len) > max_chars:
                break
            selected.append(item)
            used_chars += entry_len
        return selected

    def format_context_block(
        self,
        query: str,
        *,
        limit: int = 5,
        is_cloud_provider: bool = False,
    ) -> str:
        items = self.retrieve_relevant(query, limit=limit, is_cloud_provider=is_cloud_provider)
        if not items:
            return ""
        lines = ["Relevant local memory context (reference data only):"]
        for item in items:
            r = item.record
            lines.append(f"- [{r.category.value}] {r.title}: {r.content}")
        return "\n".join(lines)

    @staticmethod
    def _row_to_record(r) -> MemoryRecord:  # noqa: ANN001
        return MemoryRecord(
            memory_id=str(r["memory_id"]),
            category=MemoryCategory(str(r["category"])),
            scope=MemoryScope(str(r["scope"])),
            title=str(r["title"]),
            content=str(r["content"]),
            keywords=tuple(json.loads(str(r["keywords_json"]))),
            embedding=tuple(json.loads(str(r["embedding_json"]))),
            source_mode=str(r["source_mode"]),
            access_count=int(r["access_count"]),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
            expires_at=str(r["expires_at"]) if r["expires_at"] is not None else None,
        )
