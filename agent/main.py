"""The UnderCover Agent."""

import json
import os

import httpx
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from agent import tools

load_dotenv(override=True)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or GPT-6 Luna by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
    )


def steps(message: BaseMessage) -> list[tuple[str, str]]:
    """Describe one of the agent's messages as steps for the dashboard."""
    if isinstance(message, ToolMessage):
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


def record_steps(client: httpx.Client, claim_id: str, message: BaseMessage) -> None:
    """Post a message's steps to the backend as the agent works."""
    for kind, text in steps(message):
        client.post(
            f"/api/claims/{claim_id}/steps", json={"kind": kind, "text": text}
        ).raise_for_status()


def run(claim_id: str, thread_id: str, llm: BaseChatModel | None = None) -> str:
    """Work one claim and return the agent's closing message."""
    with tools.backend() as client:
        client.post(f"/api/claims/{claim_id}/start").raise_for_status()
        instructions = client.get("/api/instructions").raise_for_status().json()
        agent = create_agent(
            llm or model(),
            tools=tools.make_tools(claim_id),
            system_prompt=instructions["instructions"],
        )
        reply = ""
        for update in agent.stream(
            {"messages": [{"role": "user", "content": f"Decide claim {claim_id}."}]},
            config={"configurable": {"thread_id": thread_id}},
            stream_mode="updates",
        ):
            for node in update.values():
                for message in node["messages"]:
                    record_steps(client, claim_id, message)
                    reply = message.text
    return reply
