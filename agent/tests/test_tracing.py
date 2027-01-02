from contextlib import contextmanager

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from agent import harness
from agent.tests.stub_model import call, decide, stub


@contextmanager
def seen_sessions(monkeypatch):
    """Keep the Langfuse session each claim's work is traced in."""
    sessions = []

    @contextmanager
    def propagate_attributes(session_id):
        sessions.append(session_id)
        yield

    monkeypatch.setattr(harness, "propagate_attributes", propagate_attributes)
    yield sessions


def thread_of(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()["thread_id"]


def test_a_claim_is_traced_in_a_session_for_its_claim_and_thread(client, monkeypatch):
    with seen_sessions(monkeypatch) as sessions:
        agent = harness.claim_agent(stub(*decide("refer", 0)), InMemorySaver())
        harness.work_claim("CLM-1003", agent)
    assert sessions == [f"CLM-1003/{thread_of(client, 'CLM-1003')}"]


def test_a_claim_in_a_queue_run_gets_its_own_session(client, monkeypatch):
    queue = stub(call("work_claim", claim_id="CLM-1003"), AIMessage(content="Done."))
    with seen_sessions(monkeypatch) as sessions:
        harness.run_queue(1, queue, stub(*decide("refer", 0)))
    assert sessions == [f"CLM-1003/{thread_of(client, 'CLM-1003')}"]


def test_work_after_a_sign_off_is_traced_in_the_same_session(client, monkeypatch):
    saver = InMemorySaver()
    agent = harness.claim_agent(stub(*decide("approve", 1350.0)), saver)
    client.post("/api/claims/CLM-1002/start", json={"thread_id": "held"})
    with seen_sessions(monkeypatch) as sessions:
        harness.resume_claim("CLM-1002", agent)
        client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
        harness.resume_claim("CLM-1002", harness.claim_agent(stub(), saver))
    assert sessions == ["CLM-1002/held", "CLM-1002/held"]
    assert client.get("/api/claims/CLM-1002").json()["status"] == "decided"


def test_langfuse_gets_the_work_when_its_keys_are_set(monkeypatch):
    handler = object()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setattr(harness, "CallbackHandler", lambda: handler)
    assert harness.tracing() == {"callbacks": [handler]}


def test_no_tracing_without_langfuse_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    assert harness.tracing() == {}
