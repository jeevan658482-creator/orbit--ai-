"""Reusable workflow persistence, AI draft generation, validation, and brokered execution."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from threading import Event
from typing import Callable, Mapping
from uuid import uuid4

from app.agent.capabilities import DetailedModelCapabilities
from app.agent.planner import AITaskPlanner, PlanningTelemetry
from app.agent.understanding import ObjectiveAnalyzer
from app.automation.executor import BrokeredToolExecutor
from app.core.contracts import AssistantMode, CancellationToken
from app.core.lifecycle import EmergencyStopController
from app.memory.storage import LocalStorage
from app.models.contracts import ModelDescriptor, ModelGenerationConfig
from app.security.boundaries import SecurityBoundaryError
from app.workflows.models import (
    WorkflowDefinition,
    WorkflowRunResult,
    WorkflowSource,
    WorkflowStep,
    WorkflowValidationResult,
    WorkflowValidator,
    substitute_variables,
)


class WorkflowEngine:
    """Manages reusable JSON workflows and executes every step via BrokeredToolExecutor."""

    def __init__(
        self,
        *,
        storage: LocalStorage,
        tool_executor: BrokeredToolExecutor,
        emergency_stop: EmergencyStopController,
        ai_planner: AITaskPlanner | None = None,
    ) -> None:
        self._storage = storage
        self._executor = tool_executor
        self._emergency_stop = emergency_stop
        self._planner = ai_planner
        self._validator = WorkflowValidator(tool_executor.registry)

    def validate(
        self,
        workflow: WorkflowDefinition,
        *,
        variables: Mapping[str, object] | None = None,
    ) -> WorkflowValidationResult:
        return self._validator.validate(workflow, runtime_variables=variables)

    def save_workflow(self, workflow: WorkflowDefinition, *, approve: bool | None = None) -> WorkflowDefinition:
        val = self.validate(workflow)
        if not val.valid:
            raise SecurityBoundaryError("; ".join(val.errors))
        now = datetime.now(timezone.utc).isoformat()
        approved = workflow.approved if approve is None else bool(approve)
        final_wf = WorkflowDefinition(
            workflow_id=workflow.workflow_id,
            name=workflow.name,
            description=workflow.description,
            source=workflow.source,
            approved=approved,
            trusted=workflow.trusted or approved,
            variables=dict(workflow.variables),
            steps=workflow.steps,
            created_at=workflow.created_at,
            updated_at=now,
        )
        self._storage.execute_write(
            """
            INSERT INTO workflows (
                workflow_id, name, description, source, approved, trusted, definition_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(workflow_id) DO UPDATE SET
                name = excluded.name,
                description = excluded.description,
                source = excluded.source,
                approved = excluded.approved,
                trusted = excluded.trusted,
                definition_json = excluded.definition_json,
                updated_at = excluded.updated_at
            """,
            (
                final_wf.workflow_id,
                final_wf.name,
                final_wf.description,
                final_wf.source.value,
                1 if final_wf.approved else 0,
                1 if final_wf.trusted else 0,
                final_wf.to_json(),
                final_wf.created_at,
                final_wf.updated_at,
            ),
        )
        return final_wf

    def get_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        rows = self._storage.execute_query(
            "SELECT * FROM workflows WHERE workflow_id = ?",
            (workflow_id,),
        )
        if not rows:
            return None
        row = rows[0]
        data = json.loads(str(row["definition_json"]))
        data["approved"] = bool(int(row["approved"]))
        data["trusted"] = bool(int(row["trusted"]))
        return WorkflowDefinition.from_dict(data)

    def list_workflows(self) -> list[WorkflowDefinition]:
        rows = self._storage.execute_query(
            "SELECT * FROM workflows ORDER BY updated_at DESC"
        )
        out: list[WorkflowDefinition] = []
        for row in rows:
            data = json.loads(str(row["definition_json"]))
            data["approved"] = bool(int(row["approved"]))
            data["trusted"] = bool(int(row["trusted"]))
            out.append(WorkflowDefinition.from_dict(data))
        return out

    def approve_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        wf = self.get_workflow(workflow_id)
        if wf is None:
            return None
        val = self.validate(wf)
        if not val.valid:
            raise SecurityBoundaryError("; ".join(val.errors))
        return self.save_workflow(wf, approve=True)

    def duplicate_workflow(self, workflow_id: str, *, new_name: str | None = None) -> WorkflowDefinition | None:
        wf = self.get_workflow(workflow_id)
        if wf is None:
            return None
        copy = WorkflowDefinition(
            workflow_id=f"wf_{uuid4().hex[:10]}",
            name=(new_name or f"{wf.name} (Copy)").strip(),
            description=wf.description,
            source=wf.source,
            approved=wf.approved,
            trusted=wf.trusted,
            variables=dict(wf.variables),
            steps=wf.steps,
        )
        return self.save_workflow(copy)

    def rename_workflow(self, workflow_id: str, new_name: str) -> WorkflowDefinition | None:
        wf = self.get_workflow(workflow_id)
        if wf is None:
            return None
        renamed = WorkflowDefinition(
            workflow_id=wf.workflow_id,
            name=new_name.strip(),
            description=wf.description,
            source=wf.source,
            approved=wf.approved,
            trusted=wf.trusted,
            variables=dict(wf.variables),
            steps=wf.steps,
            created_at=wf.created_at,
        )
        return self.save_workflow(renamed)

    def delete_workflow(self, workflow_id: str) -> None:
        self._storage.execute_write("DELETE FROM workflows WHERE workflow_id = ?", (workflow_id,))

    def export_workflow_json(self, workflow_id: str) -> str:
        wf = self.get_workflow(workflow_id)
        if wf is None:
            raise FileNotFoundError(f"Workflow '{workflow_id}' not found.")
        return wf.to_json()

    def import_workflow_json(self, raw_json: str) -> WorkflowDefinition:
        """Import JSON strictly as untrusted & unapproved until validated and approved by user."""
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise SecurityBoundaryError(f"Invalid workflow JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise SecurityBoundaryError("Workflow JSON must be an object.")
        wf = WorkflowDefinition.from_dict(data, force_untrusted=True)
        # Always generate fresh local workflow_id on import unless explicitly unique
        wf = WorkflowDefinition(
            workflow_id=f"wf_{uuid4().hex[:10]}",
            name=wf.name,
            description=wf.description,
            source=WorkflowSource.IMPORTED,
            approved=False,
            trusted=False,
            variables=dict(wf.variables),
            steps=wf.steps,
        )
        return self.save_workflow(wf, approve=False)

    def generate_workflow_draft(
        self,
        *,
        name: str,
        instruction: str,
        model_config: ModelGenerationConfig,
        model_descriptor: ModelDescriptor | None = None,
    ) -> WorkflowDefinition:
        """Use AITaskPlanner to propose a validated, unapproved AI workflow draft."""
        if self._planner is None:
            raise RuntimeError("AI planner is not configured for workflow generation.")
        from app.agent.capabilities import detect_detailed_capabilities

        analyzer = ObjectiveAnalyzer()
        objective = analyzer.analyze(instruction)
        caps: DetailedModelCapabilities = detect_detailed_capabilities(
            provider_id=model_config.provider_id,
            model_id=model_config.model,
            descriptor=model_descriptor,
        )
        plan = self._planner.create_plan(
            objective,
            capabilities=caps,
            telemetry=PlanningTelemetry(),
        )
        steps = tuple(
            WorkflowStep(
                step_id=s.step_id,
                title=s.title,
                tool_name=s.tool_name,
                arguments=dict(s.arguments),
                expected_outcome=s.expected_outcome,
            )
            for s in plan.steps
        )
        draft = WorkflowDefinition(
            workflow_id=f"wf_{uuid4().hex[:10]}",
            name=name.strip() or instruction[:48],
            description=plan.reasoning_summary or instruction,
            source=WorkflowSource.AI_DRAFT,
            approved=False,
            trusted=True,
            steps=steps,
        )
        return self.save_workflow(draft, approve=False)

    def run_workflow(
        self,
        workflow_id: str,
        *,
        variables: Mapping[str, object] | None = None,
        dry_run: bool = False,
        session_id: str = "workflow_session",
        pause_event: Event | None = None,
        cancellation_token: CancellationToken | None = None,
        on_step: Callable[[int, str], None] | None = None,
    ) -> WorkflowRunResult:
        """Execute an approved, validated workflow step-by-step through BrokeredToolExecutor."""
        started_iso = datetime.now(timezone.utc).isoformat()
        t0 = time.monotonic()
        run_id = f"wfr_{uuid4().hex[:10]}"
        wf = self.get_workflow(workflow_id)
        if wf is None:
            raise FileNotFoundError(f"Workflow '{workflow_id}' not found.")

        if not wf.approved or not wf.trusted:
            raise SecurityBoundaryError(
                f"Workflow '{wf.name}' must be reviewed and explicitly approved before execution."
            )

        runtime_vars: dict[str, object] = dict(wf.variables)
        if variables:
            runtime_vars.update(variables)

        val = self.validate(wf, variables=runtime_vars)
        if not val.valid:
            raise SecurityBoundaryError("; ".join(val.errors))

        token = cancellation_token or CancellationToken(run_id)
        completed_steps: list[str] = []
        status = "completed"
        error_summary = ""

        for idx, step in enumerate(wf.steps):
            while pause_event is not None and not pause_event.is_set():
                if self._emergency_stop.is_engaged or token.is_cancelled:
                    break
                time.sleep(0.05)

            if self._emergency_stop.is_engaged:
                status = "emergency_stopped"
                error_summary = "Emergency stop engaged during workflow execution."
                break
            if token.is_cancelled:
                status = "cancelled"
                error_summary = token.reason or "Workflow cancelled by user."
                break

            if step.condition is not None and not step.condition.evaluate(runtime_vars):
                completed_steps.append(f"{step.step_id}:skipped")
                if on_step is not None:
                    on_step(idx, f"Skipped '{step.title}' (condition false)")
                continue

            resolved_args = substitute_variables(step.arguments, runtime_vars)
            assert isinstance(resolved_args, dict)

            if dry_run:
                _spec, _preview = self._executor.preview_action(step.tool_name, resolved_args)
                completed_steps.append(f"{step.step_id}:dry_run_ok")
                if on_step is not None:
                    on_step(idx, f"[Dry-Run] Validated '{step.title}'")
                continue

            step_ok = False
            last_err = ""
            attempts = 1 + max(0, step.max_retries)
            for _attempt in range(attempts):
                res = self._executor.execute(
                    mode=AssistantMode.POP,
                    tool_name=step.tool_name,
                    arguments=resolved_args,
                    task_id=run_id,
                    session_id=session_id,
                    cancellation_token=token,
                )
                if res.ok:
                    step_ok = True
                    if step.capture_var:
                        runtime_vars[step.capture_var] = res.data
                    break
                last_err = res.error or "Execution failed"
                if "denied" in last_err.lower() or "emergency" in last_err.lower():
                    break

            if not step_ok:
                status = "failed"
                error_summary = f"Step '{step.title}' failed: {last_err}"
                break

            completed_steps.append(step.step_id)
            if on_step is not None:
                on_step(idx, f"Completed '{step.title}'")

        finished_iso = datetime.now(timezone.utc).isoformat()
        duration = round(time.monotonic() - t0, 3)
        result = WorkflowRunResult(
            run_id=run_id,
            workflow_id=wf.workflow_id,
            workflow_name=wf.name,
            status=status,
            dry_run=dry_run,
            completed_steps=tuple(completed_steps),
            variables=runtime_vars,
            error_summary=error_summary,
            duration_seconds=duration,
            started_at=started_iso,
            finished_at=finished_iso,
        )
        self._persist_run(result)
        return result

    def _persist_run(self, res: WorkflowRunResult) -> None:
        self._storage.execute_write(
            """
            INSERT INTO workflow_runs (
                run_id, workflow_id, workflow_name, status, dry_run,
                completed_steps_json, variables_json, error_summary,
                duration_seconds, started_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                res.run_id,
                res.workflow_id,
                res.workflow_name,
                res.status,
                1 if res.dry_run else 0,
                json.dumps(list(res.completed_steps), ensure_ascii=True),
                json.dumps({k: str(v)[:300] for k, v in res.variables.items()}, ensure_ascii=True),
                res.error_summary,
                res.duration_seconds,
                res.started_at,
                res.finished_at,
            ),
        )

    def list_runs(self, limit: int = 50) -> list[dict[str, object]]:
        rows = self._storage.execute_query(
            "SELECT * FROM workflow_runs ORDER BY started_at DESC LIMIT ?",
            (max(1, int(limit)),),
        )
        return [
            {
                "run_id": str(r["run_id"]),
                "workflow_id": str(r["workflow_id"]),
                "workflow_name": str(r["workflow_name"]),
                "status": str(r["status"]),
                "dry_run": bool(int(r["dry_run"])),
                "completed_steps": json.loads(str(r["completed_steps_json"])),
                "error_summary": str(r["error_summary"]),
                "duration_seconds": float(r["duration_seconds"]),
                "started_at": str(r["started_at"]),
            }
            for r in rows
        ]
