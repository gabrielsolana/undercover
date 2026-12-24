from contextlib import closing
from types import SimpleNamespace
from uuid import uuid4

from backend import harness
from backend.db import connect
from backend.tests.test_runs import start

CLAIM = "CLM-1001"
OTHER = "CLM-1002"


def plan(client, *ids):
    run_id = start(client, ids=list(ids))["run_id"]
    base = f"/api/runs/{run_id}"
    assert client.put(f"{base}/plan", json={"claim_ids": list(ids)}).is_success
    return base


def begin(client, run, claim_id=CLAIM, attempt_id=None):
    return client.post(
        f"{run}/attempts",
        json={"claim_id": claim_id, "attempt_id": attempt_id or str(uuid4())},
    )


def finish(client, run, attempt_id, failure="", reconcile=True):
    return client.post(
        f"{run}/attempts/{attempt_id}/finish",
        json={"failure": failure, "reconcile_payment": reconcile},
    )


def get(client, claim_id=CLAIM):
    return client.get(f"/api/claims/{claim_id}").json()


def decide(client, attempt, decision="approve", payout=420.0, claim_id=CLAIM):
    for source, section in [("wording", 3), ("manual", 4)]:
        client.post(
            f"/api/claims/{claim_id}/guidance/{source}/{section}",
            json={"attempt_id": attempt},
        )
    return client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "attempt_id": attempt,
            "decision": decision,
            "payout": payout,
            "reason": "The delay is covered. The costs are within the limit.",
            "policy_section": "Section 3. Trip Delay",
            "calculation": str(payout) if payout else "",
        },
    )


def pay(client, attempt, amount, claim_id=CLAIM):
    return client.post(
        f"/api/claims/{claim_id}/payment",
        json={"attempt_id": attempt, "amount": amount},
    )


def test_work_a_claim_through_to_payment(client):
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    assert get(client)["status"] == "in_progress"
    for kind, text in [("tool_call", "get_claim()"), ("tool_result", "CLM-1001")]:
        event = {"kind": kind, "text": text, "attempt_id": attempt}
        assert client.post(f"/api/claims/{CLAIM}/steps", json=event).is_success
    steps = client.get(f"/api/claims/{CLAIM}/steps").json()
    assert [step["text"] for step in steps] == ["get_claim()", "CLM-1001"]
    assert all(step["attempt_id"] == attempt for step in steps)
    decided = decide(client, attempt).json()
    assert decided["status"] == "decided"
    assert decided["payout"] == 420.0
    assert decided["paid_amount"] is None
    assert (
        pay(client, attempt, 500).json()["detail"]
        == "The payment must be the approved payout of $420.00"
    )
    paid = pay(client, attempt, 420).json()
    assert paid["paid_amount"] == 420.0
    assert pay(client, attempt, 420).status_code == 409
    assert decide(client, attempt).status_code == 409
    finalized = finish(client, run, attempt, "Lost payment response.").json()
    assert finalized["state"] == "done"
    assert finish(client, run, attempt).json() == finalized
    stored = get(client)
    assert stored["decided_at"] == decided["decided_at"]
    assert stored["paid_at"] == paid["paid_at"]


def test_the_limit_itself_needs_no_sign_off(client):
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    assert decide(client, attempt, payout=1000).json()["status"] == "decided"
    assert (
        finish(
            client, run, attempt, "Worker timed out after recording decision."
        ).json()["state"]
        == "done"
    )
    assert get(client)["paid_amount"] == 1000


def test_payment_over_the_limit_is_blocked_until_sign_off(client):
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    assert (
        decide(client, attempt, payout=1000.01).json()["status"]
        == "waiting_for_sign_off"
    )
    blocked = pay(client, attempt, 1000.01)
    assert blocked.status_code == 409
    assert "sign-off" in blocked.json()["detail"]
    assert "waiting for sign-off" in finish(client, run, attempt).json()["outcome"]
    assert get(client)["paid_amount"] is None
    signed = client.post(
        f"/api/claims/{CLAIM}/sign-off", json={"handler_id": "HND-01"}
    ).json()
    assert signed["status"] == "decided"
    assert signed["paid_amount"] == 1000.01
    assert signed["signed_off_by"] == "HND-01"


