"""SQLite operations for a single active queue run."""

import json
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException

from backend.db import transaction
from backend.run_models import NewRun, RunPlan, RunView, WorkItem

LEASE_SECONDS = 180


def get_run(db: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    """Find a run or reject an unknown ID."""
    row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Run not found")
    return row


def view(db: sqlite3.Connection, row: sqlite3.Row) -> RunView:
    """Read the run and its ordered items."""
    items = db.execute(
        "SELECT * FROM work_items WHERE run_id = ? ORDER BY position", (row["run_id"],)
    )
    return RunView(
        run_id=row["run_id"],
        state=row["state"],
        eligible=json.loads(row["eligible"]),
        target=row["target"],
        items=[WorkItem.model_validate(dict(item)) for item in items],
    )


def active(db: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    """Require a live run and renew its lease."""
    row = get_run(db, run_id)
    stamp = time.time()
    if row["state"] != "active" or row["lease_until"] <= stamp:
        raise HTTPException(409, "Run is no longer active")
    db.execute(
        "UPDATE runs SET lease_until = ? WHERE run_id = ?",
        (stamp + LEASE_SECONDS, run_id),
    )
    return row


def create(db: sqlite3.Connection, request: NewRun) -> RunView:
    """Snapshot the waiting queue and set the run's target."""
    with transaction(db):
        db.execute(
            "UPDATE runs SET state = 'interrupted' "
            "WHERE state = 'active' AND lease_until <= ?",
            (time.time(),),
        )
        if db.execute("SELECT 1 FROM runs WHERE state = 'active'").fetchone():
            raise HTTPException(409, "A run is already active")
        rows = db.execute(
            "SELECT claim_id FROM claims WHERE status = 'waiting' ORDER BY claim_id"
        )
        waiting = [row["claim_id"] for row in rows]
        eligible = request.claim_ids or waiting
        if request.claim_ids and (
            request.limit
            or len(set(eligible)) != len(eligible)
            or not set(eligible) <= set(waiting)
        ):
            raise HTTPException(422, "Use distinct waiting claim IDs without a limit")
        target = min(request.limit or len(eligible), len(eligible))
        run_id = str(uuid4())
        db.execute(
            "INSERT INTO runs VALUES (?, 'active', ?, ?, ?)",
            (run_id, json.dumps(eligible), target, time.time() + LEASE_SECONDS),
        )
        return view(db, get_run(db, run_id))


def publish(db: sqlite3.Connection, run_id: str, plan: RunPlan) -> RunView:
    """Replace the proposed order without dropping attempted items."""
    with transaction(db):
        run = view(db, active(db, run_id))
        ids = set(plan.claim_ids)
        attempted = {item.claim_id for item in run.items if item.attempts}
        if not (
            len(ids) == len(plan.claim_ids) <= run.target
            and attempted <= ids <= set(run.eligible)
        ):
            raise HTTPException(
                422, "Plan must fit the run and keep all attempted claims"
            )
        db.execute(
            "DELETE FROM work_items WHERE run_id = ? AND attempts = 0", (run_id,)
        )
        db.executemany(
            """INSERT INTO work_items (run_id, claim_id, position) VALUES (?, ?, ?)
               ON CONFLICT (run_id, claim_id)
               DO UPDATE SET position = excluded.position""",
            [
                (run_id, claim_id, position)
                for position, claim_id in enumerate(plan.claim_ids)
            ],
        )
        return view(db, get_run(db, run_id))


def finish(db: sqlite3.Connection, run_id: str) -> RunView:
    """Close the run only when all target slots have a terminal outcome."""
    with transaction(db):
        run = view(db, active(db, run_id))
        if len(run.items) != run.target or any(
            item.state not in {"done", "left_for_handler"} for item in run.items
        ):
            raise HTTPException(409, "There is still work within the run target")
        db.execute("UPDATE runs SET state = 'finished' WHERE run_id = ?", (run_id,))
        return view(db, get_run(db, run_id))
