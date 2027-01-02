from contextlib import contextmanager

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import func, select

from agent import harness, service
from agent.tests.stub_model import decide, stub
from backend.database import engine, payments
from backend.tests.api_rules import check_api_rules


@contextmanager
def the_service(monkeypatch, saver, llm=stub):
    """The agent's service, on a stub model and the given saver, once it has
    carried on at startup, so its thread never outlives the test."""
    monkeypatch.setattr(service, "model", llm)
    monkeypatch.setattr(service, "checkpointer", lambda: saver)
    with TestClient(service.app) as agent_service:
        service.app.state.carrying.join()
        yield agent_service


def test_a_resume_pays_the_signed_off_claim(client, monkeypatch):
    saver = InMemorySaver()
    agent = harness.claim_agent(stub(*decide("approve", 1350.0)), saver)
    harness.work_claim("CLM-1002", agent)
    with the_service(monkeypatch, saver) as agent_service:
        client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"})
        response = agent_service.post("/claims/CLM-1002/resume")
    assert response.status_code == 202
    assert response.json() == {"claim_id": "CLM-1002", "status": "accepted"}
    paid = client.get("/api/claims/CLM-1002").json()
    assert paid["status"] == "decided"
    assert paid["payment"]["signed_off_by"] == "Dana Whitfield"
    with engine().connect() as db:
        assert db.execute(select(func.count()).select_from(payments)).scalar_one() == 1


def refers():
    return stub(*decide("refer", 0))


def test_the_service_carries_on_when_it_starts(client, monkeypatch):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "stopped"})
    with the_service(monkeypatch, InMemorySaver(), refers):
        pass
    claim = client.get("/api/claims/CLM-1001").json()
    assert (claim["status"], claim["attempts"]) == ("decided", 1)


def test_health(monkeypatch):
    with the_service(monkeypatch, InMemorySaver()) as agent_service:
        assert agent_service.get("/health").json() == {"status": "ok"}


def test_every_operation_follows_the_api_rules(monkeypatch):
    with the_service(monkeypatch, InMemorySaver()) as agent_service:
        check_api_rules(agent_service)
