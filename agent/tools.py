"""The UnderCover Agent's tools. They reach claims only through the backend's API."""

from typing import Any, Literal

import httpx
from langchain_core.tools import BaseTool, tool

BACKEND_URL = "http://localhost:8000"


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=30)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> str:
    """Call the backend and give its reply to the model, refusals included."""
    with backend() as client:
        response = client.request(method, path, json=body)
        if response.is_server_error:
            response.raise_for_status()
        return response.text


def make_tools(claim_id: str, attempt_id: str) -> list[BaseTool]:
    """Make the agent's tools for one claim, so it can only act on that claim."""

    @tool
    def get_claim() -> str:
        """Read the claim: the customer's story, the items claimed and the documents."""
        return call("GET", f"/api/claims/{claim_id}")

    @tool
    def get_policy(policy_id: str) -> str:
        """Read a policy: its plan, add-ons, trip dates, trip cost and travelers."""
        return call("GET", f"/api/policies/{policy_id}")

    @tool
    def get_claim_history(customer_id: str) -> str:
        """Read a customer's name and earlier claims."""
        return call("GET", f"/api/customers/{customer_id}")

    @tool
    def record_decision(
        decision: Literal["approve", "decline", "refer"],
        payout: float,
        reason: str,
        policy_section: str,
    ) -> str:
        """Record your decision on the claim. The payout is 0 unless you approve."""
        return call(
            "POST",
            f"/api/claims/{claim_id}/decision",
            {
                "attempt_id": attempt_id,
                "decision": decision,
                "payout": payout,
                "reason": reason,
                "policy_section": policy_section,
            },
        )

    @tool
    def pay_claim(amount: float) -> str:
        """Pay the approved payout on the claim."""
        return call(
            "POST",
            f"/api/claims/{claim_id}/payment",
            {"amount": amount, "attempt_id": attempt_id},
        )

    return [get_claim, get_policy, get_claim_history, record_decision, pay_claim]
