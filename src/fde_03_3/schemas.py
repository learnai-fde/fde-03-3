"""Strict Pydantic v2 schemas for stateful workflows and HITL gates."""
from __future__ import annotations

import re
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

WorkflowStatus = Literal[
    "running",
    "awaiting_approval",
    "approved",
    "rejected",
    "completed",
    "failed",
]


def _require_non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be blank")
    return cleaned


def _validate_run_id(value: str) -> str:
    clean_id = _require_non_blank(value, "run_id")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", clean_id):
        raise ValueError("run_id may contain only letters, numbers, '_' and '-' (max 80)")
    return clean_id


class ApprovalDecision(BaseModel):
    """Decision data; trust is established by an injected verifier, not this model."""

    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: str = Field(min_length=1)
    approved: bool
    reviewer_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)

    @field_validator("run_id")
    @classmethod
    def validate_run_id(cls, value: str) -> str:
        return _validate_run_id(value)

    @field_validator("reviewer_id", "reason")
    @classmethod
    def validate_text(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)


class WorkflowState(BaseModel):
    """Persisted state snapshot for one workflow run."""

    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True)

    run_id: str = Field(min_length=1)
    workflow_name: str = Field(min_length=1)
    status: WorkflowStatus
    current_step: int = Field(ge=0)
    requires_approval_for_side_effect: bool = True
    idempotency_key: str = Field(min_length=1)
    pending_action: dict[str, Any] | None = None
    approval_decision: ApprovalDecision | None = None
    completed_steps: list[str] = Field(default_factory=list)
    side_effect_result: str | None = None
    error_message: str | None = None

    @field_validator("run_id")
    @classmethod
    def validate_run_id(cls, value: str) -> str:
        return _validate_run_id(value)

    @field_validator("workflow_name", "idempotency_key")
    @classmethod
    def validate_text(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("current_step")
    @classmethod
    def reject_bool_step(cls, value: int) -> int:
        if isinstance(value, bool):
            raise ValueError("current_step must be an integer, not bool")
        return value

    @field_validator("completed_steps")
    @classmethod
    def validate_completed_steps(cls, values: list[str]) -> list[str]:
        return [_require_non_blank(item, "completed_steps") for item in values]

    @model_validator(mode="after")
    def validate_state_invariants(self) -> "WorkflowState":
        if self.status == "awaiting_approval":
            if not self.requires_approval_for_side_effect:
                raise ValueError("awaiting_approval requires approval to be enabled")
            if not self.pending_action or self.approval_decision is not None:
                raise ValueError(
                    "awaiting_approval requires a non-empty pending_action and no decision"
                )
        elif self.status == "approved":
            if not self.requires_approval_for_side_effect:
                raise ValueError("approved requires approval to be enabled")
            if (
                not self.pending_action
                or self.approval_decision is None
                or not self.approval_decision.approved
            ):
                raise ValueError(
                    "approved requires a non-empty pending_action and an approved decision"
                )
        elif self.status == "rejected":
            if not self.requires_approval_for_side_effect:
                raise ValueError("rejected requires approval to be enabled")
            if self.approval_decision is None or self.approval_decision.approved:
                raise ValueError("rejected requires a rejected decision")
        elif self.status == "completed":
            if self.side_effect_result is None or not self.side_effect_result.strip():
                raise ValueError("completed requires a non-blank side_effect_result")
            if self.requires_approval_for_side_effect and (
                self.approval_decision is None or not self.approval_decision.approved
            ):
                raise ValueError("completed requires an approved decision")
        elif self.status == "failed":
            if self.error_message is None or not self.error_message.strip():
                raise ValueError("failed requires a non-blank error_message")
        if self.approval_decision and self.approval_decision.run_id != self.run_id:
            raise ValueError("approval decision run_id must match workflow run_id")
        return self
