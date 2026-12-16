"""Local redacted audit logging with fail-closed enforcement."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from threading import Lock
from typing import Protocol

from app.core.contracts import Capability
from app.security.boundaries import redact_sensitive_text, redact_target


class AuditStorageError(RuntimeError):
    """Raised when required local auditing fails; callers must block sensitive actions."""


class AuditDecision(str, Enum):
    """Audit decision and outcome classifications."""

    DENIED = "denied"
    APPROVED = "approved"
    EXECUTED = "executed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    REVOKED = "revoked"
    EMERGENCY_STOPPED = "emergency_stopped"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """Structured local audit record excluding raw prompts, recordings, and secrets."""

    task_id: str
    capability: str
    redacted_target: str
    decision: AuditDecision
    result: str
    actor: str = "system"
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, str]:
        payload = asdict(self)
        payload["decision"] = self.decision.value
        return payload


class AuditSink(Protocol):
    """Destination interface for audit log persistence."""

    def write(self, event: AuditEvent) -> None:
        """Persist a single audit event or raise AuditStorageError."""


class InMemoryAuditSink:
    """Bounded in-memory audit sink suitable for tests and ephemeral diagnostics."""

    def __init__(self, max_events: int = 500) -> None:
        if max_events < 1:
            raise ValueError("max_events must be >= 1")
        self._events: deque[AuditEvent] = deque(maxlen=max_events)
        self._lock = Lock()

    def write(self, event: AuditEvent) -> None:
        with self._lock:
            self._events.append(event)

    def list_events(self) -> list[AuditEvent]:
        with self._lock:
            return list(self._events)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


class SqliteAuditSink:
    """Persists redacted AuditEvents to LocalStorage SQLite table."""

    def __init__(self, storage: object, max_rows: int = 2000) -> None:
        self._storage = storage
        self._max_rows = max_rows

    def write(self, event: AuditEvent) -> None:
        try:
            self._storage.append_audit_event(  # type: ignore[attr-defined]
                timestamp=event.timestamp,
                task_id=event.task_id,
                capability=event.capability,
                redacted_target=event.redacted_target,
                decision=event.decision.value,
                result=event.result,
                actor=event.actor,
                max_rows=self._max_rows,
            )
        except Exception as exc:
            raise AuditStorageError(f"SQLite audit write failed: {exc}") from exc


class CompositeAuditSink:
    """Writes every audit event to multiple sinks, failing closed if any fails."""

    def __init__(self, *sinks: AuditSink) -> None:
        self._sinks = list(sinks)

    def write(self, event: AuditEvent) -> None:
        for sink in self._sinks:
            sink.write(event)


class JsonlAuditSink:
    """Append-only local JSONL audit sink with bounded file line retention."""

    def __init__(self, path: Path, max_lines: int = 2000) -> None:
        self._path = path
        self._max_lines = max(1, max_lines)
        self._lock = Lock()

    def write(self, event: AuditEvent) -> None:
        serialized = json.dumps(event.to_dict(), ensure_ascii=True)
        try:
            with self._lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                existing: list[str] = []
                if self._path.exists():
                    existing = self._path.read_text(encoding="utf-8").splitlines()
                existing.append(serialized)
                if len(existing) > self._max_lines:
                    existing = existing[-self._max_lines :]
                self._path.write_text("\n".join(existing) + "\n", encoding="utf-8")
        except OSError as exc:
            raise AuditStorageError(f"Failed to persist audit event: {exc}") from exc


class AuditLogger:
    """Writes redacted security and permission events; fails closed on sink error."""

    def __init__(self, sink: AuditSink) -> None:
        self._sink = sink

    def record(
        self,
        *,
        task_id: str,
        capability: Capability | str,
        target: str,
        decision: AuditDecision,
        result: str,
        actor: str = "system",
    ) -> AuditEvent:
        cap_value = capability.value if isinstance(capability, Capability) else str(capability)
        event = AuditEvent(
            task_id=task_id.strip() or "unknown_task",
            capability=cap_value,
            redacted_target=redact_target(target),
            decision=decision,
            result=redact_sensitive_text(result.strip()),
            actor=actor.strip() or "system",
        )
        try:
            self._sink.write(event)
        except AuditStorageError:
            raise
        except Exception as exc:
            raise AuditStorageError(f"Unexpected audit sink error: {exc}") from exc
        return event
