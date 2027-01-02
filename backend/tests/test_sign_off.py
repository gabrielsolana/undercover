import sqlite3
from contextlib import closing

import httpx
from sqlalchemy import func, select

from backend import agent_service
from backend.database import decisions, engine, payments
from backend.tests.claim_requests import decide, pay, sign_off, start

TELL_THE_AGENT = agent_service.resume_claim


def held(client, claim_id="CLM-1002", payout=1350.0):
    start(client, claim_id)
    return decide(client, claim_id, "approve", payout)


def count(table):
    with engine().connect() as db:
        return db.execute(select(func.count()).select_from(table)).scalar_one()


def test_a_payout_over_the_limit_needs_a_sign_off_whatever_its_state(client, database):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE settings SET payout_approval_limit = 100")
    response = pay(client, "CLM-1001", 420.0)
    assert response.status_code == 403
    assert (
        response.json()["detail"] == "A payout over $100.00 needs a handler's sign-off"
    )


def test_a_sign_off_is_recorded_and_pays_nothing(client, agent_told):
    held(client)
    claim = sign_off(client, "CLM-1002", "HND-01").json()
    assert claim["status"] == "in_progress"
    assert claim["decision"]["signed_off_by"] == "Dana Whitfield"
    assert claim["decision"]["signed_off_at"]
    assert claim["payment"] is None
    assert agent_told == ["CLM-1002"]
    assert sign_off(client, "CLM-1002", "HND-01").status_code == 409


def test_a_signed_off_payout_is_paid_with_the_sign_off(client):
    held(client)
    signed = sign_off(client, "CLM-1002", "HND-01").json()["decision"]
    response = pay(client, "CLM-1002", 1350.0)
    assert response.status_code == 200
    assert response.json()["signed_off_by"] == "Dana Whitfield"
    assert response.json()["signed_off_at"] == signed["signed_off_at"]
    claim = client.get("/api/claims/CLM-1002").json()
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 1350.0


def test_the_same_decision_again_counts_as_done(client):
    first = held(client).json()
    again = decide(client, "CLM-1002", "approve", 1350.0)
    assert again.status_code == 200
    assert again.json()["decision"] == first["decision"]
    assert count(decisions) == 1


def test_a_different_decision_on_a_decided_claim_is_refused(client):
    held(client)
    for decision, payout in (("approve", 1200.0), ("decline", 0)):
        response = decide(client, "CLM-1002", decision, payout)
        assert response.status_code == 409
        assert response.json()["detail"] == (
            "Claim CLM-1002 already has a different decision"
        )
    assert client.get("/api/claims/CLM-1002").json()["decision"]["payout"] == 1350.0
    assert count(decisions) == 1


def test_a_refused_sign_off_tells_the_agent_nothing(client, database, agent_told):
    assert sign_off(client, "CLM-1002", "HND-01").status_code == 409
    held(client)
    response = sign_off(client, "CLM-1002", "HND-99")
    assert response.status_code == 404
    assert response.json()["detail"] == "Handler HND-99 not found"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE handlers SET can_approve_over_limit = 0")
    assert sign_off(client, "CLM-1002", "HND-01").status_code == 403
    assert agent_told == []
    claim = client.get("/api/claims/CLM-1002").json()
    assert claim["status"] == "waiting_for_sign_off"
    assert claim["decision"]["signed_off_by"] is None


def test_the_same_payment_again_counts_as_done(client):
    start(client, "CLM-1001")
    decide(client, "CLM-1001", "approve", 420.0)
    first = pay(client, "CLM-1001", 420.0).json()
    again = pay(client, "CLM-1001", 420.0)
    assert again.status_code == 200
    assert again.json() == first
    assert pay(client, "CLM-1001", 400.0).status_code == 422
    assert count(payments) == 1


def test_the_agent_is_told_once_the_sign_off_is_saved(client, monkeypatch):
    seen = []

    def read_the_claim(claim_id):
        seen.append(client.get(f"/api/claims/{claim_id}").json()["decision"])

    monkeypatch.setattr(agent_service, "resume_claim", read_the_claim)
    held(client)
    sign_off(client, "CLM-1002", "HND-01")
    assert [decision["signed_off_by"] for decision in seen] == ["Dana Whitfield"]


def test_the_sign_off_stands_when_the_agent_cant_be_reached(client, monkeypatch):
    def refuse(*args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(agent_service, "resume_claim", TELL_THE_AGENT)
    monkeypatch.setattr(agent_service.httpx, "post", refuse)
    held(client)
    response = sign_off(client, "CLM-1002", "HND-01")
    assert response.status_code == 200
    claim = client.get("/api/claims/CLM-1002").json()
    assert claim["decision"]["signed_off_by"] == "Dana Whitfield"


def test_the_agent_is_asked_to_resume_the_claim(monkeypatch):
    sent = []

    def post(url, timeout):
        sent.append(url)
        return httpx.Response(202, request=httpx.Request("POST", url))

    monkeypatch.setattr(agent_service.httpx, "post", post)
    TELL_THE_AGENT("CLM-1002")
    assert sent == [f"{agent_service.AGENT_URL}/claims/CLM-1002/resume"]
