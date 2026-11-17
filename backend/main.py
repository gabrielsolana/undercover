"""The UnderCover backend."""

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException

from backend.db import connect, database_path, decode, get_db
from backend.models import Claim, ClaimSummary, Customer, Handler, Policy
from backend.seed import seed

CLAIMS_QUERY = """
    SELECT claims.*, customers.name AS customer_name
    FROM claims JOIN customers USING (customer_id)
"""


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Seed the database on the first start."""
    if not database_path().exists():
        with closing(connect()) as db:
            seed(db)
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)

Db = Annotated[sqlite3.Connection, Depends(get_db)]


def fetch_claim(db: sqlite3.Connection, claim_id: str) -> Claim:
    """Return one claim, or a 404 if there is no such claim."""
    row = db.execute(f"{CLAIMS_QUERY} WHERE claim_id = ?", (claim_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"No claim {claim_id}")
    return Claim.model_validate(decode(row))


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
