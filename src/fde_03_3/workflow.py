"""Stateful workflow execution with JSON checkpointing and HITL approval gates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from fde_03_3.schemas import ApprovalDecision, WorkflowState, _require_non_blank

SideEffectHandler = Callable[[dict[str, Any]], str]


class JsonStateStore:
    """File-backed JSON store for persisting WorkflowState snapshots by run_id."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path_for(self, run_id: str) -> Path:
        clean_id = _require_non_blank(run_id, "run_id")
        return self.directory / f"{clean_id}.json"

    def save(self, state: WorkflowState) -> None:
        path = self._path_for(state.run_id)
        path.write_text(state.model_dump_json(indent=2), encoding="utf-8")

    def load(self, run_id: str) -> WorkflowState:
        path = self._path_for(run_id)
        if not path.exists():
            raise KeyError(f"Workflow run not found: {run_id}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        return WorkflowState.model_validate(raw)


def start_or_pause_workflow(
    store: JsonStateStore,
    run_id: str,
    workflow_name: str,
    pending_action: dict[str, Any],
    requires_approval_for_side_effect: bool = True,
    side_effect_handler: SideEffectHandler | None = None,
) -> WorkflowState:
    """Start a workflow run; pause before external side effects if approval is required."""
    clean_run_id = _require_non_blank(run_id, "run_id")
    clean_name = _require_non_blank(workflow_name, "workflow_name")
    if not pending_action:
        raise ValueError("pending_action must not be empty")

    state = WorkflowState(
        run_id=clean_run_id,
        workflow_name=clean_name,
        status="running",
        current_step=1,
        requires_approval_for_side_effect=requires_approval_for_side_effect,
        pending_action=dict(pending_action),
        completed_steps=["validate_request"],
    )

    if requires_approval_for_side_effect:
        state.status = "awaiting_approval"
        state.current_step = 2
        store.save(state)
        return state

    if side_effect_handler is None:
        raise ValueError("side_effect_handler is required when approval is not required")

    state.side_effect_result = side_effect_handler(dict(pending_action))
    state.completed_steps.append("execute_side_effect")
    state.current_step = 3
    state.status = "completed"
    store.save(state)
    return state


def apply_approval_and_resume(
    store: JsonStateStore,
    decision: ApprovalDecision,
    side_effect_handler: SideEffectHandler,
) -> WorkflowState:
    """Record a human approval or rejection decision and resume or halt the run."""
    state = store.load(decision.run_id)
    if decision.run_id != state.run_id:
        raise ValueError("Approval decision run_id does not match persisted run state")
    if state.status != "awaiting_approval":
        raise ValueError(
            f"Cannot apply decision when run status is '{state.status}'; expected 'awaiting_approval'"
        )
    if not state.pending_action:
        raise ValueError("Cannot resume workflow without a pending_action payload")

    state.approval_decision = decision

    if not decision.approved:
        state.status = "rejected"
        state.current_step += 1
        store.save(state)
        return state

    state.status = "running"
    state.side_effect_result = side_effect_handler(dict(state.pending_action))
    state.completed_steps.append("execute_side_effect")
    state.current_step += 1
    state.status = "completed"
    store.save(state)
    return state
