"""Stateful workflow execution with JSON checkpointing and HITL gates."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Callable

from fde_03_3.schemas import ApprovalDecision, WorkflowState, _require_non_blank, _validate_run_id

SideEffectHandler = Callable[[dict[str, Any], str], str]
ApprovalVerifier = Callable[[ApprovalDecision, WorkflowState], bool]


def _require_handler_result(result: str) -> str:
    """Require a non-blank string result from the external side-effect handler."""
    if not isinstance(result, str) or not result.strip():
        raise ValueError("Side-effect handler must return a non-blank string")
    return result


class JsonStateStore:
    """Single-writer teaching store; not a multi-worker transactional database."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path_for(self, run_id: str) -> Path:
        return self.directory / f"{_validate_run_id(run_id)}.json"

    def save(self, state: WorkflowState) -> None:
        path = self._path_for(state.run_id)
        payload = state.model_dump_json(indent=2)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.directory,
                prefix=f".{state.run_id}.",
                suffix=".tmp",
                delete=False,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                temp_file.write(payload)
                temp_file.flush()
                os.fsync(temp_file.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()

    def load(self, run_id: str) -> WorkflowState:
        path = self._path_for(run_id)
        if not path.exists():
            raise KeyError(f"Workflow run not found: {run_id}")
        return WorkflowState.model_validate_json(path.read_text(encoding="utf-8"))


def start_or_pause_workflow(
    store: JsonStateStore,
    run_id: str,
    workflow_name: str,
    pending_action: dict[str, Any],
    idempotency_key: str,
    requires_approval_for_side_effect: bool = True,
    side_effect_handler: SideEffectHandler | None = None,
) -> WorkflowState:
    """Create a run and pause before a side effect unless approval is not required."""
    clean_run_id = _validate_run_id(run_id)
    clean_name = _require_non_blank(workflow_name, "workflow_name")
    clean_key = _require_non_blank(idempotency_key, "idempotency_key")
    if not pending_action:
        raise ValueError("pending_action must not be empty")
    try:
        store.load(clean_run_id)
    except KeyError:
        pass
    else:
        raise ValueError(f"Workflow run already exists: {clean_run_id}")

    state = WorkflowState(
        run_id=clean_run_id,
        workflow_name=clean_name,
        status="running",
        current_step=1,
        requires_approval_for_side_effect=requires_approval_for_side_effect,
        idempotency_key=clean_key,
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

    store.save(state)
    try:
        state.side_effect_result = _require_handler_result(
            side_effect_handler(dict(state.pending_action), state.idempotency_key)
        )
        state.completed_steps.append("execute_side_effect")
        state.current_step = 3
        state.status = "completed"
    except Exception as exc:
        state.error_message = f"{type(exc).__name__}: {exc}"
        state.status = "failed"
    store.save(state)
    return state


def apply_approval_and_resume(
    store: JsonStateStore,
    decision: ApprovalDecision,
    approval_verifier: ApprovalVerifier,
    side_effect_handler: SideEffectHandler,
) -> WorkflowState:
    """Verify, persist approval, then execute the side effect."""
    state = store.load(decision.run_id)
    if state.status != "awaiting_approval":
        raise ValueError(f"Cannot apply decision in state '{state.status}'")
    if state.pending_action is None:
        raise ValueError("Cannot resume without a pending_action payload")
    if approval_verifier(decision, state) is not True:
        raise PermissionError("Approval decision was not authenticated and authorized")

    # validate_assignment=True checks every field assignment immediately.
    # Build the decision + matching status together so the model validator
    # never sees an invalid intermediate state.
    state = WorkflowState.model_validate({
        **state.model_dump(),
        "approval_decision": decision,
        "status": "approved" if decision.approved else "rejected",
        "current_step": state.current_step + 1,
    })
    store.save(state)
    if not decision.approved:
        return state

    state.status = "running"
    store.save(state)  # Durable approval checkpoint before the external write.
    try:
        state.side_effect_result = _require_handler_result(
            side_effect_handler(dict(state.pending_action), state.idempotency_key)
        )
        state.completed_steps.append("execute_side_effect")
        state.current_step += 1
        state.status = "completed"
    except Exception as exc:
        state.error_message = f"{type(exc).__name__}: {exc}"
        state.status = "failed"
    store.save(state)
    return state
