"""API shapes for the harness worklist."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

RunState = Literal["active", "finished", "interrupted"]
WorkState = Literal["to_do", "in_progress", "done", "left_for_handler"]


class NewRun(BaseModel):
    claim_ids: list[str]
    limit: Annotated[int, Field(ge=0, strict=True)]


class RunPlan(BaseModel):
    claim_ids: list[str]


class WorkItem(BaseModel):
    claim_id: str
    state: WorkState
    attempts: int
    outcome: str


class RunView(BaseModel):
    run_id: str
    state: RunState
    eligible: list[str]
    target: int
    items: list[WorkItem]


class NewAttempt(BaseModel):
    claim_id: str
    attempt_id: Annotated[str, Field(min_length=1)]


class FinishAttempt(BaseModel):
    failure: Annotated[str, Field(max_length=200)]
    reconcile_payment: bool


class AttemptView(BaseModel):
    attempt_id: str
    run_id: str
    claim_id: str
    state: Literal["active", "done", "failed", "attention", "interrupted"]
    outcome: str
