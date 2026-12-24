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
