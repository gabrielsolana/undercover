"""The UnderCover Agent."""

import json
from uuid import uuid4

import httpx
from anthropic import AnthropicError
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from openai import OpenAIError

from agent import tools
from backend.models import Claim
from backend.run_models import AttemptView

MODEL_FAILURES = (
    GraphRecursionError,
    OpenAIError,
    AnthropicError,
    httpx.HTTPError,
    ValueError,
)


def steps(message: BaseMessage) -> list[tuple[str, str]]:
    """Describe one of the agent's messages as steps for the dashboard."""
    if isinstance(message, ToolMessage):
        if message.name == "read_section" and message.text.startswith('{"source":'):
            return []
        return [("tool_result", message.text)]
    if not isinstance(message, AIMessage):
        return []
    found: list[tuple[str, str]] = [("message", message.text)] if message.text else []
    for call in message.tool_calls:
        args = ", ".join(
            f"{key}={json.dumps(value)}" for key, value in call["args"].items()
        )
        found.append(("tool_call", f"{call['name']}({args})"))
    return found


def record_steps(
    client: httpx.Client, attempt: AttemptView, message: BaseMessage
) -> None:
    """Post a message's steps to the backend as the agent works."""
    for kind, text in steps(message):
        client.post(
            f"/api/claims/{attempt.claim_id}/steps",
            json={"kind": kind, "text": text, "attempt_id": attempt.attempt_id},
        ).raise_for_status()


def work(
    client: httpx.Client,
    attempt: AttemptView,
    llm: BaseChatModel,
    middleware: tuple[AgentMiddleware, ...],
) -> None:
    """Run one fresh worker and stream its steps onto the owned claim."""
    instructions = client.get("/api/instructions").raise_for_status().json()
    response = client.get(f"/api/claims/{attempt.claim_id}").raise_for_status()
    claim = Claim.model_validate(response.json())
    agent = create_agent(
        llm,
        tools=tools.make_tools(client, claim, attempt.attempt_id),
        system_prompt=instructions["claim"],
        middleware=middleware,
    )
    for update in agent.stream(
        {
            "messages": [
                {"role": "user", "content": f"Decide claim {attempt.claim_id}."}
            ]
        },
        config={
            "configurable": {"thread_id": attempt.attempt_id},
            "recursion_limit": 40,
        },
        stream_mode="updates",
    ):
        for node in update.values():
            for message in node["messages"]:
                record_steps(client, attempt, message)


def write(
    client: httpx.Client, path: str, body: dict[str, str | bool]
) -> httpx.Response:
    """Retry an idempotent attempt endpoint once on a transient HTTP failure."""
    try:
        return client.post(path, json=body).raise_for_status()
    except httpx.HTTPStatusError as error:
        if not error.response.is_server_error:
            raise
    except httpx.TransportError:
        pass
    return client.post(path, json=body).raise_for_status()


def settle(client: httpx.Client, url: str, failure: str) -> AttemptView:
    """Finalize an attempt, surfacing unresolved payment rather than re-deciding."""
    try:
        response = write(client, url, {"failure": failure, "reconcile_payment": True})
    except httpx.HTTPStatusError as error:
        if not error.response.is_server_error:
            raise
        response = write(client, url, {"failure": failure, "reconcile_payment": False})
    return AttemptView.model_validate(response.json())


def execute(
    client: httpx.Client,
    run_id: str,
    claim_id: str,
    llm: BaseChatModel,
    middleware: tuple[AgentMiddleware, ...],
) -> AttemptView:
    """Work one attempt and settle it whether the worker returns or fails."""
    attempt_id = str(uuid4())
    base = f"/api/runs/{run_id}/attempts"
    started = write(client, base, {"claim_id": claim_id, "attempt_id": attempt_id})
    attempt = AttemptView.model_validate(started.json())
    failure = ""
    try:
        work(client, attempt, llm, middleware)
    except MODEL_FAILURES as error:
        failure = f"Worker stopped ({type(error).__name__})."
    return settle(client, f"{base}/{attempt_id}/finish", failure)
