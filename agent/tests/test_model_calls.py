import json
from contextlib import closing
from unittest.mock import Mock

import httpx
import pytest

from agent import __main__ as cli
from agent.model_calls import ModelCalls, ProviderInterrupted, retry_delay
from agent.providers import free_router_alternate, resolve_settings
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
    settings = resolve_settings(
        {"OPENROUTER_API_KEY": "stub"}, provider="openrouter-free"
    )

    def unexpected_fallback():
        pytest.fail("Non-404 errors must not change the model")

    budget = ModelCalls(limit, fallback=unexpected_fallback)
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


def chat_reply(name=None, args=None):
    message: dict[str, object] = {"role": "assistant", "content": "Done"}
    if name:
        message["content"] = None
        message["tool_calls"] = [
            {
                "id": f"call-{name}-{json.dumps(args, sort_keys=True)}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ]
    return httpx.Response(
        200,
        json={
            "choices": [
                {"message": message, "finish_reason": "tool_calls" if name else "stop"}
            ]
        },
    )


def free_entry(name, *, context=65536, tools=True, request_price="0"):
    return {
        "id": name,
        "context_length": context,
        "pricing": {"prompt": "0", "completion": "0", "request": request_price},
        "supported_parameters": ["tools"] if tools else [],
    }


def test_cli_recovers_from_free_router_404_and_keeps_scope(api, monkeypatch, capsys):
    claim_id = "CLM-1001"
    alternate = "example/large:free"
    replies = iter(
        [
            chat_reply("publish_plan", {"claim_ids": [claim_id]}),
            chat_reply("work_claim", {"claim_id": claim_id}),
            chat_reply("read_section", {"source": "wording", "section_id": 3}),
            httpx.Response(404, json={"error": {"message": "Stub endpoint shortage"}}),
            chat_reply("read_section", {"source": "manual", "section_id": 4}),
            chat_reply(*decision("approve", 420, "Section 3. Trip Delay")),
            chat_reply(),
            chat_reply(),
        ]
    )
    sent = []
    catalog_calls = []

    def route(request):
        if request.url.path.endswith("/models"):
            catalog_calls.append(request)
            return httpx.Response(
                200,
                json={
                    "data": [
                        free_entry(
                            "example/no-tools:free", context=900000, tools=False
                        ),
                        free_entry("example/paid", context=800000),
                        {
                            **free_entry("example/variable:free", context=750000),
                            "pricing": {
                                "prompt": "0",
                                "completion": "0",
                                "overrides": [
                                    {"min_prompt_tokens": 1000, "prompt": "0.1"}
                                ],
                            },
                        },
                        free_entry(
                            "example/request-fee:free",
                            context=700000,
                            request_price="0.1",
                        ),
                        free_entry("example/small:free"),
                        free_entry(alternate, context=128000),
                    ]
                },
            )
        body = json.loads(request.content)
        sent.append(body)
        assert body["provider"]["max_price"] == {
            "prompt": 0,
            "completion": 0,
            "request": 0,
        }
        assert body["provider"]["require_parameters"] is True
        assert body["tools"]
        return next(replies)

    inference = httpx.Client(transport=httpx.MockTransport(route))
    monkeypatch.setattr(
        cli, "httpx", Mock(wraps=httpx, Client=Mock(return_value=inference))
    )
    monkeypatch.setattr(cli, "load_dotenv", lambda **_: None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    assert (
        cli.main(
            [
                "--provider",
                "openrouter-free",
                "--model",
                "openrouter/free",
                "--limit",
                "1",
                "--max-model-calls",
                "8",
            ]
        )
        == 0
    )
    assert [body["model"] for body in sent] == ["openrouter/free"] * 4 + [alternate] * 4
    assert sent[3]["messages"] == sent[4]["messages"]
    assert len(catalog_calls) == 1
    assert "Authorization" not in catalog_calls[0].headers
    output = capsys.readouterr().out
    assert "HTTP 404. Using example/large:free" in output
    assert "Model calls attempted: 8 / 8" in output
    run = api.get("/api/runs/latest").json()
    assert run["state"] == "finished"
    assert [item["attempts"] for item in run["items"]] == [1]
    claim = api.get(f"/api/claims/{claim_id}").json()
    assert claim["paid_amount"] == 420
    steps = api.get(f"/api/claims/{claim_id}/steps").json()
    assert sum(step["kind"] == "section_read" for step in steps) == 2


@pytest.mark.parametrize(
    ("available", "limit", "expected"),
    [
        (False, 5, "No alternative free model"),
        (True, 5, "HTTP 404, request req-abc123"),
        (True, 1, "budget exhausted"),
    ],
)
def test_free_router_404_stops_without_a_working_verified_alternative(
    api, available, limit, expected
):
    settings = resolve_settings(
        {"OPENROUTER_API_KEY": "stub"}, provider="openrouter-free"
    )
    models = []

    def route(request):
        if request.url.path.endswith("/models"):
            entry = free_entry("example/backup:free", tools=available)
            return httpx.Response(200, json={"data": [entry]})
        models.append(json.loads(request.content)["model"])
        return httpx.Response(
            404,
            headers={"x-request-id": "req-abc123"},
            json={"error": {"message": "Private prompt content must not be logged"}},
        )

    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        budget = ModelCalls(
            limit, fallback=lambda: free_router_alternate(settings, client)
        )
        with pytest.raises(ProviderInterrupted, match=expected) as failure:
            run_queue(
                api,
                NewRun(claim_ids=["CLM-1001"], limit=0),
                worker=lambda: settings.make_model(client),
                middleware=(budget,),
            )
    assert "Private prompt" not in str(failure.value)
    assert models == (
        ["openrouter/free", "example/backup:free"]
        if available and limit > 1
        else ["openrouter/free"]
    )
    assert api.get("/api/runs/latest").json()["state"] == "interrupted"
    assert api.get("/api/claims/CLM-1001").json()["status"] == "waiting"
