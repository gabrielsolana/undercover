"""HTTP interface for queue runs."""

from fastapi import APIRouter

from backend import harness
from backend.db import Db, transaction
from backend.run_models import (
    AttemptView,
    FinishAttempt,
    NewAttempt,
    NewRun,
    RunPlan,
    RunView,
)

router = APIRouter(prefix="/api/runs")


@router.post("", operation_id="create_run")
def create_run(request: NewRun, db: Db) -> RunView:
    """Start a run on waiting claims."""
    return harness.create(db, request)


@router.get("/latest", operation_id="latest_run")
def latest_run(db: Db) -> RunView | None:
    """Return the active run or the most recent terminal run."""
    row = db.execute(
        "SELECT * FROM runs ORDER BY (state = 'active') DESC, rowid DESC LIMIT 1"
    ).fetchone()
    return harness.view(db, row) if row else None


@router.get("/{run_id}", operation_id="get_run")
def get_run(run_id: str, db: Db) -> RunView:
    """Read one run and its to-do list."""
    return harness.view(db, harness.get_run(db, run_id))


@router.put("/{run_id}/plan", operation_id="publish_plan")
def publish_plan(run_id: str, plan: RunPlan, db: Db) -> RunView:
    """Publish the ordered plan for the run."""
    return harness.publish(db, run_id, plan)


@router.post("/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: str, db: Db) -> RunView:
    """Finish a run when its worklist is covered."""
    return harness.finish(db, run_id)


@router.post("/{run_id}/interrupt", operation_id="interrupt_run")
def interrupt_run(run_id: str, result: FinishAttempt, db: Db) -> RunView:
    """Stop the run when the model provider cannot continue."""
    return harness.interrupt(db, run_id, result)


@router.post("/{run_id}/heartbeat", operation_id="renew_run")
def renew_run(run_id: str, db: Db) -> dict[str, str]:
    """Renew the active run lease while the controller is working."""
    with transaction(db):
        harness.active(db, run_id)
    return {"state": "active"}


@router.post("/{run_id}/attempts", operation_id="start_attempt")
def start_attempt(run_id: str, request: NewAttempt, db: Db) -> AttemptView:
    """Start or replay an attempt on a planned waiting claim."""
    return harness.start_attempt(db, run_id, request)


@router.post("/{run_id}/attempts/{attempt_id}/finish", operation_id="finish_attempt")
def finish_attempt(
    run_id: str, attempt_id: str, result: FinishAttempt, db: Db
) -> AttemptView:
    """Record the attempt outcome without repeating a decision or payment."""
    return harness.finish_attempt(db, run_id, attempt_id, result)


@router.get("/{run_id}/attempts/active", operation_id="active_attempt")
def active_attempt(run_id: str, db: Db) -> AttemptView | None:
    """Find an unfinished attempt for the controller to reconcile."""
    harness.get_run(db, run_id)
    return harness.active_attempt(db, run_id)
