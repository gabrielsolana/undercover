"""The agent's service: it resumes a claim once a handler signs it off, and on
startup carries on any claim left partway."""

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request

from agent.harness import (
    ClaimAgent,
    carry_on,
    checkpointer,
    claim_agent,
    model,
    resume_claim,
)

# One claim at a time, so a resume and the startup's carry_on never share a claim.
working = threading.Lock()


def resume_in_turn(claim_id: str, agent: ClaimAgent) -> None:
    """Resume one claim once no other claim is being worked."""
    with working:
        resume_claim(claim_id, agent)


def carry_on_in_turn(agent: ClaimAgent) -> None:
    """Carry on every claim left partway, one claim at a time."""
    with working:
        carry_on(agent)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build the claim agent once, and carry on in a thread of its own."""
    logging.basicConfig(format="%(message)s")
    logging.getLogger("agent").setLevel(logging.INFO)
    app.state.agent = claim_agent(model(), checkpointer())
    # A daemon thread reports an error as it happens and never holds up a stop.
    app.state.carrying = threading.Thread(
        target=carry_on_in_turn, args=(app.state.agent,), daemon=True
    )
    app.state.carrying.start()
    yield


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


@app.post("/claims/{claim_id}/resume", status_code=202, operation_id="resume_claim")
def resume(claim_id: str, request: Request, tasks: BackgroundTasks) -> dict[str, str]:
    """Resume a claim in the background, such as once a handler has signed it off."""
    tasks.add_task(resume_in_turn, claim_id, request.app.state.agent)
    return {"claim_id": claim_id, "status": "accepted"}


@app.get("/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the agent's service is running."""
    return {"status": "ok"}
