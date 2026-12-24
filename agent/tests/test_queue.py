from contextlib import closing

import pytest

from agent import __main__ as queue
from backend.db import connect


@pytest.fixture
def worked(api, monkeypatch):
    """Stub the agent's run, and record the claims it is given."""
    claim_ids = []
    monkeypatch.setattr(queue, "run", lambda claim_id, _: claim_ids.append(claim_id))
    return claim_ids


def test_works_every_waiting_claim_in_order(api, worked, capsys):
    with closing(connect()) as db, db:
        db.execute(
            "UPDATE claims SET status = 'in_progress' WHERE claim_id = 'CLM-1001'"
        )
    queue.main([])
    assert worked == [f"CLM-{n}" for n in range(1002, 1026)]
    assert capsys.readouterr().out.startswith("CLM-1002: no decision, waiting\n")


def test_works_the_claims_named(api, worked):
    queue.main(["CLM-1003", "CLM-1005"])
    assert worked == ["CLM-1003", "CLM-1005"]


def test_outcome():
    claim = {
        "claim_id": "CLM-1001",
        "status": "decided",
        "decision": "approve",
        "payout": 1250.0,
        "paid_amount": 1250.0,
    }
    assert queue.outcome(claim) == "CLM-1001: approve $1,250.00, paid"
    waiting = claim | {"status": "waiting_for_sign_off", "paid_amount": None}
    assert queue.outcome(waiting) == "CLM-1001: approve $1,250.00, waiting for sign-off"
    unpaid = claim | {"paid_amount": None}
    assert queue.outcome(unpaid) == "CLM-1001: approve $1,250.00, not paid"
    assert queue.outcome(claim | {"decision": "refer"}) == "CLM-1001: refer"
