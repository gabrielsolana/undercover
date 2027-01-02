"""The agent's service, which the backend tells when a handler signs off a claim."""

import logging
import os

import httpx

AGENT_URL = os.getenv("UNDERCOVER_AGENT", "http://127.0.0.1:8002")
TIMEOUT_SECONDS = 5

log = logging.getLogger(__name__)


def resume_claim(claim_id: str) -> None:
    """Ask the agent to pick a signed-off claim back up. If it can't be reached,
    the sign-off stands, and the agent picks the claim up the next time it runs."""
    try:
        url = f"{AGENT_URL}/claims/{claim_id}/resume"
        httpx.post(url, timeout=TIMEOUT_SECONDS).raise_for_status()
    except httpx.HTTPError as error:
        log.warning("The agent couldn't be told about %s: %s", claim_id, error)
