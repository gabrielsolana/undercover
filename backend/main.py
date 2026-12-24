"""The UnderCover backend."""

import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException

from backend.db import Db, connect, database_path, decode, init_harness
from backend.models import (
    Claim,
    ClaimSummary,
    Customer,
    Handler,
    Instructions,
    NewDecision,
    NewStep,
    Payment,
    Policy,
    SignOff,
    Status,
    Step,
)
from backend.run_routes import router
from backend.seed import DATA, seed

COMPANY = json.loads((DATA / "company.json").read_text(encoding="utf-8"))
PAYOUT_APPROVAL_LIMIT: float = COMPANY["payout_approval_limit"]
INSTRUCTIONS = Path(__file__).with_name("instructions.md")
POLICY_WORDING = DATA / "policy_wording.md"

CLAIMS_QUERY = """
    SELECT claims.*, customers.name AS customer_name
    FROM claims JOIN customers USING (customer_id)
"""


def now() -> str:
    """Return the current time in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def money(amount: float) -> str:
    """Write an amount in US dollars, such as $1,250.00."""
    return f"${amount:,.2f}"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Seed the database on the first start."""
    fresh = not database_path().exists()
    with closing(connect()) as db:
        if fresh:
            seed(db)
        else:
            init_harness(db)
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)
app.include_router(router)


def fetch_claim(db: sqlite3.Connection, claim_id: str) -> Claim:
    """Return one claim, or a 404 if there is no such claim."""
    row = db.execute(f"{CLAIMS_QUERY} WHERE claim_id = ?", (claim_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"No claim {claim_id}")
    return Claim.model_validate(decode(row))


STATUS_NAMES = {
    "waiting": "waiting",
    "in_progress": "in progress",
    "waiting_for_sign_off": "waiting for sign-off",
    "decided": "decided",
}


def require_status(claim: Claim, status: Status) -> None:
    """Refuse with a 409 unless the claim is in the given state."""
    if claim.status != status:
        raise HTTPException(
            409,
            f"Claim {claim.claim_id} is {STATUS_NAMES[claim.status]}, "
            f"not {STATUS_NAMES[status]}",
        )


def record_payment(db: sqlite3.Connection, claim_id: str, amount: float) -> None:
    """Record a payment. It is a record only: no money moves in the pilot."""
    db.execute(
        "UPDATE claims SET paid_amount = ?, paid_at = ? WHERE claim_id = ?",
        (amount, now(), claim_id),
    )


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/claims", operation_id="list_claims")
def list_claims(db: Db) -> list[ClaimSummary]:
    """List every claim in the queue, in order."""
    rows = db.execute(f"{CLAIMS_QUERY} ORDER BY claim_id").fetchall()
    return [ClaimSummary.model_validate(decode(row)) for row in rows]


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, db: Db) -> Claim:
    """Get a claim in full, with the agent's decision and the payment."""
    return fetch_claim(db, claim_id)


