import itertools

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select

from agent import api, harness
from agent.tests.stub_model import StubModel, call, decide, record, stub
from backend.database import decisions, engine, payments


def count(table):
    with engine().connect() as db:
        return db.execute(select(func.count()).select_from(table)).scalar_one()


def claim(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def state_of(agent, client, claim_id):
    config = {"configurable": {"thread_id": claim(client, claim_id)["thread_id"]}}
    return agent.get_state(config)


def held(client, saver):
    """Work CLM-1002 up to the pause before its payout over the limit."""
    agent = harness.claim_agent(stub(*decide("approve", 1350.0)), saver)
    return agent, harness.work_claim("CLM-1002", agent)


def test_a_payout_over_the_limit_pauses_for_a_sign_off(client):
    agent, report = held(client, InMemorySaver())
    assert report == "CLM-1002  approve  $1,350.00, waiting for sign-off"
    state = state_of(agent, client, "CLM-1002")
    assert state.next == ("sign_off",)
    assert [i.value for i in state.interrupts] == [
        {"claim_id": "CLM-1002", "payout": 1350.0}
    ]
    assert claim(client, "CLM-1002")["payment"] is None


def test_a_sign_off_resumes_the_claim_and_pays_it_once(client):
    saver = InMemorySaver()
    held(client, saver)
    client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
    agent = harness.claim_agent(stub(), saver)
    assert harness.resume_claim("CLM-1002", agent) == "CLM-1002  approve  $1,350.00"
    paid = claim(client, "CLM-1002")
    assert paid["status"] == "decided"
    assert paid["payment"]["amount"] == 1350.0
    assert paid["payment"]["signed_off_by"] == "Dana Whitfield"
    assert paid["payment"]["signed_off_at"]
    assert harness.resume_claim("CLM-1002", agent) == "CLM-1002  nothing to carry on"
    assert count(payments) == 1


def test_a_claim_stopped_partway_is_carried_on_on_its_thread(client):
    saver = InMemorySaver()
    first = harness.claim_agent(stub(call("get_claim"), KeyboardInterrupt()), saver)
    with pytest.raises(KeyboardInterrupt):
        harness.work_claim("CLM-1003", first)
    stopped = claim(client, "CLM-1003")
    assert (stopped["status"], stopped["attempts"]) == ("in_progress", 1)

    model = stub(record("decline", 0), AIMessage(content="Decision: decline."))
    assert harness.carry_on(harness.claim_agent(model, saver)) == [
        "CLM-1003  decline  $0.00"
    ]
    finished = claim(client, "CLM-1003")
    assert (finished["status"], finished["attempts"]) == ("decided", 1)
    assert finished["thread_id"] == stopped["thread_id"]
    assert count(decisions) == 1
    _, asked, called, result = model.prompts[0]
    assert asked.content == "Claim CLM-1003"
    assert isinstance(called, AIMessage)
    assert called.tool_calls[0]["name"] == "get_claim"
    assert isinstance(result, ToolMessage)


def test_a_claim_that_fails_with_an_error_starts_afresh(client):
    saver = InMemorySaver()
    outage = RuntimeError("503: The model is unavailable")
    harness.work_claim("CLM-1004", harness.claim_agent(stub(outage), saver))
    failed = claim(client, "CLM-1004")
    assert failed["status"] == "waiting"

    model = stub(*decide("refer", 0))
    harness.work_claim("CLM-1004", harness.claim_agent(model, saver))
    again = claim(client, "CLM-1004")
    assert again["attempts"] == 2
    assert again["thread_id"] != failed["thread_id"]
    assert [m.content for m in model.prompts[0][1:]] == ["Claim CLM-1004"]


def test_a_decision_recorded_before_a_stop_counts_as_done(client, monkeypatch):
    recorded = api.record_decision

    def record_then_stop(*args):
        recorded(*args)
        raise KeyboardInterrupt

    monkeypatch.setattr(api, "record_decision", record_then_stop)
    saver = InMemorySaver()
    first = harness.claim_agent(
        stub(call("get_claim"), record("approve", 420.0)), saver
    )
    with pytest.raises(KeyboardInterrupt):
        harness.work_claim("CLM-1001", first)
    monkeypatch.setattr(api, "record_decision", recorded)

    model = stub(AIMessage(content="Decision: approve."))
    assert harness.carry_on(harness.claim_agent(model, saver)) == [
        "CLM-1001  approve  $420.00"
    ]
    assert count(decisions) == 1
    assert count(payments) == 1
    assert claim(client, "CLM-1001")["payment"]["amount"] == 420.0


def test_a_claim_worked_in_a_queue_run_can_be_resumed(client, monkeypatch):
    saver = InMemorySaver()
    monkeypatch.setattr(harness, "checkpointer", lambda: saver)
    queue = stub(call("work_claim", claim_id="CLM-1002"), AIMessage(content="Done."))
    harness.run_queue(1, queue, stub(*decide("approve", 1350.0)))
    kept = [c.config.get("configurable", {}) for c in saver.list(None)]
    assert {config["checkpoint_ns"] for config in kept} == {""}

    client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
    agent = harness.claim_agent(stub(), saver)
    assert harness.resume_claim("CLM-1002", agent) == "CLM-1002  approve  $1,350.00"
    assert claim(client, "CLM-1002")["status"] == "decided"


def test_a_tool_error_that_isnt_a_refusal_stops_the_claim(client, monkeypatch):
    def lose_the_connection(policy_id):
        raise RuntimeError("The backend went away")

    monkeypatch.setattr(api, "get_policy", lose_the_connection)
    model = stub(call("get_policy", policy_id="POL-2001"), *decide("refer", 0))
    report = harness.work_claim("CLM-1001", harness.claim_agent(model, InMemorySaver()))
    assert report == (
        "CLM-1001  failed: RuntimeError: The backend went away, back in the queue"
    )
    assert len(model.prompts) == 1


def test_a_payment_that_fails_is_made_by_the_next_carry_on(client, monkeypatch):
    saver = InMemorySaver()
    held(client, saver)
    client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
    paying = api.pay_claim

    def lose_the_connection(claim_id, amount):
        raise RuntimeError("The backend went away")

    monkeypatch.setattr(api, "pay_claim", lose_the_connection)
    agent = harness.claim_agent(stub(), saver)
    assert harness.resume_claim("CLM-1002", agent) == (
        "CLM-1002  approve  $1,350.00, not paid: RuntimeError: The backend went away"
    )
    assert claim(client, "CLM-1002")["status"] == "in_progress"

    monkeypatch.setattr(api, "pay_claim", paying)
    assert harness.carry_on(agent) == ["CLM-1002  approve  $1,350.00"]
    paid = claim(client, "CLM-1002")
    assert (paid["status"], paid["attempts"]) == ("decided", 1)
    assert count(payments) == 1


def calls_on_after(decision):
    """A model that records a decision, then calls tools until it's stopped."""
    again = (call("get_claim") for _ in itertools.count())
    return StubModel(messages=itertools.chain([call("get_claim"), decision], again))


def test_an_approval_before_the_call_limit_is_still_paid(client):
    model = calls_on_after(record("approve", 420.0))
    agent = harness.claim_agent(model, InMemorySaver())
    assert harness.work_claim("CLM-1001", agent) == "CLM-1001  approve  $420.00"
    assert len(model.prompts) == harness.CLAIM_MODEL_CALLS
    assert claim(client, "CLM-1001")["payment"]["amount"] == 420.0


def test_a_held_approval_before_the_call_limit_is_paid_after_the_sign_off(client):
    saver = InMemorySaver()
    agent = harness.claim_agent(calls_on_after(record("approve", 1350.0)), saver)
    harness.work_claim("CLM-1002", agent)
    assert state_of(agent, client, "CLM-1002").next == ("sign_off",)
    client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
    resumed = harness.resume_claim("CLM-1002", harness.claim_agent(stub(), saver))
    assert resumed == "CLM-1002  approve  $1,350.00"
    assert count(payments) == 1


def test_a_decision_on_the_last_model_call_is_recorded_and_paid(client):
    reads = [call("get_claim") for _ in range(harness.CLAIM_MODEL_CALLS - 1)]
    model = stub(*reads, record("approve", 420.0))
    agent = harness.claim_agent(model, InMemorySaver())
    assert harness.work_claim("CLM-1001", agent) == "CLM-1001  approve  $420.00"
    assert len(model.prompts) == harness.CLAIM_MODEL_CALLS
    steps = [s["kind"] for s in client.get("/api/claims/CLM-1001/steps").json()]
    assert steps.count("tool_call") == steps.count("tool_result")
