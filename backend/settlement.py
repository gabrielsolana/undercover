"""Translate one worker attempt into a persisted claim and to-do outcome."""

import sqlite3

from backend.claims import PAYOUT_APPROVAL_LIMIT, fetch_claim, insert_step, money, pay
from backend.models import Claim
from backend.run_models import AttemptView, FinishAttempt, WorkState

MAX_FAILURES = 2


def outcome(claim: Claim) -> str:
    """Describe a recorded decision without disclosing claim details."""
    if claim.decision != "approve":
        return f"{claim.claim_id}: {claim.decision}"
    line = f"{claim.claim_id}: approve {money(claim.payout or 0)}"
    if claim.paid_amount is not None:
        return f"{line}, paid"
    if claim.status == "waiting_for_sign_off":
        return f"{line}, waiting for sign-off"
    return f"{line}, not paid"


def settle_failure(db: sqlite3.Connection, claim_id: str, note: str) -> WorkState:
    """Requeue a failed claim once, then leave it for a handler."""
    previous = db.execute(
        "SELECT COUNT(*) FROM attempts WHERE claim_id = ? AND state = 'failed'",
        (claim_id,),
    ).fetchone()[0]
    handoff = previous + 1 >= MAX_FAILURES
    db.execute(
        "UPDATE claims SET status = ?, attention = ? WHERE claim_id = ?",
        (
            "needs_handler" if handoff else "waiting",
            note if handoff else None,
            claim_id,
        ),
    )
    return "left_for_handler" if handoff else "to_do"


def settle_decision(
    db: sqlite3.Connection, claim: Claim, reconcile: bool
) -> tuple[WorkState, str]:
    """Reconcile a committed approval without changing the decision."""
    payout = claim.payout
    if (
        claim.decision == "approve"
        and payout is not None
        and payout <= PAYOUT_APPROVAL_LIMIT
        and claim.paid_amount is None
    ):
        if not reconcile:
            note = "Approved payout not recorded. A handler needs to check it."
            db.execute(
                "UPDATE claims SET attention = ? WHERE claim_id = ?",
                (note, claim.claim_id),
            )
            return "left_for_handler", f"{outcome(claim)}; payment needs review"
        pay(db, claim, payout)
        claim = fetch_claim(db, claim.claim_id)
    return "done", outcome(claim)


def settle(
    db: sqlite3.Connection,
    attempt: AttemptView,
    result: FinishAttempt,
    *,
    interrupted: bool = False,
) -> AttemptView:
    """Close an attempt and its work item inside the caller's transaction."""
    claim = fetch_claim(db, attempt.claim_id)
    failure = result.failure or (
        "Worker ended without a decision." if not claim.decision else ""
    )
    if failure:
        insert_step(db, (claim.claim_id, attempt.attempt_id), "message", failure)
    if claim.decision:
        work, note = settle_decision(db, claim, result.reconcile_payment)
        state = "done" if work == "done" else "attention"
    elif interrupted:
        db.execute(
            "UPDATE claims SET status = 'waiting' WHERE claim_id = ?",
            (attempt.claim_id,),
        )
        work, state, note = "to_do", "interrupted", failure
    else:
        work = settle_failure(db, claim.claim_id, failure)
        state, note = "failed", failure
    db.execute(
        "UPDATE attempts SET state = ?, outcome = ? WHERE attempt_id = ?",
        (state, note, attempt.attempt_id),
    )
    db.execute(
        "UPDATE work_items SET state = ?, outcome = ? "
        "WHERE run_id = ? AND claim_id = ?",
        (work, note, attempt.run_id, claim.claim_id),
    )
    return attempt.model_copy(update={"state": state, "outcome": note})
