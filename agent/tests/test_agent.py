from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import main, tools
from agent.queue import run_queue
from backend.models import Claim


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies in place of a real model."""

    def bind_tools(self, tools, **kwargs):
        return self


def stub(*replies):
    return StubModel(messages=iter(replies))


def calls(*tool_calls):
    """A model reply that calls tools, each given as (name, args)."""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": str(i)}
            for i, (name, args) in enumerate(tool_calls)
        ],
    )


def decision(choice, payout, section):
    return (
        "record_decision",
        {
            "decision": choice,
            "payout": payout,
            "reason": "The reason for the decision.",
            "policy_section": section,
            "calculation": str(payout) if payout else "",
        },
    )


READ_EVERYTHING = [
    calls(("get_claim", {})),
    calls(("get_policy", {}), ("get_claim_history", {})),
]


def evidence(section):
    return [
        calls(("read_section", {"source": "wording", "section_id": section})),
        calls(("read_section", {"source": "manual", "section_id": 4})),
    ]


def test_run_approves_and_pays(api):
    llm = stub(
        *READ_EVERYTHING,
        *evidence(3),
        calls(decision("approve", 420, "Section 3. Trip Delay")),
        calls(("pay_claim", {"amount": 420})),
        AIMessage(content="Approved: $420.00."),
    )

    assert run_queue(api, ["CLM-1001"], 0, worker=lambda: llm).state == "finished"

    claim = api.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "decided"
    assert claim["decision"] == "approve"
    assert claim["paid_amount"] == 420.0
    steps = api.get("/api/claims/CLM-1001/steps").json()
    reads = [step["evidence"] for step in steps if step["kind"] == "section_read"]
    assert [(item["source"], item["section_id"]) for item in reads] == [
        ("wording", 3),
        ("manual", 4),
    ]
    assert claim["manual_version"] == "2026.2"
    assert claim["calculation"] == "420"
    assert steps[0]["text"] == "get_claim()"
    assert steps[1]["text"].startswith('{"claim_id":"CLM-1001"')
    assert steps[2]["text"] == "get_policy()"
    assert steps[-1]["text"] == "Approved: $420.00."


def test_payment_over_the_limit_is_blocked(api):
    llm = stub(
        calls(("get_claim", {})),
        *evidence(7),
        calls(decision("approve", 3750, "Section 7. Emergency Medical")),
        calls(("pay_claim", {"amount": 3750})),
        AIMessage(content="Approved: $3,750.00, waiting for sign-off."),
    )

    run_queue(api, ["CLM-1003"], 0, worker=lambda: llm)

    claim = api.get("/api/claims/CLM-1003").json()
    assert claim["status"] == "waiting_for_sign_off"
    assert claim["paid_amount"] is None
    results = [
        step["text"]
        for step in api.get("/api/claims/CLM-1003/steps").json()
        if step["kind"] == "tool_result"
    ]
    assert "needs a handler's sign-off" in results[-1]


def test_run_declines(api):
    llm = stub(
        calls(("get_claim", {})),
        *evidence(5),
        calls(decision("decline", 0, "Section 5. Baggage and Personal Effects")),
        AIMessage(content="Declined."),
    )

    run_queue(api, ["CLM-1007"], 0, worker=lambda: llm)

    claim = api.get("/api/claims/CLM-1007").json()
    assert claim["status"] == "decided"
    assert claim["decision"] == "decline"
    assert claim["paid_amount"] is None


def test_tools_act_only_on_the_claim_being_worked(api):
    claim = Claim.model_validate(api.get("/api/claims/CLM-1001").json())
    by_name = {tool.name: tool for tool in tools.make_tools(claim, "attempt-1")}
    for name in (
        "get_claim",
        "get_policy",
        "get_claim_history",
        "record_decision",
        "pay_claim",
    ):
        assert not {"claim_id", "policy_id", "customer_id"} & set(by_name[name].args)
    assert "POL-2001" in by_name["get_policy"].invoke({"policy_id": "POL-2002"})
    assert "CUS-3001" in by_name["get_claim_history"].invoke(
        {"customer_id": "CUS-3002"}
    )
    assert not any("sign" in name for name in by_name)


def test_instructions_come_from_the_backend(api):
    instructions = api.get("/api/instructions").json()
    assert instructions["queue"].startswith("# Running the queue")
    assert instructions["claim"].startswith("# Working one claim")
    assert "Version 2026.1" not in instructions["claim"]
    assert "Version 2026.2" not in instructions["claim"]


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == "deepseek/deepseek-v4.1-flash"
    assert main.model().reasoning_effort == "low"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
    assert main.model().reasoning_effort is None
