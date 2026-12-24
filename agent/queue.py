"""The queue planner delegates; the controller checks what was actually done."""

import json
from collections import Counter
from collections.abc import Callable
from http import HTTPStatus
from threading import Lock

import httpx
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool

from agent.main import MODEL_FAILURES, execute, settle, write
from agent.model_calls import ProviderInterrupted
from backend.run_models import NewRun, RunView

ModelFactory = Callable[[], BaseChatModel]


class QueueRun:
    def __init__(
        self,
        client: httpx.Client,
        run_id: str,
        worker: ModelFactory,
        middleware: tuple[AgentMiddleware, ...] = (),
    ):
        self.client = client
        self.run_id = run_id
        self.path = f"/api/runs/{run_id}"
        self.worker = worker
        self.middleware = middleware
        self.worker_slot = Lock()

    def current(self) -> RunView:
        return RunView.model_validate(
            self.client.get(self.path).raise_for_status().json()
        )

    def publish(self, order: list[str]) -> RunView:
        response = self.client.put(f"{self.path}/plan", json={"claim_ids": order})
        return RunView.model_validate(response.raise_for_status().json())

    def is_to_do(self, claim_id: str) -> bool:
        return any(
            item.claim_id == claim_id and item.state == "to_do"
            for item in self.current().items
        )

    def delegate(self, claim_id: str) -> str:
        with self.worker_slot:
            if not self.is_to_do(claim_id):
                return "Select a planned item still marked to do."
            result = execute(
                self.client,
                self.run_id,
                claim_id,
                self.worker(),
                self.middleware,
            )
            return (
                f"{result.claim_id}: {result.outcome}"
                if result.state == "failed"
                else result.outcome
            )

    def make_tools(self) -> list[BaseTool]:
        @tool
        def queue_status() -> str:
            """Inspect the run target, eligible claims and persisted to-do states."""
            run = self.current()
            eligible = set(run.eligible)
            claims = self.client.get("/api/claims").raise_for_status().json()
            brief = [
                {"claim_id": item["claim_id"], "summary": item["summary"]}
                for item in claims
                if item["claim_id"] in eligible
            ]
            return json.dumps(
                {
                    "target": run.target,
                    "eligible": brief,
                    "items": [item.model_dump() for item in run.items],
                }
            )

        @tool
        def publish_plan(claim_ids: list[str]) -> str:
            """Set the ordered to-do list, keeping any already attempted claims."""
            try:
                run = self.publish(claim_ids)
            except httpx.HTTPStatusError as error:
                if error.response.status_code != HTTPStatus.UNPROCESSABLE_ENTITY:
                    raise
                return error.response.text
            return json.dumps([item.model_dump() for item in run.items])

        @tool
        def work_claim(claim_id: str) -> str:
            """Give one planned claim to a fresh worker and return its short outcome."""
            return self.delegate(claim_id)

        return [queue_status, publish_plan, work_claim]

    def plan(self, llm: BaseChatModel, target: int) -> None:
        """Run the model planner with a bounded number of steps."""
        instructions = (
            self.client.get("/api/instructions").raise_for_status().json()["queue"]
        )
        graph = create_agent(
            llm,
            tools=self.make_tools(),
            system_prompt=instructions,
            middleware=self.middleware,
        )
        for _ in graph.stream(
            {
                "messages": [
                    {"role": "user", "content": "Plan and work this run's claims."}
                ]
            },
            config={
                "configurable": {"thread_id": self.run_id},
                "recursion_limit": 12 * target + 20,
            },
            stream_mode="updates",
        ):
            self.client.post(f"{self.path}/heartbeat").raise_for_status()

    def complete(self) -> RunView:
        """Fill missed slots, run remaining workers, and ask the backend to verify."""
        attempts = f"{self.path}/attempts"
        pending = self.client.get(f"{attempts}/active").raise_for_status().json()
        if pending is not None:
            settle(
                self.client,
                f"{attempts}/{pending['attempt_id']}/finish",
                "Worker result was not confirmed.",
            )
        run = self.current()
        ordered = [item.claim_id for item in run.items]
        planned = set(ordered)
        missing = [claim_id for claim_id in run.eligible if claim_id not in planned]
        if len(ordered) < run.target:
            ordered.extend(missing[: run.target - len(ordered)])
            self.publish(ordered)
        for claim_id in ordered:
            # At most two attempts, unless a prior run already used one.
            for _ in range(2):
                if not self.is_to_do(claim_id):
                    break
                self.delegate(claim_id)
        finished = self.client.post(f"{self.path}/finish").raise_for_status()
        return RunView.model_validate(finished.json())


def run_queue(
    client: httpx.Client,
    scope: NewRun,
    *,
    worker: ModelFactory,
    planner: ModelFactory | None = None,
    middleware: tuple[AgentMiddleware, ...] = (),
) -> RunView:
    """Complete the run target unless the provider cannot continue."""
    response = client.post("/api/runs", json=scope.model_dump())
    run = RunView.model_validate(response.raise_for_status().json())
    controller = QueueRun(client, run.run_id, worker, middleware)
    try:
        if run.target and len(scope.claim_ids) != 1:
            try:
                controller.plan((planner or worker)(), run.target)
            except MODEL_FAILURES as error:
                print(
                    f"Planner stopped ({type(error).__name__}); "
                    "checking remaining work."
                )
        return controller.complete()
    except ProviderInterrupted as error:
        path = f"{controller.path}/interrupt"
        body = {"failure": str(error), "reconcile_payment": True}
        try:
            write(client, path, body)
        except httpx.HTTPStatusError as backend_error:
            if not backend_error.response.is_server_error:
                raise
            write(client, path, {**body, "reconcile_payment": False})
        raise


def summarize(client: httpx.Client, run: RunView) -> str:
    """Summarize verified claim state, not the planner's final message."""
    worked = {item.claim_id for item in run.items}
    claims = client.get("/api/claims").raise_for_status().json()
    states = Counter(item["decision"] for item in claims if item["claim_id"] in worked)
    sign_off = sum(
        item["status"] == "waiting_for_sign_off"
        for item in claims
        if item["claim_id"] in worked
    )
    waiting = sum(
        item["status"] == "waiting" for item in claims if item["claim_id"] not in worked
    )
    handoff = sum(item.state == "left_for_handler" for item in run.items)
    return (
        f"Run finished: {len(worked)}/{run.target} claims worked. "
        f"{states['approve']} approved, {states['decline']} declined, "
        f"{states['refer']} referred. "
        f"{sign_off} waiting for sign-off, {handoff} left for a handler, "
        f"{waiting} waiting outside this run."
    )
