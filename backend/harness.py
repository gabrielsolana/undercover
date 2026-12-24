"""SQLite operations for a single active queue run."""

import json
import sqlite3
import time
from uuid import uuid4

from fastapi import HTTPException

from backend.claims import fetch_claim, require_status
from backend.db import transaction
from backend.run_models import (
    AttemptView,
    FinishAttempt,
    NewAttempt,
    NewRun,
    RunPlan,
    RunView,
    WorkItem,
)
from backend.settlement import settle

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
        recover_expired(db)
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


def active_attempt(db: sqlite3.Connection, run_id: str) -> AttemptView | None:
    """Read the active attempt, if any, for a run."""
    row = db.execute(
        "SELECT * FROM attempts WHERE run_id = ? AND state = 'active'", (run_id,)
    ).fetchone()
    return AttemptView.model_validate(dict(row)) if row is not None else None


def interrupt(db: sqlite3.Connection, run_id: str, result: FinishAttempt) -> RunView:
    """Stop a run and release its active claim without a worker failure."""
    with transaction(db):
        row = get_run(db, run_id)
        if row["state"] == "interrupted":
            return view(db, row)
        if row["state"] != "active":
            raise HTTPException(409, "Run is no longer active")
        attempt = active_attempt(db, run_id)
        if attempt is not None:
            settle(db, attempt, result, interrupted=True)
        db.execute("UPDATE runs SET state = 'interrupted' WHERE run_id = ?", (run_id,))
        return view(db, get_run(db, run_id))


def find_attempt(db: sqlite3.Connection, attempt_id: str) -> AttemptView | None:
    """Read an attempt by its stable ID."""
    row = db.execute(
        "SELECT * FROM attempts WHERE attempt_id = ?", (attempt_id,)
    ).fetchone()
    return AttemptView.model_validate(dict(row)) if row is not None else None


def require_attempt(
    db: sqlite3.Connection, claim_id: str, attempt_id: str
) -> AttemptView:
    """Reject writes from any attempt that does not currently own the claim."""
    attempt = find_attempt(db, attempt_id)
    if attempt is None or attempt.claim_id != claim_id or attempt.state != "active":
        raise HTTPException(409, "Attempt does not own this claim")
    active(db, attempt.run_id)
    return attempt


def start_attempt(
    db: sqlite3.Connection, run_id: str, request: NewAttempt
) -> AttemptView:
    """Take one planned waiting claim, or replay the same active start."""
    with transaction(db):
        active(db, run_id)
        previous = find_attempt(db, request.attempt_id)
        if previous is not None:
            if (previous.claim_id, previous.run_id, previous.state) == (
                request.claim_id,
                run_id,
                "active",
            ):
                return previous
            raise HTTPException(409, "Attempt ID is already used")
        if db.execute(
            "SELECT 1 FROM attempts WHERE run_id = ? AND state = 'active'", (run_id,)
        ).fetchone():
            raise HTTPException(409, "This run already has a worker")
        require_status(fetch_claim(db, request.claim_id), "waiting")
        updated = db.execute(
            """UPDATE work_items SET state = 'in_progress', attempts = attempts + 1
               WHERE run_id = ? AND claim_id = ? AND state = 'to_do'""",
            (run_id, request.claim_id),
        )
        if not updated.rowcount:
            raise HTTPException(409, "Claim is not on the to-do list")
        db.execute(
            "UPDATE claims SET status = 'in_progress' WHERE claim_id = ?",
            (request.claim_id,),
        )
        db.execute(
            "INSERT INTO attempts (attempt_id, run_id, claim_id, state) "
            "VALUES (?, ?, ?, 'active')",
            (request.attempt_id, run_id, request.claim_id),
        )
        return AttemptView(
            attempt_id=request.attempt_id,
            run_id=run_id,
            claim_id=request.claim_id,
            state="active",
            outcome="",
        )


def finish_attempt(
    db: sqlite3.Connection, run_id: str, attempt_id: str, result: FinishAttempt
) -> AttemptView:
    """Settle an attempt once, allowing safe replay after a lost response."""
    with transaction(db):
        attempt = find_attempt(db, attempt_id)
        if attempt is None or attempt.run_id != run_id:
            raise HTTPException(404, "Attempt not found in this run")
        if attempt.state != "active":
            return attempt
        active(db, run_id)
        return settle(db, attempt, result)


def recover_expired(db: sqlite3.Connection) -> None:
    """Reconcile any abandoned attempt before a new run snapshots the queue."""
    run = db.execute(
        "SELECT * FROM runs WHERE state = 'active' AND lease_until <= ?", (time.time(),)
    ).fetchone()
    if run is not None:
        attempt = active_attempt(db, run["run_id"])
        if attempt is not None:
            result = FinishAttempt(
                failure="Run expired before the worker finished.",
                reconcile_payment=True,
            )
            settle(db, attempt, result)
        db.execute(
            "UPDATE runs SET state = 'interrupted' WHERE run_id = ?", (run["run_id"],)
        )