def test_declined_and_referred_claims_are_not_paid(client):
    run = plan(client, CLAIM, OTHER)
    for claim_id, decision in [(CLAIM, "decline"), (OTHER, "refer")]:
        attempt = begin(client, run, claim_id).json()["attempt_id"]
        assert decide(client, attempt, decision, 50, claim_id).status_code == 422
        assert decide(client, attempt, decision, 0, claim_id).is_success
        assert pay(client, attempt, 1, claim_id).status_code == 409
        assert finish(client, run, attempt).json()["state"] == "done"
    assert client.post(f"{run}/finish").json()["state"] == "finished"


def test_attempt_ownership_and_retry_are_enforced(client):
    run = plan(client, CLAIM, OTHER)
    assert decide(client, "no-owner").status_code == 409
    first = begin(client, run, attempt_id="a").json()
    assert begin(client, run, attempt_id="a").json() == first
    assert begin(client, run, OTHER).status_code == 409
    assert decide(client, "a", claim_id=OTHER).status_code == 409
    assert finish(client, run, "a", "Worker timed out.").json()["state"] == "failed"
    assert get(client)["status"] == "waiting"
    assert client.put(f"{run}/plan", json={"claim_ids": [OTHER]}).status_code == 422
    assert begin(client, run, attempt_id="a").status_code == 409
    second = begin(client, run, attempt_id="b").json()
    assert second["state"] == "active"
    assert decide(client, "a").status_code == 409
    assert decide(client, "b").is_success
    assert finish(client, run, "b").json()["state"] == "done"
    for expected in ("waiting", "needs_handler"):
        attempt = begin(client, run, OTHER).json()["attempt_id"]
        assert (
            finish(client, run, attempt, "Worker ended early.").json()["state"]
            == "failed"
        )
        assert get(client, OTHER)["status"] == expected
    assert get(client, OTHER)["decision"] is None
    assert client.get(run).json()["items"][1]["state"] == "left_for_handler"
    assert client.post(f"{run}/finish").is_success
    assert OTHER not in start(client)["eligible"]


def test_unresolved_payment_remains_a_decision(client):
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    assert decide(client, attempt).is_success
    reply = finish(client, run, attempt, reconcile=False).json()
    claim = get(client)
    assert reply["state"] == "attention"
    assert claim["decision"] == "approve"
    assert claim["paid_amount"] is None
    assert "handler" in claim["attention"]
    assert client.get(run).json()["items"][0]["state"] == "left_for_handler"


def test_lease_recovery_refuses_stale_attempts(client, monkeypatch):
    clock = SimpleNamespace(value=1000)
    monkeypatch.setattr(harness, "time", SimpleNamespace(time=lambda: clock.value))
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    clock.value += harness.LEASE_SECONDS - 1
    assert client.post(f"{run}/heartbeat").is_success
    clock.value += 2
    assert (
        client.post("/api/runs", json={"limit": 0, "claim_ids": []}).status_code == 409
    )
    clock.value += harness.LEASE_SECONDS
    assert decide(client, attempt).status_code == 409
    later = start(client)
    assert CLAIM in later["eligible"]
    assert client.get(run).json()["state"] == "interrupted"
    assert get(client)["status"] == "waiting"
    assert finish(client, run, attempt).json()["state"] == "failed"


def test_sign_off_rules(client):
    run = plan(client, OTHER)
    attempt = begin(client, run, OTHER).json()["attempt_id"]
    assert decide(client, attempt, payout=1500, claim_id=OTHER).is_success
    unknown = client.post(f"/api/claims/{OTHER}/sign-off", json={"handler_id": "X"})
    assert unknown.status_code == 404
    with closing(connect()) as db, db:
        db.execute("UPDATE handlers SET can_approve_over_limit = 0")
    refused = client.post(
        f"/api/claims/{OTHER}/sign-off", json={"handler_id": "HND-02"}
    )
    assert refused.status_code == 403
    not_waiting = client.post(
        f"/api/claims/{CLAIM}/sign-off", json={"handler_id": "HND-01"}
    )
    assert not_waiting.status_code == 409
    assert (
        not_waiting.json()["detail"]
        == "Claim CLM-1001 is waiting, not waiting for sign-off"
    )


def test_steps_for_an_unknown_claim(client):
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404
