"""The harness: a queue agent works the run, and a claim graph works each claim."""

import json
import logging
import operator
import os
import uuid
from collections.abc import Callable
from functools import partial
from typing import Annotated, Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    InputAgentState,
    ModelCallLimitMiddleware,
    ToolCallRequest,
    ToolErrorMiddleware,
)
from langchain.agents.middleware.model_call_limit import ModelCallLimitExceededError
from langchain.tools import ToolException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langfuse import propagate_attributes
from langfuse.langchain import CallbackHandler
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool
from pydantic import SecretStr

from agent import api
from agent.tools import CLAIM_TOOLS, QUEUE_TOOLS, ClaimContext, RunContext

log = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
CLAIM_MODEL_CALLS = 30
# Each model call and its tools are two steps, with room for checking and paying.
CLAIM_GRAPH_STEPS = 2 * CLAIM_MODEL_CALLS + 5
CHECKPOINT_CONNECTIONS = 4
QUEUE_MODEL_CALLS_PER_CLAIM = 6
QUEUE_MODEL_CALLS_TO_PLAN = 12
REMINDERS = 2
NO_DECISION = "The agent finished without recording a decision"
NO_SUMMARY = "The run finished without a summary."
STOPPED_RUN = (
    "The run stopped before it finished. The next run carried on with its claims."
)
AGENT = "agent"
TOOLS = "tools"
CHECK = "check"
SIGN_OFF = "sign_off"
PAY = "pay"


class ClaimState(MessagesState):
    """A claim agent's conversation, and how many times it has called the model."""

    model_calls: Annotated[int, operator.add]


ClaimAgent = CompiledStateGraph[ClaimState, ClaimContext, Any, Any]
QueueAgent = CompiledStateGraph[Any, RunContext, Any, Any]
ClaimInput = InputAgentState | Command | None


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or DeepSeek V4.1 Flash by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        timeout=120,
        max_retries=5,
    )


def refusal(error: Exception) -> str:
    """Show the model why the backend or a tool refused; raise any other error."""
    if isinstance(error, api.Refused):
        return f"Refused with status {error}"
    if isinstance(error, ToolException):
        return f"Refused: {error}"
    raise error


def record_reply(claim_id: str, message: BaseMessage) -> None:
    """Record a model reply's text and each tool call it makes as steps on the claim."""
    if message.text:
        api.record_step(claim_id, "message", message.text)
    if isinstance(message, AIMessage):
        for call in message.tool_calls:
            args = ", ".join(f"{k}={json.dumps(v)}" for k, v in call["args"].items())
            api.record_step(claim_id, "tool_call", f"{call['name']}({args})")


def record_result(
    request: ToolCallRequest,
    execute: Callable[[ToolCallRequest], ToolMessage | Command],
) -> ToolMessage | Command:
    """Record a tool's result as a step, and any step it gives as its artifact."""
    result = execute(request)
    if isinstance(result, ToolMessage):
        claim_id = cast(ClaimContext, request.runtime.context).claim_id
        api.record_step(claim_id, "tool_result", f"{result.name}: {result.text}")
        if result.artifact:
            api.record_step(claim_id, *result.artifact)
    return result


def next_step(state: ClaimState) -> str:
    """Run the tools the model called, or check the claim once it calls none."""
    last = state["messages"][-1]
    return TOOLS if isinstance(last, AIMessage) and last.tool_calls else CHECK


def calls_left(state: ClaimState) -> bool:
    """Whether the claim agent may still call the model: the one place for its limit."""
    return state["model_calls"] < CLAIM_MODEL_CALLS


def after_tools(state: ClaimState) -> str:
    """Go back to the model, or check the claim once its model calls are used up."""
    return AGENT if calls_left(state) else CHECK


def check(state: ClaimState, runtime: Runtime[ClaimContext]) -> Command[str]:
    """Go on as the backend says: wait for a sign-off, pay an approval, or end.
    A claim with no decision once the model calls are used up fails."""
    claim = api.get_claim(runtime.context.claim_id)
    if claim["status"] == api.Status.WAITING_FOR_SIGN_OFF:
        return Command(goto=SIGN_OFF)
    decision = claim["decision"]
    if decision and decision["decision"] == api.APPROVE and claim["payment"] is None:
        return Command(goto=PAY)
    if decision is None and not calls_left(state):
        calls = state["model_calls"]
        raise ModelCallLimitExceededError(calls, calls, CLAIM_MODEL_CALLS, None)
    return Command(goto=END)


def sign_off(state: ClaimState, runtime: Runtime[ClaimContext]) -> None:
    """Wait for a handler to sign off the payout; on resume this runs again."""
    claim = api.get_claim(runtime.context.claim_id)
    interrupt({"claim_id": claim["claim_id"], "payout": claim["decision"]["payout"]})


