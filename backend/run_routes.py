"""HTTP interface for queue runs."""

from fastapi import APIRouter

from backend import harness
from backend.db import Db
from backend.run_models import NewRun, RunPlan, RunView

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
