"""Local task scheduler and loop-protected event automation triggers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from threading import Lock
from typing import Callable, Mapping
from uuid import uuid4

from app.core.lifecycle import EmergencyStopController
from app.memory.storage import LocalStorage
from app.security.boundaries import SecurityBoundaryError
from app.workflows.engine import WorkflowEngine


class ScheduleFrequency(str, Enum):
    """Supported local schedule frequencies (runs while Orbit scheduler is active)."""

    ONCE = "once"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    INTERVAL_MINUTES = "interval_minutes"


class EventTriggerType(str, Enum):
    """Explicit user-configured automation triggers (never continuous whole-PC monitoring)."""

    STARTUP = "startup"
    APP_OPENED = "app_opened"
    FOLDER_FILE_CREATED = "folder_file_created"
    SCHEDULED_TIME = "scheduled_time"
    WORKFLOW_COMPLETED = "workflow_completed"


@dataclass(frozen=True, slots=True)
class ScheduledTaskRecord:
    """Persisted local scheduled task."""

    schedule_id: str
    name: str
    frequency: ScheduleFrequency
    run_spec: str
    action_type: str  # "workflow" | "reminder" | "open_app"
    payload: dict[str, object]
    enabled: bool
    approved: bool
    last_run_at: str | None
    next_run_at: str | None
    last_status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class EventTriggerRecord:
    """Persisted controlled event trigger."""

    trigger_id: str
    name: str
    trigger_type: EventTriggerType
    target_pattern: str
    workflow_id: str
    enabled: bool
    approved: bool
    cooldown_seconds: int
    last_fired_at: str | None
    fire_count: int
    created_at: str


MAX_TRIGGER_DEPTH = 3


class AutomationSchedulerService:
    """Local scheduler and loop-guarded event trigger runner requiring Orbit to be running."""

    def __init__(
        self,
        *,
        storage: LocalStorage,
        workflow_engine: WorkflowEngine,
        emergency_stop: EmergencyStopController,
        on_notification: Callable[[str, str], None] | None = None,
    ) -> None:
        self._storage = storage
        self._workflows = workflow_engine
        self._emergency_stop = emergency_stop
        self._on_notification = on_notification
        self._tick_lock = Lock()

    def set_notification_callback(self, cb: Callable[[str, str], None]) -> None:
        self._on_notification = cb

    def _notify(self, title: str, message: str) -> None:
        if self._on_notification is not None:
            try:
                self._on_notification(title, message)
            except Exception:
                pass

    # --- Scheduled Tasks ---
    def create_schedule(
        self,
        *,
        name: str,
        frequency: ScheduleFrequency,
        run_spec: str,
        action_type: str,
        payload: Mapping[str, object],
        next_run_at: datetime | None = None,
        approved: bool = False,
        enabled: bool = False,
    ) -> ScheduledTaskRecord:
        if enabled and not approved:
            raise SecurityBoundaryError(
                "Scheduled tasks require explicit user authorization before being enabled."
            )
        now = datetime.now(timezone.utc)
        sid = f"sched_{uuid4().hex[:10]}"
        nxt = next_run_at or self._compute_initial_next_run(frequency, run_spec, now)
        self._storage.execute_write(
            """
            INSERT INTO scheduled_tasks (
                schedule_id, name, frequency, run_spec, action_type, payload_json,
                enabled, approved, last_run_at, next_run_at, last_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, 'idle', ?, ?)
            """,
            (
                sid,
                name.strip(),
                frequency.value,
                run_spec.strip(),
                action_type.strip(),
                json.dumps(dict(payload), ensure_ascii=True),
                1 if (enabled and approved) else 0,
                1 if approved else 0,
                nxt.isoformat() if nxt else None,
                now.isoformat(),
                now.isoformat(),
            ),
        )
        rec = self.get_schedule(sid)
        assert rec is not None
        return rec

    def get_schedule(self, schedule_id: str) -> ScheduledTaskRecord | None:
        rows = self._storage.execute_query(
            "SELECT * FROM scheduled_tasks WHERE schedule_id = ?",
            (schedule_id,),
        )
        return self._row_to_schedule(rows[0]) if rows else None

    def list_schedules(self) -> list[ScheduledTaskRecord]:
        rows = self._storage.execute_query("SELECT * FROM scheduled_tasks ORDER BY created_at DESC")
        return [self._row_to_schedule(r) for r in rows]

    def set_schedule_enabled(self, schedule_id: str, *, enabled: bool, approved: bool | None = None) -> ScheduledTaskRecord | None:
        rec = self.get_schedule(schedule_id)
        if rec is None:
            return None
        new_approved = rec.approved if approved is None else bool(approved)
        if enabled and not new_approved:
            raise SecurityBoundaryError("Cannot enable an unapproved scheduled task.")
        now_iso = datetime.now(timezone.utc).isoformat()
        self._storage.execute_write(
            "UPDATE scheduled_tasks SET enabled = ?, approved = ?, updated_at = ? WHERE schedule_id = ?",
            (1 if enabled else 0, 1 if new_approved else 0, now_iso, schedule_id),
        )
        return self.get_schedule(schedule_id)

    def delete_schedule(self, schedule_id: str) -> None:
        self._storage.execute_write("DELETE FROM scheduled_tasks WHERE schedule_id = ?", (schedule_id,))

    def tick(self, *, now: datetime | None = None) -> list[dict[str, object]]:
        """Execute due approved+enabled schedules once without concurrent overlap."""
        if self._emergency_stop.is_engaged:
            return []
        if not self._tick_lock.acquire(blocking=False):
            return []
        try:
            ref_now = now or datetime.now(timezone.utc)
            results: list[dict[str, object]] = []
            for sched in self.list_schedules():
                if not (sched.enabled and sched.approved) or not sched.next_run_at:
                    continue
                due_at = datetime.fromisoformat(sched.next_run_at)
                if due_at > ref_now:
                    continue
                outcome = self._run_single_schedule(sched, ref_now)
                results.append(outcome)
            return results
        finally:
            self._tick_lock.release()

    def _run_single_schedule(self, sched: ScheduledTaskRecord, ref_now: datetime) -> dict[str, object]:
        status = "completed"
        detail = ""
        try:
            if sched.action_type == "workflow":
                wf_id = str(sched.payload.get("workflow_id") or "")
                variables = sched.payload.get("variables")
                wf_vars = variables if isinstance(variables, dict) else {}
                run = self._workflows.run_workflow(
                    wf_id,
                    variables=wf_vars,
                    session_id=f"sched_{sched.schedule_id}",
                )
                status = run.status
                detail = run.error_summary or f"Ran workflow '{run.workflow_name}'"
                if status == "completed":
                    self.emit_event(EventTriggerType.WORKFLOW_COMPLETED, target_value=wf_id)
            elif sched.action_type == "reminder":
                msg = str(sched.payload.get("message") or sched.name)
                self._notify(f"Orbit Reminder: {sched.name}", msg)
                detail = msg
            else:
                raise SecurityBoundaryError(f"Unsupported schedule action_type '{sched.action_type}'.")
        except Exception as exc:
            status = "failed"
            detail = str(exc)

        nxt = self._advance_next_run(sched.frequency, sched.run_spec, ref_now)
        still_enabled = 0 if sched.frequency == ScheduleFrequency.ONCE else (1 if sched.enabled else 0)
        self._storage.execute_write(
            """
            UPDATE scheduled_tasks
            SET last_run_at = ?, next_run_at = ?, last_status = ?, enabled = ?, updated_at = ?
            WHERE schedule_id = ?
            """,
            (
                ref_now.isoformat(),
                nxt.isoformat() if nxt else None,
                status,
                still_enabled,
                ref_now.isoformat(),
                sched.schedule_id,
            ),
        )
        if status == "completed" and sched.action_type == "workflow":
            self._notify(f"Scheduled Workflow Finished: {sched.name}", detail)
        return {"schedule_id": sched.schedule_id, "name": sched.name, "status": status, "detail": detail}

    @staticmethod
    def _compute_initial_next_run(freq: ScheduleFrequency, run_spec: str, now: datetime) -> datetime:
        if freq == ScheduleFrequency.INTERVAL_MINUTES:
            mins = max(1, int(run_spec or "60"))
            return now + timedelta(minutes=mins)
        try:
            parsed = datetime.fromisoformat(run_spec)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return now + timedelta(minutes=1)

    @staticmethod
    def _advance_next_run(freq: ScheduleFrequency, run_spec: str, ref_now: datetime) -> datetime | None:
        if freq == ScheduleFrequency.ONCE:
            return None
        if freq == ScheduleFrequency.DAILY:
            return ref_now + timedelta(days=1)
        if freq == ScheduleFrequency.WEEKLY:
            return ref_now + timedelta(days=7)
        if freq == ScheduleFrequency.MONTHLY:
            return ref_now + timedelta(days=30)
        mins = max(1, int(run_spec or "60"))
        return ref_now + timedelta(minutes=mins)

    # --- Event Triggers (Loop & Recursion Protected) ---
    def create_trigger(
        self,
        *,
        name: str,
        trigger_type: EventTriggerType,
        target_pattern: str,
        workflow_id: str,
        cooldown_seconds: int = 30,
        approved: bool = False,
        enabled: bool = False,
    ) -> EventTriggerRecord:
        if enabled and not approved:
            raise SecurityBoundaryError("Event triggers require explicit approval before being enabled.")
        tid = f"trig_{uuid4().hex[:10]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        self._storage.execute_write(
            """
            INSERT INTO event_triggers (
                trigger_id, name, trigger_type, target_pattern, workflow_id,
                enabled, approved, cooldown_seconds, last_fired_at, fire_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?)
            """,
            (
                tid,
                name.strip(),
                trigger_type.value,
                target_pattern.strip(),
                workflow_id.strip(),
                1 if (enabled and approved) else 0,
                1 if approved else 0,
                max(5, int(cooldown_seconds)),
                now_iso,
            ),
        )
        rec = self.get_trigger(tid)
        assert rec is not None
        return rec

    def get_trigger(self, trigger_id: str) -> EventTriggerRecord | None:
        rows = self._storage.execute_query(
            "SELECT * FROM event_triggers WHERE trigger_id = ?",
            (trigger_id,),
        )
        return self._row_to_trigger(rows[0]) if rows else None

    def list_triggers(self) -> list[EventTriggerRecord]:
        rows = self._storage.execute_query("SELECT * FROM event_triggers ORDER BY created_at DESC")
        return [self._row_to_trigger(r) for r in rows]

    def set_trigger_enabled(self, trigger_id: str, *, enabled: bool, approved: bool | None = None) -> EventTriggerRecord | None:
        rec = self.get_trigger(trigger_id)
        if rec is None:
            return None
        new_approved = rec.approved if approved is None else bool(approved)
        if enabled and not new_approved:
            raise SecurityBoundaryError("Cannot enable an unapproved event trigger.")
        self._storage.execute_write(
            "UPDATE event_triggers SET enabled = ?, approved = ? WHERE trigger_id = ?",
            (1 if enabled else 0, 1 if new_approved else 0, trigger_id),
        )
        return self.get_trigger(trigger_id)

    def delete_trigger(self, trigger_id: str) -> None:
        self._storage.execute_write("DELETE FROM event_triggers WHERE trigger_id = ?", (trigger_id,))

    def emit_event(
        self,
        trigger_type: EventTriggerType,
        *,
        target_value: str = "",
        depth: int = 0,
        visited_workflows: set[str] | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, object]]:
        """Fire matching approved triggers while blocking recursive loops and rapid re-triggers."""
        if self._emergency_stop.is_engaged or depth >= MAX_TRIGGER_DEPTH:
            return []

        visited = set(visited_workflows or set())
        ref_now = now or datetime.now(timezone.utc)
        fired: list[dict[str, object]] = []

        for trig in self.list_triggers():
            if not (trig.enabled and trig.approved):
                continue
            if trig.trigger_type != trigger_type:
                continue
            if trig.target_pattern and trig.target_pattern.lower() not in target_value.lower():
                continue
            if trig.workflow_id in visited:
                # Loop prevention: skip cyclic workflow chain
                continue
            if trig.last_fired_at:
                last_dt = datetime.fromisoformat(trig.last_fired_at)
                if (ref_now - last_dt).total_seconds() < trig.cooldown_seconds:
                    continue

            next_visited = visited | {trig.workflow_id}
            self._storage.execute_write(
                "UPDATE event_triggers SET last_fired_at = ?, fire_count = fire_count + 1 WHERE trigger_id = ?",
                (ref_now.isoformat(), trig.trigger_id),
            )
            try:
                run = self._workflows.run_workflow(
                    trig.workflow_id,
                    variables={"trigger_target": target_value},
                    session_id=f"trig_{trig.trigger_id}",
                )
                fired.append({"trigger_id": trig.trigger_id, "workflow_id": trig.workflow_id, "status": run.status})
                if run.status == "completed":
                    fired.extend(
                        self.emit_event(
                            EventTriggerType.WORKFLOW_COMPLETED,
                            target_value=trig.workflow_id,
                            depth=depth + 1,
                            visited_workflows=next_visited,
                            now=ref_now,
                        )
                    )
            except Exception as exc:
                fired.append({"trigger_id": trig.trigger_id, "workflow_id": trig.workflow_id, "status": "failed", "error": str(exc)})

        return fired

    @staticmethod
    def _row_to_schedule(r) -> ScheduledTaskRecord:  # noqa: ANN001
        return ScheduledTaskRecord(
            schedule_id=str(r["schedule_id"]),
            name=str(r["name"]),
            frequency=ScheduleFrequency(str(r["frequency"])),
            run_spec=str(r["run_spec"]),
            action_type=str(r["action_type"]),
            payload=json.loads(str(r["payload_json"])),
            enabled=bool(int(r["enabled"])),
            approved=bool(int(r["approved"])),
            last_run_at=str(r["last_run_at"]) if r["last_run_at"] else None,
            next_run_at=str(r["next_run_at"]) if r["next_run_at"] else None,
            last_status=str(r["last_status"]),
            created_at=str(r["created_at"]),
            updated_at=str(r["updated_at"]),
        )

    @staticmethod
    def _row_to_trigger(r) -> EventTriggerRecord:  # noqa: ANN001
        return EventTriggerRecord(
            trigger_id=str(r["trigger_id"]),
            name=str(r["name"]),
            trigger_type=EventTriggerType(str(r["trigger_type"])),
            target_pattern=str(r["target_pattern"]),
            workflow_id=str(r["workflow_id"]),
            enabled=bool(int(r["enabled"])),
            approved=bool(int(r["approved"])),
            cooldown_seconds=int(r["cooldown_seconds"]),
            last_fired_at=str(r["last_fired_at"]) if r["last_fired_at"] else None,
            fire_count=int(r["fire_count"]),
            created_at=str(r["created_at"]),
        )
