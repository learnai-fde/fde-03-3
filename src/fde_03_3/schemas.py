"""Strict Pydantic v2 schemas for stateful workflows and human-in-the-loop gates."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

WorkflowStatus = Literal[
    "running",
    "awaiting_approval",
    "rejected",
    "completed",
    "failed",
]


def _require_non_blank(value: str, field_name: str) -> str:
    """Reject empty or whitespace-only strings and trim surrounding whitespace."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be blank")
    return cleaned


class ApprovalDecision(BaseModel):
    """Human reviewer decision for a paused external side effect."""

    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: str = Field(min_length=1)
    approved: bool
    reviewer_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)

    @field_validator("run_id", "reviewer_id", "reason")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)


class WorkflowState(BaseModel):
    """Persisted state snapshot for a workflow run."""

    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: str = Field(min_length=1)
    workflow_name: str = Field(min_length=1)
    status: WorkflowStatus
    current_step: int = Field(ge=0)
    requires_approval_for_side_effect: bool = True
    pending_action: dict[str, Any] | None = None
    approval_decision: ApprovalDecision | None = None
    completed_steps: list[str] = Field(default_factory=list)
    side_effect_result: str | None = None
    error_message: str | None = None

    @field_validator("run_id", "workflow_name")
    @classmethod
    def _validate_identifiers(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("current_step")
    @classmethod
    def _validate_step_not_bool(cls, value: int) -> int:
        if isinstance(value, bool):
            raise ValueError("current_step must be an integer, not bool")
        return value

    @field_validator("completed_steps")
    @classmethod
    def _validate_completed_steps(cls, values: list[str]) -> list[str]:
        return [_require_non_blank(item, "completed_steps") for item in values]
