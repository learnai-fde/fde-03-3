"""Tests for stateful workflows, persistence, and HITL approval gates."""

from pathlib import Path
import pytest
from pydantic import ValidationError

from fde_03_3.schemas import ApprovalDecision, WorkflowState
from fde_03_3.workflow import (
    JsonStateStore,
    apply_approval_and_resume,
    start_or_pause_workflow,
)


def test_pauses_before_side_effect_and_resumes_on_approval(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    executed_actions: list[dict[str, object]] = []

    def execute_credit(payload: dict[str, object]) -> str:
        executed_actions.append(payload)
        return f"credited:{payload['invoice_id']}"

    paused = start_or_pause_workflow(
        store=store,
        run_id="run-101",
        workflow_name="freight_claim_credit",
        pending_action={"invoice_id": "INV-900", "amount_usd": 250.0},
        requires_approval_for_side_effect=True,
    )
    assert paused.status == "awaiting_approval"
    assert paused.side_effect_result is None
    assert executed_actions == []

    reloaded_store = JsonStateStore(tmp_path)
    decision = ApprovalDecision(
        run_id="run-101",
        approved=True,
        reviewer_id="ops_lead_01",
        reason="Verified carrier dispute evidence",
    )
    resumed = apply_approval_and_resume(reloaded_store, decision, execute_credit)
    assert resumed.status == "completed"
    assert resumed.side_effect_result == "credited:INV-900"
    assert "execute_side_effect" in resumed.completed_steps
    assert len(executed_actions) == 1


def test_rejection_halts_without_executing_side_effect(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    called = False

    def execute_credit(payload: dict[str, object]) -> str:
        nonlocal called
        called = True
        return "should_not_run"

    start_or_pause_workflow(
        store=store,
        run_id="run-102",
        workflow_name="freight_claim_credit",
        pending_action={"invoice_id": "INV-901", "amount_usd": 1200.0},
        requires_approval_for_side_effect=True,
    )

    decision = ApprovalDecision(
        run_id="run-102",
        approved=False,
        reviewer_id="finance_mgr_02",
        reason="Insufficient documentation for surcharge credit",
    )
    rejected = apply_approval_and_resume(store, decision, execute_credit)
    assert rejected.status == "rejected"
    assert rejected.side_effect_result is None
    assert called is False


def test_rejects_invalid_transition_and_boolean_step() -> None:
    with pytest.raises(ValidationError):
        ApprovalDecision(
            run_id="run-103",
            approved=True,
            reviewer_id="   ",
            reason="ok",
        )

    with pytest.raises(ValidationError):
        WorkflowState(
            run_id="run-103",
            workflow_name="test_wf",
            status="running",
            current_step=True,  # type: ignore[arg-type]
        )


def test_cannot_resume_already_completed_or_rejected_run(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    start_or_pause_workflow(
        store=store,
        run_id="run-104",
        workflow_name="carrier_reroute",
        pending_action={"shipment_id": "SHP-55"},
        requires_approval_for_side_effect=True,
    )
    apply_approval_and_resume(
        store,
        ApprovalDecision(
            run_id="run-104",
            approved=False,
            reviewer_id="ops_01",
            reason="Route locked",
        ),
        lambda payload: "noop",
    )

    with pytest.raises(ValueError, match="awaiting_approval"):
        apply_approval_and_resume(
            store,
            ApprovalDecision(
                run_id="run-104",
                approved=True,
                reviewer_id="ops_01",
                reason="Changed mind",
            ),
            lambda payload: "noop",
        )
