"""The UnderCover Agent."""

import json
import os
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.errors import GraphRecursionError
from openai import OpenAIError
from pydantic import SecretStr

from agent import tools
from backend.models import Claim
from backend.run_models import AttemptView, RunView

load_dotenv(override=True)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or DeepSeek Flash by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        timeout=45,
        max_retries=0,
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


def work(client: httpx.Client, attempt: AttemptView, llm: BaseChatModel) -> str:
    """Run one fresh worker and stream its steps onto the owned claim."""
    instructions = client.get("/api/instructions").raise_for_status().json()
    response = client.get(f"/api/claims/{attempt.claim_id}").raise_for_status()
    claim = Claim.model_validate(response.json())
    agent = create_agent(
        llm,
        tools=tools.make_tools(claim, attempt.attempt_id),
        system_prompt=instructions["claim"],
    )
    reply = ""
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
                reply = message.text
    return reply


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
    attempt_id: str,
    llm: BaseChatModel,
) -> tuple[AttemptView, str]:
    """Work one attempt and settle it whether the worker returns or fails."""
    base = f"/api/runs/{run_id}/attempts"
    started = write(client, base, {"claim_id": claim_id, "attempt_id": attempt_id})
    attempt = AttemptView.model_validate(started.json())
    message, failure = "", ""
    try:
        message = work(client, attempt, llm)
    except (GraphRecursionError, OpenAIError, httpx.HTTPError, ValueError) as error:
        failure = f"Worker stopped ({type(error).__name__})."
    return settle(client, f"{base}/{attempt_id}/finish", failure), message


def run(claim_id: str, thread_id: str, llm: BaseChatModel | None = None) -> str:
    """Work one named claim through a scoped run."""
    llm = llm or model()
    with tools.backend() as client:
        started = client.post("/api/runs", json={"claim_ids": [claim_id], "limit": 0})
        run = RunView.model_validate(started.raise_for_status().json())
        url = f"/api/runs/{run.run_id}"
        client.put(f"{url}/plan", json={"claim_ids": [claim_id]}).raise_for_status()
        result, message = execute(client, run.run_id, claim_id, thread_id, llm)
        if (
            result.state == "failed"
            and client.get(f"{url}").json()["items"][0]["state"] == "to_do"
        ):
            result, message = execute(client, run.run_id, claim_id, str(uuid4()), llm)
        client.post(f"{url}/finish").raise_for_status()
        return message or result.outcome
