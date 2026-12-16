"""Local persistence, personal memory retrieval, and permission-aware universal search."""

from __future__ import annotations

from app.memory.personal_memory import (
    EmbeddingProvider,
    LocalHttpEmbeddingProvider,
    MemoryCategory,
    MemoryRecord,
    MemoryScope,
    PersonalMemoryService,
    RetrievedMemory,
)
from app.memory.storage import (
    ConversationRecord,
    LocalStorage,
    StoredMessageRecord,
    TaskRunRecord,
    default_database_path,
    summarize_title,
)
from app.memory.universal_search import SearchResultItem, SearchSource, UniversalSearchService

__all__ = [
    "ConversationRecord",
    "EmbeddingProvider",
    "LocalHttpEmbeddingProvider",
    "LocalStorage",
    "MemoryCategory",
    "MemoryRecord",
    "MemoryScope",
    "PersonalMemoryService",
    "RetrievedMemory",
    "SearchResultItem",
    "SearchSource",
    "StoredMessageRecord",
    "TaskRunRecord",
    "UniversalSearchService",
    "default_database_path",
    "summarize_title",
]
