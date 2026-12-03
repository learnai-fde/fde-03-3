from pathlib import Path
from unittest.mock import Mock

from pydantic import ValidationError
import pytest

from fde_03_3.schemas import ApprovalDecision, WorkflowState
from fde_03_3.workflow import (
    JsonStateStore,
    apply_approval_and_resume,
    start_or_pause_workflow,
)


def make_decision(run_id: str, approved: bool) -> ApprovalDecision:
    return ApprovalDecision(
        run_id=run_id,
        approved=approved,
        reviewer_id="reviewer-01",
        reason="Reviewed against the claim policy",
    )


def test_workflow_pauses_and_persists_before_side_effect(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    handler = Mock(return_value="credit memo issued")

    state = start_or_pause_workflow(
        store,
        "claim-100",
        "freight_credit",
        {"claim_id": "C-100", "amount": 250},
        "claim-100-credit-v1",
    )

    assert state.status == "awaiting_approval"
    assert handler.call_count == 0
    assert store.load("claim-100").status == "awaiting_approval"


def test_approval_resumes_and_passes_stable_idempotency_key(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    handler = Mock(return_value="credit memo issued")
    start_or_pause_workflow(
        store,
        "claim-101",
        "freight_credit",
        {"claim_id": "C-101", "amount": 250},
        "claim-101-credit-v1",
    )

    state = apply_approval_and_resume(
        store,
        make_decision("claim-101", True),
        approval_verifier=lambda decision, workflow: True,
        side_effect_handler=handler,
    )

    assert state.status == "completed"
    handler.assert_called_once_with(
        {"claim_id": "C-101", "amount": 250},
        "claim-101-credit-v1",
    )
    assert store.load("claim-101").status == "completed"


def test_rejection_does_not_call_external_handler(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    handler = Mock(return_value="should not run")
    start_or_pause_workflow(
        store,
        "claim-102",
        "freight_credit",
        {"claim_id": "C-102", "amount": 250},
        "claim-102-credit-v1",
    )

    state = apply_approval_and_resume(
        store,
        make_decision("claim-102", False),
        approval_verifier=lambda decision, workflow: True,
        side_effect_handler=handler,
    )

    assert state.status == "rejected"
    handler.assert_not_called()


def test_failed_verification_blocks_execution(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    handler = Mock(return_value="must not run")
    start_or_pause_workflow(
        store,
        "claim-103",
        "freight_credit",
        {"claim_id": "C-103", "amount": 250},
        "claim-103-credit-v1",
    )

    with pytest.raises(PermissionError):
        apply_approval_and_resume(
            store,
            make_decision("claim-103", True),
            approval_verifier=lambda decision, workflow: "yes",
            side_effect_handler=handler,
        )

    handler.assert_not_called()


def test_blank_handler_result_marks_run_failed(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    state = start_or_pause_workflow(
        store,
        "claim-104",
        "freight_credit",
        {"claim_id": "C-104", "amount": 250},
        "claim-104-credit-v1",
    )

    state = apply_approval_and_resume(
        store,
        make_decision("claim-104", True),
        approval_verifier=lambda decision, workflow: True,
        side_effect_handler=lambda action, key: "   ",
    )

    assert state.status == "failed"
    assert "non-blank string" in state.error_message


def test_duplicate_run_id_is_rejected(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    args = (
        store,
        "claim-105",
        "freight_credit",
        {"claim_id": "C-105", "amount": 250},
        "claim-105-credit-v1",
    )
    start_or_pause_workflow(*args)

    with pytest.raises(ValueError, match="already exists"):
        start_or_pause_workflow(*args)


def test_unsafe_run_id_is_rejected(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path)
    with pytest.raises(ValueError):
        store.load("../outside")


def test_approval_required_workflow_cannot_complete_without_approval() -> None:
    with pytest.raises(ValidationError):
        WorkflowState(
            run_id="claim-106",
            workflow_name="freight_credit",
            status="completed",
            current_step=3,
            requires_approval_for_side_effect=True,
            idempotency_key="claim-106-credit-v1",
            pending_action={"claim_id": "C-106"},
            side_effect_result="credit memo issued",
        )
