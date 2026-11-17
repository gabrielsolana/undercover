"""Work the claims queue: uv run -m agent, or uv run -m agent CLM-1001 CLM-1003"""

import sys
import uuid
from typing import Any

from agent import tools
from agent.main import run


def waiting_claims() -> list[str]:
    """Return the ids of the waiting claims, in queue order."""
    with tools.backend() as client:
        claims = client.get("/api/claims").raise_for_status().json()
    return [claim["claim_id"] for claim in claims if claim["status"] == "waiting"]


def outcome(claim: dict[str, Any]) -> str:
    """Describe where a claim stands after the agent has worked it, in one line."""
    if claim["decision"] is None:
        return f"{claim['claim_id']}: no decision, {claim['status'].replace('_', ' ')}"
    line = f"{claim['claim_id']}: {claim['decision']}"
    if claim["decision"] != "approve":
        return line
    if claim["paid_amount"] is not None:
        return f"{line} ${claim['payout']:,.2f}, paid"
    if claim["status"] == "waiting_for_sign_off":
        return f"{line} ${claim['payout']:,.2f}, waiting for sign-off"
    return f"{line} ${claim['payout']:,.2f}, not paid"


def main(claim_ids: list[str]) -> None:
    """Work the claims named, or every waiting claim, each with a new thread."""
    for claim_id in claim_ids or waiting_claims():
        run(claim_id, str(uuid.uuid4()))
        with tools.backend() as client:
            claim = client.get(f"/api/claims/{claim_id}").raise_for_status().json()
        print(outcome(claim))


if __name__ == "__main__":
    main(sys.argv[1:])