def pay(state: ClaimState, runtime: Runtime[ClaimContext]) -> None:
    """Pay the claim its approved payout, and record the payment as steps."""
    claim_id = runtime.context.claim_id
    payout = api.get_claim(claim_id)["decision"]["payout"]
    api.record_step(claim_id, "tool_call", f"pay_claim(amount={json.dumps(payout)})")
    payment = api.pay_claim(claim_id, payout)
    api.record_step(claim_id, "tool_result", f"pay_claim: {json.dumps(payment)}")


def claim_agent(llm: BaseChatModel, saver: BaseCheckpointSaver) -> ClaimAgent:
    """Build the claim graph: the model and its tools in a loop, then paying."""
    instructions = SystemMessage(api.get_instructions()["claim"])
    llm_with_tools = llm.bind_tools(CLAIM_TOOLS)

    def agent(state: ClaimState, runtime: Runtime[ClaimContext]) -> dict[str, Any]:
        """Ask the model for its next step, and count the call."""
        reply = llm_with_tools.invoke([instructions, *state["messages"]])
        record_reply(runtime.context.claim_id, reply)
        return {"messages": [reply], "model_calls": 1}

    tools = ToolNode(
        CLAIM_TOOLS, handle_tool_errors=refusal, wrap_tool_call=record_result
    )
    graph = StateGraph(ClaimState, context_schema=ClaimContext)
    graph.add_node(AGENT, agent)
    graph.add_node(TOOLS, tools)
    graph.add_node(CHECK, check, destinations=(SIGN_OFF, PAY, END))
    graph.add_node(SIGN_OFF, sign_off)
    graph.add_node(PAY, pay)
    graph.add_edge(START, AGENT)
    graph.add_conditional_edges(AGENT, next_step, [TOOLS, CHECK])
    graph.add_conditional_edges(TOOLS, after_tools, [AGENT, CHECK])
    graph.add_edge(SIGN_OFF, PAY)
    graph.add_edge(PAY, END)
    return graph.compile(checkpointer=saver)


def checkpointer() -> BaseCheckpointSaver:
    """Keep the claim graphs' progress on Supabase with DATABASE_URL, else in memory."""
    url = os.getenv("DATABASE_URL")
    if not url:
        return InMemorySaver()
    pool = ConnectionPool(
        url,
        connection_class=Connection[DictRow],
        min_size=1,
        max_size=CHECKPOINT_CONNECTIONS,
        open=True,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=undercover",
        },
    )
    saver = PostgresSaver(pool)
    saver.setup()
    return saver


def ask(text: str) -> InputAgentState:
    """Give an agent one message from the user."""
    return {"messages": [HumanMessage(text)]}


def describe(error: Exception) -> str:
    """Say in one line what went wrong."""
    lines = str(error).splitlines()
    return f"{type(error).__name__}: {lines[0]}" if lines else type(error).__name__


def report(claim: dict[str, Any], reason: str) -> str:
    """Say in one line how a claim ended: its decision and payout, or why it failed."""
    claim_id, status, decision = claim["claim_id"], claim["status"], claim["decision"]
    if status == api.Status.WAITING:
        return f"{claim_id}  failed: {reason}, back in the queue"
    if status == api.Status.LEFT_FOR_HANDLER:
        return f"{claim_id}  failed: {reason}, left for a handler"
    line = f"{claim_id}  {decision['decision']}  ${decision['payout']:,.2f}"
    if status == api.Status.WAITING_FOR_SIGN_OFF:
        return f"{line}, waiting for sign-off"
    if decision["decision"] == api.APPROVE and claim["payment"] is None:
        return f"{line}, not paid: {reason}"
    return line


def tracing() -> RunnableConfig:
    """Send the agent's work to Langfuse when LANGFUSE_PUBLIC_KEY is set."""
    if not os.getenv("LANGFUSE_PUBLIC_KEY"):
        return {}
    return {"callbacks": [CallbackHandler()]}


def invoke(
    agent: ClaimAgent, claim_id: str, thread_id: str, command: ClaimInput
) -> None:
    """Run the claim graph on the claim's thread, traced in one session for both."""
    config: RunnableConfig = {
        **tracing(),
        "configurable": {"thread_id": thread_id},
        "recursion_limit": CLAIM_GRAPH_STEPS,
    }
    # Sets the session on every span, even inside a queue run.
    with propagate_attributes(session_id=f"{claim_id}/{thread_id}"):
        agent.invoke(command, config, context=ClaimContext(claim_id), durability="sync")


def carry(claim_id: str, thread_id: str, agent: ClaimAgent, command: ClaimInput) -> str:
    """Run the claim graph, put back a claim that ended undecided, and report it."""
    reason = NO_DECISION
    try:
        invoke(agent, claim_id, thread_id, command)
    except Exception as error:  # a claim that fails must not stop the run
        reason = describe(error)
    claim = api.get_claim(claim_id)
    if claim["status"] == api.Status.IN_PROGRESS and claim["decision"] is None:
        claim = api.fail_claim(claim_id, reason)
    line = report(claim, reason)
    log.info(line)
    return line


