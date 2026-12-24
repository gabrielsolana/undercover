"""Shared claim and payment rules for the API and the harness."""

import json
import sqlite3
from datetime import UTC, datetime

from fastapi import HTTPException

from backend.db import decode
from backend.models import Claim, Evidence, Status, Step, StepKind
from backend.seed import DATA

COMPANY = json.loads((DATA / "company.json").read_text(encoding="utf-8"))
PAYOUT_APPROVAL_LIMIT: float = COMPANY["payout_approval_limit"]
CLAIMS_QUERY = """
    SELECT claims.*, customers.name AS customer_name
    FROM claims JOIN customers USING (customer_id)
"""


def now() -> str:
    """Return the current time in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def money(amount: float) -> str:
    """Write an amount in US dollars."""
    return f"${amount:,.2f}"


def fetch_claim(db: sqlite3.Connection, claim_id: str) -> Claim:
    """Return one claim, or a 404 if there is no such claim."""
    row = db.execute(f"{CLAIMS_QUERY} WHERE claim_id = ?", (claim_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"No claim {claim_id}")
    return Claim.model_validate(decode(row))


def require_status(claim: Claim, status: Status) -> None:
    """Refuse with a 409 unless the claim is in the given state."""
    if claim.status != status:
        current = claim.status.replace("_", " ").replace("sign off", "sign-off")
        expected = status.replace("_", " ").replace("sign off", "sign-off")
        raise HTTPException(409, f"Claim {claim.claim_id} is {current}, not {expected}")


def record_payment(db: sqlite3.Connection, claim_id: str, amount: float) -> None:
    """Record a simulated payment inside a transaction."""
    db.execute(
        "UPDATE claims SET paid_amount = ?, paid_at = ?, attention = NULL "
        "WHERE claim_id = ?",
        (amount, now(), claim_id),
    )


def pay(db: sqlite3.Connection, claim: Claim, amount: float) -> None:
    """Record exactly the approved payout once and enforce sign-off."""
    if claim.decision != "approve" or claim.payout is None:
        raise HTTPException(409, f"Claim {claim.claim_id} is not approved")
    if claim.paid_amount is not None:
        raise HTTPException(409, f"Claim {claim.claim_id} has already been paid")
    if round(amount, 2) != claim.payout:
        raise HTTPException(
            409, f"The payment must be the approved payout of {money(claim.payout)}"
        )
    if claim.payout > PAYOUT_APPROVAL_LIMIT and claim.signed_off_by is None:
        raise HTTPException(
            409,
            f"A payout over {money(PAYOUT_APPROVAL_LIMIT)} needs a handler's "
            "sign-off before it can be paid",
        )
    record_payment(db, claim.claim_id, claim.payout)


def insert_step(
    db: sqlite3.Connection,
    ids: tuple[str, str],
    kind: StepKind,
    text: str,
    evidence: Evidence | None = None,
) -> Step:
    """Append an attempt-tagged event to the claim timeline."""
    claim_id, attempt_id = ids
    created_at = now()
    cursor = db.execute(
        """INSERT INTO steps (claim_id, kind, text, created_at, attempt_id, evidence)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            claim_id,
            kind,
            text,
            created_at,
            attempt_id,
            evidence.model_dump_json() if evidence else None,
        ),
    )
    return Step(
        step_id=cursor.lastrowid or 0,
        kind=kind,
        text=text,
        created_at=created_at,
        attempt_id=attempt_id,
        evidence=evidence,
    )