@app.get("/api/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: str, db: Db) -> Policy:
    """Get a policy: its plan, add-ons, trip and travelers."""
    row = db.execute(
        "SELECT * FROM policies WHERE policy_id = ?", (policy_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"No policy {policy_id}")
    return Policy.model_validate(decode(row))


@app.get("/api/customers/{customer_id}", operation_id="get_customer")
def get_customer(customer_id: str, db: Db) -> Customer:
    """Get a customer's name and claim history."""
    row = db.execute(
        "SELECT * FROM customers WHERE customer_id = ?", (customer_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"No customer {customer_id}")
    return Customer.model_validate(decode(row))


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers(db: Db) -> list[Handler]:
    """List the claims handlers."""
    rows = db.execute("SELECT * FROM handlers ORDER BY handler_id").fetchall()
    return [Handler.model_validate(dict(row)) for row in rows]


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions() -> Instructions:
    """Get the agent's instructions, which end with the policy wording."""
    return Instructions(
        instructions=INSTRUCTIONS.read_text(encoding="utf-8")
        + POLICY_WORDING.read_text(encoding="utf-8")
    )


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, db: Db) -> Claim:
    """Start work on a waiting claim."""
    require_status(fetch_claim(db, claim_id), "waiting")
    db.execute(
        "UPDATE claims SET status = 'in_progress' WHERE claim_id = ?", (claim_id,)
    )
    db.commit()
    return fetch_claim(db, claim_id)


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step")
def add_step(claim_id: str, step: NewStep, db: Db) -> Step:
    """Add a step to the record of the agent's work on a claim."""
    fetch_claim(db, claim_id)
    created_at = now()
    cursor = db.execute(
        "INSERT INTO steps (claim_id, kind, text, created_at) VALUES (?, ?, ?, ?)",
        (claim_id, step.kind, step.text, created_at),
    )
    db.commit()
    return Step(
        step_id=cursor.lastrowid or 0,
        kind=step.kind,
        text=step.text,
        created_at=created_at,
    )


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, db: Db) -> list[Step]:
    """List the agent's steps on a claim, oldest first."""
    fetch_claim(db, claim_id)
    rows = db.execute(
        "SELECT * FROM steps WHERE claim_id = ? ORDER BY step_id",
        (claim_id,),
    ).fetchall()
    return [Step.model_validate(dict(row)) for row in rows]


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: NewDecision, db: Db) -> Claim:
    """Record the decision on a claim in progress; a large payout waits for sign-off."""
    require_status(fetch_claim(db, claim_id), "in_progress")
    payout = round(decision.payout, 2)
    over_limit = decision.decision == "approve" and payout > PAYOUT_APPROVAL_LIMIT
    db.execute(
        """UPDATE claims SET status = ?, decision = ?, payout = ?, reason = ?,
           policy_section = ?, decided_at = ? WHERE claim_id = ?""",
        (
            "waiting_for_sign_off" if over_limit else "decided",
            decision.decision,
            payout,
            decision.reason,
            decision.policy_section,
            now(),
            claim_id,
        ),
    )
    db.commit()
    return fetch_claim(db, claim_id)


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment, db: Db) -> Claim:
    """Pay an approved claim its payout; over the limit it needs a sign-off first."""
    claim = fetch_claim(db, claim_id)
    if claim.decision != "approve" or claim.payout is None:
        raise HTTPException(409, f"Claim {claim_id} is not approved")
    if claim.paid_amount is not None:
        raise HTTPException(409, f"Claim {claim_id} has already been paid")
    if round(payment.amount, 2) != claim.payout:
        raise HTTPException(
            409, f"The payment must be the approved payout of {money(claim.payout)}"
        )
    if claim.payout > PAYOUT_APPROVAL_LIMIT and claim.signed_off_by is None:
        raise HTTPException(
            409,
            f"A payout over {money(PAYOUT_APPROVAL_LIMIT)} needs a handler's "
            "sign-off before it can be paid",
        )
    record_payment(db, claim_id, claim.payout)
    db.commit()
    return fetch_claim(db, claim_id)


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, sign_off: SignOff, db: Db) -> Claim:
    """Sign off an approval over the limit, which pays it."""
    claim = fetch_claim(db, claim_id)
    require_status(claim, "waiting_for_sign_off")
    handler = db.execute(
        "SELECT * FROM handlers WHERE handler_id = ?", (sign_off.handler_id,)
    ).fetchone()
    if handler is None:
        raise HTTPException(404, f"No handler {sign_off.handler_id}")
    if not handler["can_approve_over_limit"]:
        raise HTTPException(403, f"{handler['name']} cannot sign off this payout")
    db.execute(
        """UPDATE claims SET status = 'decided', signed_off_by = ?,
           signed_off_at = ? WHERE claim_id = ?""",
        (sign_off.handler_id, now(), claim_id),
    )
    record_payment(db, claim_id, claim.payout or 0)
    db.commit()
    return fetch_claim(db, claim_id)