def work_claim(claim_id: str, agent: ClaimAgent) -> str:
    """Work one claim from a clean start, as a new attempt, and report how it ended."""
    thread_id = str(uuid.uuid4())
    api.start_claim(claim_id, thread_id)
    return carry(claim_id, thread_id, agent, ask(f"Claim {claim_id}"))


def unfinished(claim: dict[str, Any]) -> bool:
    """Whether a claim was left partway: in progress, or approved and not yet paid."""
    if claim["status"] == api.Status.IN_PROGRESS:
        return True
    decision = claim["decision"]
    return (
        claim["status"] == api.Status.DECIDED
        and decision["decision"] == api.APPROVE
        and claim["payment"] is None
    )


def resume_claim(claim_id: str, agent: ClaimAgent) -> str:
    """Carry on a claim left partway, on its own thread, without a new attempt."""
    claim = api.get_claim(claim_id)
    if not unfinished(claim):
        return f"{claim_id}  nothing to carry on"
    thread_id = claim["thread_id"]
    state = agent.get_state({"configurable": {"thread_id": thread_id}})
    command: ClaimInput = ask(f"Claim {claim_id}")
    if state.interrupts:
        command = Command(resume=True)
    elif state.next:
        command = None
    return carry(claim_id, thread_id, agent, command)


def carry_on(agent: ClaimAgent) -> list[str]:
    """Carry on every claim left partway, such as by a stop or after a sign-off."""
    # The list has no payments, so approvals are looked at in full.
    ids = [
        claim["claim_id"]
        for claim in api.list_claims()
        if claim["status"] == api.Status.IN_PROGRESS or claim["decision"] == api.APPROVE
    ]
    left = [claim_id for claim_id in ids if unfinished(api.get_claim(claim_id))]
    return [resume_claim(claim_id, agent) for claim_id in left]


def waiting() -> list[str]:
    """Return the ids of the claims waiting in the queue, oldest submitted first."""
    claims = sorted(api.list_claims(), key=lambda claim: claim["submitted_on"])
    return [
        claim["claim_id"] for claim in claims if claim["status"] == api.Status.WAITING
    ]


def missed(run: RunContext) -> list[str]:
    """Return the waiting claims the run should still work: its own, then new ones."""
    ids = waiting()
    own = [claim_id for claim_id in ids if claim_id in run.started]
    new = [claim_id for claim_id in ids if claim_id not in run.started]
    return own + new[: run.cap - len(run.started)]


def queue_agent(llm: BaseChatModel, cap: int) -> QueueAgent:
    """Build the queue agent for a run, which keeps its conversation between turns."""
    calls = QUEUE_MODEL_CALLS_PER_CLAIM * cap + QUEUE_MODEL_CALLS_TO_PLAN
    middleware: list[AgentMiddleware[Any, Any]] = [
        ModelCallLimitMiddleware(run_limit=calls, exit_behavior="error"),
        ToolErrorMiddleware(lambda error, _: refusal(error)),
    ]
    return create_agent(
        llm,
        tools=QUEUE_TOOLS,
        system_prompt=api.get_instructions()["queue"],
        middleware=middleware,
        context_schema=RunContext,
        checkpointer=InMemorySaver(),
    )


def work_queue(run: RunContext, agent: QueueAgent) -> str:
    """Let the queue agent work the run, naming any claims it missed, and summarize."""
    # One tool call at a time, so the cap holds when several claims are handed over.
    config: RunnableConfig = {
        "configurable": {"thread_id": run.run_id},
        "max_concurrency": 1,
    }
    message = f"Please work the queue. This run can work up to {run.cap} claims."
    state = agent.invoke(ask(message), config, context=run)
    for _ in range(REMINDERS):
        left = missed(run)
        if not left:
            break
        reminder = (
            "These claims are still waiting within the run's cap: "
            f"{', '.join(left)}. Please work them, then finish with the summary."
        )
        state = agent.invoke(ask(reminder), config, context=run)
    return state["messages"][-1].text or NO_SUMMARY


def finish_stopped_run() -> None:
    """Finish the last run if it stopped before it finished."""
    run = api.get_latest_run()
    if run and run["status"] == api.RUN_RUNNING:
        api.finish_run(run["run_id"], STOPPED_RUN)


def run_queue(cap: int | None, llm: BaseChatModel, claim_llm: BaseChatModel) -> None:
    """Carry on what a stopped run left, then work the queue up to cap claims."""
    agent = claim_agent(claim_llm, checkpointer())
    carry_on(agent)
    finish_stopped_run()
    count = len(waiting())
    if count == 0:
        log.info("No claims are waiting")
        return
    cap = min(cap or count, count)
    run_id = api.start_run(cap)["run_id"]
    run = RunContext(run_id, cap, partial(work_claim, agent=agent))
    try:
        summary = work_queue(run, queue_agent(llm, cap))
    except Exception as error:
        api.finish_run(run_id, f"The run stopped: {describe(error)}")
        raise
    api.finish_run(run_id, summary)
    log.info(summary)
