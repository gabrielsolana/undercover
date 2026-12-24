import json
from contextlib import closing

import httpx
import pytest

from agent.model_calls import ModelCalls, ProviderInterrupted, retry_delay
from agent.providers import resolve_settings
from agent.queue import run_queue
from agent.tests.test_agent import calls, decision, evidence, stub
from backend.db import connect
from backend.run_models import NewRun


def test_shared_budget_stops_a_delegated_worker_without_a_claim_failure(api):
    claim_id = "CLM-1001"
    scope = NewRun(claim_ids=[], limit=2)
    budget = ModelCalls(3)
    planner = stub(
        calls(("publish_plan", {"claim_ids": [claim_id, "CLM-1002"]})),
        calls(("work_claim", {"claim_id": claim_id})),
    )
    worker = stub(calls(("get_claim", {})))
    with pytest.raises(ProviderInterrupted, match="budget exhausted"):
        run_queue(
            api,
            scope,
            worker=lambda: worker,
            planner=lambda: planner,
            middleware=(budget,),
        )

    run = api.get("/api/runs/latest").json()
    assert run["state"] == "interrupted"
    assert [item["state"] for item in run["items"]] == ["to_do", "to_do"]
    assert [item["attempts"] for item in run["items"]] == [1, 0]
    claim = api.get(f"/api/claims/{claim_id}").json()
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
    with closing(connect()) as db:
        assert [row[0] for row in db.execute("SELECT state FROM attempts")] == [
            "interrupted"
        ]
    assert budget.used == 3

    # A subsequent run gets both of its normal attempts after the interruption.
    retry = run_queue(
        api, NewRun(claim_ids=[claim_id], limit=0), worker=lambda: stub("No decision.")
    )
    assert retry.items[0].attempts == 2
    assert retry.items[0].state == "left_for_handler"


@pytest.mark.parametrize(
    ("claim_id", "citation", "payout", "expected"),
    [
        ("CLM-1001", (3, "Section 3. Trip Delay"), 420, ("decided", 420)),
        (
            "CLM-1003",
            (7, "Section 7. Emergency Medical"),
            3750,
            ("waiting_for_sign_off", None),
        ),
    ],
)
def test_budget_stop_after_decision_preserves_payment_rules(
    api, claim_id, citation, payout, expected
):
    section, title = citation
    scope = NewRun(claim_ids=[claim_id], limit=0)
    worker = stub(*evidence(section), calls(decision("approve", payout, title)))
    with pytest.raises(ProviderInterrupted, match="budget exhausted"):
        run_queue(api, scope, worker=lambda: worker, middleware=(ModelCalls(3),))

    run = api.get("/api/runs/latest").json()
    assert run["state"] == "interrupted"
    assert run["items"][0]["state"] == "done"
    url = f"/api/claims/{claim_id}"
    original = api.get(url).json()
    assert original["decision"] == "approve"
    assert (original["status"], original["paid_amount"]) == expected
    steps = api.get(f"{url}/steps").json()
    replay = api.post(
        f"/api/runs/{run['run_id']}/interrupt",
        json={"failure": "Replay", "reconcile_payment": True},
    )
    assert replay.raise_for_status().json() == run
    assert api.get(url).json() == original
    assert api.get(f"{url}/steps").json() == steps


@pytest.mark.parametrize(
    ("replies", "retry_after", "limit", "result"),
    [
        ([429, 429], "0", 5, (2, "rate limit")),
        ([429, 429], "0", 1, (1, "budget exhausted")),
        ([429], "120", 5, (1, "rate limit")),
        ([402], "0", 5, (1, "quota or billing")),
        ([401], "0", 5, (1, "access rejected")),
        ([503], "0", 5, (1, "provider is unavailable")),
    ],
)
def test_provider_errors_interrupt_without_fallback(
    api, replies, retry_after, limit, result
):
    expected, message = result
    settings = resolve_settings({"OPENROUTER_API_KEY": "stub"})
    budget = ModelCalls(limit)
    seen = []
    statuses = iter(replies)

    def chat(request):
        seen.append(json.loads(request.content)["model"])
        return httpx.Response(
            next(statuses),
            headers={"Retry-After": retry_after},
            json={"error": {"message": "Stub error"}},
        )

    with (
        httpx.Client(transport=httpx.MockTransport(chat)) as client,
        pytest.raises(
            ProviderInterrupted,
            match=message,
        ),
    ):
        run_queue(
            api,
            NewRun(claim_ids=[], limit=2),
            worker=lambda: settings.make_model(client),
            middleware=(budget,),
        )

    assert seen == ["openrouter/free"] * expected
    assert budget.used == expected
    run = api.get("/api/runs/latest").json()
    assert run["state"] == "interrupted"
    assert run["items"] == []
    assert api.get("/api/claims/CLM-1001").json()["status"] == "waiting"


def test_retry_after_accepts_http_dates_and_invalid_headers():
    assert retry_delay("Sat, 01 Jan 2000 00:00:00 GMT") == 0
    assert retry_delay("tomorrow") == 1
