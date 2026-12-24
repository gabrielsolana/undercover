from contextlib import closing

import httpx
import pytest
from langchain_core.messages import AIMessage

from agent import __main__ as cli
from agent import main
from agent.queue import QueueRun, run_queue, summarize
from agent.tests.test_agent import calls, stub
from backend.db import connect
from backend.run_models import NewRun


@pytest.fixture
def worked(monkeypatch):
    attempts = []

    def work(client, attempt, llm, middleware):
        attempts.append((attempt.claim_id, attempt.attempt_id, llm))
        count = sum(claim_id == attempt.claim_id for claim_id, _, _ in attempts)
        if attempt.claim_id == "CLM-1005" or (
            attempt.claim_id == "CLM-1004" and count == 1
        ):
            raise httpx.ReadTimeout("test timeout")
        url = f"/api/claims/{attempt.claim_id}"
        scope = {"attempt_id": attempt.attempt_id}
        for section in ("wording/3", "manual/5"):
            client.post(f"{url}/guidance/{section}", json=scope).raise_for_status()
        body = dict(
            scope,
            decision="refer",
            payout=0,
            reason="Missing receipt.",
            policy_section="Section 3. Trip Delay",
            calculation="",
        )
        client.post(f"{url}/decision", json=body).raise_for_status()

    monkeypatch.setattr(main, "work", work)
    return attempts


def test_planner_orders_work_and_fallback_checks_cap(api, worked):
    planner = stub(
        calls(("queue_status", {})),
        calls(("publish_plan", {"claim_ids": ["CLM-1005", "CLM-1004"]})),
        calls(("work_claim", {"claim_id": "CLM-1005"})),
        AIMessage(content="I'm done."),
    )
    run = run_queue(
        api, NewRun(claim_ids=[], limit=5), planner=lambda: planner, worker=stub
    )
    assert [item.claim_id for item in run.items] == [
        "CLM-1005",
        "CLM-1004",
        "CLM-1001",
        "CLM-1002",
        "CLM-1003",
    ]
    assert [claim_id for claim_id, _, _ in worked] == [
        "CLM-1005",
        "CLM-1005",
        "CLM-1004",
        "CLM-1004",
        "CLM-1001",
        "CLM-1002",
        "CLM-1003",
    ]
    assert len({attempt for _, attempt, _ in worked}) == 7
    assert len({id(llm) for _, _, llm in worked}) == 7
    assert run.state == "finished"
    assert run.items[0].state == "left_for_handler"
    output = summarize(api, run)
    assert "4 referred" in output
    assert "1 left for a handler" in output
    assert "20 waiting outside this run" in output
    assert (
        len(
            [
                item
                for item in api.get("/api/claims").json()
                if item["status"] == "waiting"
            ]
        )
        == 20
    )


def test_uncapped_runs_cover_the_initial_snapshot(api, worked):
    run = run_queue(
        api,
        NewRun(claim_ids=[], limit=0),
        planner=lambda: stub(AIMessage(content="Done too early")),
        worker=stub,
    )
    assert len(run.items) == 25
    assert {claim_id for claim_id, _, _ in worked} == set(run.eligible)
    assert run.state == "finished"


def no_model():
    pytest.fail("No model should be created for this path")


def test_empty_queue_never_creates_a_model(api):
    with closing(connect()) as db, db:
        db.execute("UPDATE claims SET status = 'decided'")
    run = run_queue(
        api, NewRun(claim_ids=[], limit=0), planner=no_model, worker=no_model
    )
    assert run.target == 0
    assert run.items == []
    assert run.state == "finished"


def test_explicit_claim_skips_planner(api, worked):
    run = run_queue(
        api, NewRun(claim_ids=["CLM-1003"], limit=0), planner=no_model, worker=stub
    )
    assert run.items[0].claim_id == "CLM-1003"
    assert len(worked) == 1
    assert api.get("/api/claims/CLM-1001").json()["status"] == "waiting"
    assert {tool.name for tool in QueueRun(api, run.run_id, stub).make_tools()} == {
        "queue_status",
        "publish_plan",
        "work_claim",
    }


@pytest.mark.parametrize(
    "args", [["--limit", "0"], ["--limit", "5", "CLM-1001"], ["CLM-1001", "CLM-1001"]]
)
def test_cli_refuses_invalid_scope(api, args):
    with pytest.raises(SystemExit) as error:
        cli.main(args)
    assert error.value.code == 2
    assert api.get("/api/runs/latest").json() is None
