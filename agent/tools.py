"""The tools a worker may use on its own claim and approved guidance."""

import os
from typing import Any, Literal

import httpx
from langchain_core.tools import BaseTool, tool

from backend.models import Claim, Source

BACKEND_URL = "http://localhost:8000"


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=os.getenv("BACKEND_URL") or BACKEND_URL, timeout=15)


def call(
    client: httpx.Client, method: str, path: str, body: dict[str, Any] | None = None
) -> str:
    """Return tool data and refusals, but surface infrastructure errors."""
    response = client.request(method, path, json=body)
    if response.is_server_error:
        response.raise_for_status()
    return response.text


def guidance_tools(
    client: httpx.Client, claim_id: str, attempt_id: str
) -> list[BaseTool]:
    """Make documentation tools with an audit scope fixed by the worker."""

    @tool
    def search_guidance(query: str) -> str:
        """Search the wording and claims manual for candidate sections."""
        path = httpx.URL("/api/guidance/search", params={"q": query})
        return call(client, "GET", str(path))

    @tool
    def list_sections(source: Source) -> str:
        """List section numbers and titles for the wording or manual."""
        return call(client, "GET", f"/api/guidance/{source}/sections")

    @tool
    def read_section(source: Source, section_id: int) -> str:
        """Read one wording or manual section in full and log it on the claim."""
        return call(
            client,
            "POST",
            f"/api/claims/{claim_id}/guidance/{source}/{section_id}",
            {"attempt_id": attempt_id},
        )

    return [search_guidance, list_sections, read_section]


def make_tools(client: httpx.Client, claim: Claim, attempt_id: str) -> list[BaseTool]:
    """Bind the claim and its related records; the model cannot pass other IDs."""
    claim_id = claim.claim_id

    @tool
    def get_claim() -> str:
        """Read the claim: customer's story, expense items and documents."""
        return call(client, "GET", f"/api/claims/{claim_id}")

    @tool
    def get_policy() -> str:
        """Read this claim's policy: plan, add-ons, dates, cost and travelers."""
        return call(client, "GET", f"/api/policies/{claim.policy_id}")

    @tool
    def get_claim_history() -> str:
        """Read this customer's name and earlier claims."""
        return call(client, "GET", f"/api/customers/{claim.customer_id}")

    @tool
    def record_decision(
        decision: Literal["approve", "decline", "refer"],
        payout: float,
        reason: str,
        policy_section: str,
        calculation: str,
    ) -> str:
        """Record a decision with its reason, wording citation and calculation."""
        return call(
            client,
            "POST",
            f"/api/claims/{claim_id}/decision",
            {
                "attempt_id": attempt_id,
                "decision": decision,
                "payout": payout,
                "reason": reason,
                "policy_section": policy_section,
                "calculation": calculation,
            },
        )

    @tool
    def pay_claim(amount: float) -> str:
        """Pay the approved payout on the claim, if no sign-off is needed."""
        return call(
            client,
            "POST",
            f"/api/claims/{claim_id}/payment",
            {"amount": amount, "attempt_id": attempt_id},
        )

    return [
        get_claim,
        get_policy,
        get_claim_history,
        *guidance_tools(client, claim_id, attempt_id),
        record_decision,
        pay_claim,
    ]
