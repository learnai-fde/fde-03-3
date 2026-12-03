# fde-03-3: Stateful Workflows & Human-in-the-Loop

Reference implementation for **FDE Module 03.3 (Stateful Workflows & Human-in-the-Loop)**.

## What This Covers

- **Durable state snapshots:** Persists `WorkflowState` JSON records across process boundaries before executing external side effects.
- **Human-in-the-loop approval gates:** Pauses runs in `awaiting_approval`, records an explicit `ApprovalDecision`, executes the side effect only on approval, and transitions cleanly to `rejected` without side effects on rejection.
- **Strict validation & CI:** Enforces Pydantic v2 `extra="forbid"` and `strict=True` rules, verified with `pytest` and GitHub Actions.

## Setup & Running Tests

```bash
mkdir -p fde-03-3/src/fde_03_3 fde-03-3/tests fde-03-3/.github/workflows
cd fde-03-3
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
cp .env.example .env
python -m pytest -v
