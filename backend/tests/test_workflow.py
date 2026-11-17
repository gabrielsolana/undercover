from contextlib import closing

from backend.db import connect


def decide(client, claim_id, decision="approve", payout=420.0):
    client.post(f"/api/claims/{claim_id}/start")
    return client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "decision": decision,
            "payout": payout,
            "reason": "The delay is covered. The costs are within the limit.",
            "policy_section": "Section 3. Trip Delay",
        },
    )


def test_work_a_claim_through_to_payment(client):
    started = client.post("/api/claims/CLM-1001/start").json()
    assert started["status"] == "in_progress"

    for kind, text in [("tool_call", "get_claim()"), ("tool_result", "CLM-1001")]:
        client.post("/api/claims/CLM-1001/steps", json={"kind": kind, "text": text})
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [step["text"] for step in steps] == ["get_claim()", "CLM-1001"]
    assert steps[0]["kind"] == "tool_call"
    assert steps[0]["step_id"] < steps[1]["step_id"]

    decided = client.post(
        "/api/claims/CLM-1001/decision",
        json={
            "decision": "approve",
            "payout": 420,
            "reason": "The delay is covered.",
            "policy_section": "Section 3. Trip Delay",
        },
    ).json()
    assert decided["status"] == "decided"
    assert decided["payout"] == 420.0
    assert decided["policy_section"] == "Section 3. Trip Delay"
    assert decided["paid_amount"] is None

    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 420}).json()
    assert paid["paid_amount"] == 420.0
    assert paid["paid_at"] is not None


def test_the_limit_itself_needs_no_sign_off(client):
    assert decide(client, "CLM-1001", payout=1000).json()["status"] == "decided"
    paid = client.post("/api/claims/CLM-1001/payment", json={"amount": 1000})
    assert paid.json()["paid_amount"] == 1000.0


def test_over_the_limit_waits_for_sign_off(client):
    claim = decide(client, "CLM-1002", payout=1000.01).json()
    assert claim["status"] == "waiting_for_sign_off"


def test_payment_over_the_limit_is_blocked_until_sign_off(client):
    decide(client, "CLM-1002", payout=1100)

    blocked = client.post("/api/claims/CLM-1002/payment", json={"amount": 1100})
    assert blocked.status_code == 409
    assert "sign-off" in blocked.json()["detail"]
    assert client.get("/api/claims/CLM-1002").json()["paid_amount"] is None

    signed = client.post(
        "/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-01"}
    ).json()
    assert signed["status"] == "decided"
    assert signed["paid_amount"] == 1100.0
    assert signed["signed_off_by"] == "HND-01"
    assert signed["signed_off_at"] is not None


def test_only_the_approved_payout_is_paid_once(client):
    decide(client, "CLM-1001", payout=420)
    wrong = client.post("/api/claims/CLM-1001/payment", json={"amount": 500})
    assert wrong.status_code == 409
    assert (
        wrong.json()["detail"] == "The payment must be the approved payout of $420.00"
    )

    client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    twice = client.post("/api/claims/CLM-1001/payment", json={"amount": 420})
    assert twice.status_code == 409


def test_declined_and_referred_claims_are_not_paid(client):
    decide(client, "CLM-1001", decision="decline", payout=0)
    decide(client, "CLM-1003", decision="refer", payout=0)
    for claim_id in ["CLM-1001", "CLM-1003", "CLM-1004"]:
        response = client.post(f"/api/claims/{claim_id}/payment", json={"amount": 1})
        assert response.status_code == 409


def test_a_decline_has_no_payout(client):
    assert decide(client, "CLM-1001", decision="decline", payout=50).status_code == 422


def test_decisions_only_on_claims_in_progress(client):
    body = {
        "decision": "decline",
        "payout": 0,
        "reason": "Not covered.",
        "policy_section": "Section 9. General exclusions",
    }
    waiting = client.post("/api/claims/CLM-1001/decision", json=body)
    assert waiting.status_code == 409
    assert waiting.json()["detail"] == "Claim CLM-1001 is waiting, not in progress"

    decide(client, "CLM-1003", decision="decline", payout=0)
    assert client.post("/api/claims/CLM-1003/decision", json=body).status_code == 409


def test_only_a_waiting_claim_starts(client):
    client.post("/api/claims/CLM-1001/start")
    assert client.post("/api/claims/CLM-1001/start").status_code == 409


def test_sign_off_rules(client):
    decide(client, "CLM-1002", payout=1500)
    unknown = client.post("/api/claims/CLM-1002/sign-off", json={"handler_id": "X"})
    assert unknown.status_code == 404

    with closing(connect()) as db:
        db.execute("UPDATE handlers SET can_approve_over_limit = 0")
        db.commit()
    refused = client.post(
        "/api/claims/CLM-1002/sign-off", json={"handler_id": "HND-02"}
    )
    assert refused.status_code == 403

    not_waiting = client.post(
        "/api/claims/CLM-1001/sign-off", json={"handler_id": "HND-01"}
    )
    assert not_waiting.status_code == 409
    assert (
        not_waiting.json()["detail"]
        == "Claim CLM-1001 is waiting, not waiting for sign-off"
    )


def test_steps_for_an_unknown_claim(client):
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404
