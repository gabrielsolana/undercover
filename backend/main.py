"""The UnderCover backend."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, HTTPException

from backend.claims import (
    CLAIMS_QUERY,
    PAYOUT_APPROVAL_LIMIT,
    fetch_claim,
    insert_step,
    now,
    pay,
    record_payment,
    require_status,
)
from backend.db import Db, connect, database_path, decode, init_harness, transaction
from backend.guidance import decision_evidence
from backend.guidance_routes import router as guidance_router
from backend.harness import require_attempt
from backend.launch_routes import router as launch_router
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
    Step,
)
from backend.run_routes import router
from backend.seed import seed

INSTRUCTIONS = Path(__file__).with_name("instructions.md")
QUEUE_INSTRUCTIONS = Path(__file__).with_name("queue_instructions.md")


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
app.include_router(guidance_router)
app.include_router(launch_router)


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
    """Get the queue and claim prompts without appending policy documents."""
    return Instructions(
        queue=QUEUE_INSTRUCTIONS.read_text(encoding="utf-8"),
        claim=INSTRUCTIONS.read_text(encoding="utf-8"),
    )


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step")
def add_step(claim_id: str, step: NewStep, db: Db) -> Step:
    """Add a step to the record of the agent's work on a claim."""
    with transaction(db):
        fetch_claim(db, claim_id)
        require_attempt(db, claim_id, step.attempt_id)
        return insert_step(db, (claim_id, step.attempt_id), step.kind, step.text)


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, db: Db) -> list[Step]:
    """List the agent's steps on a claim, oldest first."""
    fetch_claim(db, claim_id)
    rows = db.execute(
        "SELECT * FROM steps WHERE claim_id = ? ORDER BY step_id",
        (claim_id,),
    ).fetchall()
    return [Step.model_validate(decode(row)) for row in rows]


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: NewDecision, db: Db) -> Claim:
    """Record the decision on a claim in progress; a large payout waits for sign-off."""
    with transaction(db):
        require_status(fetch_claim(db, claim_id), "in_progress")
        require_attempt(db, claim_id, decision.attempt_id)
        manual_version = decision_evidence(db, decision)
        payout = round(decision.payout, 2)
        over_limit = decision.decision == "approve" and payout > PAYOUT_APPROVAL_LIMIT
        db.execute(
            """UPDATE claims SET status = ?, decision = ?, payout = ?, reason = ?,
               policy_section = ?, decided_at = ?, calculation = ?, manual_version = ?
               WHERE claim_id = ?""",
            (
                "waiting_for_sign_off" if over_limit else "decided",
                decision.decision,
                payout,
                decision.reason,
                decision.policy_section,
                now(),
                decision.calculation.strip() or None,
                manual_version,
                claim_id,
            ),
        )
        return fetch_claim(db, claim_id)


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment, db: Db) -> Claim:
    """Pay an approved claim its payout; over the limit it needs a sign-off first."""
    with transaction(db):
        claim = fetch_claim(db, claim_id)
        require_attempt(db, claim_id, payment.attempt_id)
        pay(db, claim, payment.amount)
        return fetch_claim(db, claim_id)


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, sign_off: SignOff, db: Db) -> Claim:
    """Sign off an approval over the limit, which pays it."""
    with transaction(db):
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
        return fetch_claim(db, claim_id)
