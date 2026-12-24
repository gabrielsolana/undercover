from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import main, tools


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
        },
    )


READ_EVERYTHING = [
    calls(("get_claim", {})),
    calls(
        ("get_policy", {"policy_id": "POL-2001"}),
        ("get_claim_history", {"customer_id": "CUS-3001"}),
    ),
]


def test_run_approves_and_pays(api):
    llm = stub(
        *READ_EVERYTHING,
        calls(decision("approve", 420, "Section 3. Trip Delay")),
        calls(("pay_claim", {"amount": 420})),
        AIMessage(content="Approved: $420.00."),
    )

    assert main.run("CLM-1001", "thread-1", llm) == "Approved: $420.00."

    claim = api.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "decided"
    assert claim["decision"] == "approve"
    assert claim["paid_amount"] == 420.0
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert [step["kind"] for step in steps] == [
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_call",
        "tool_result",
        "tool_result",
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_result",
        "message",
    ]
    assert steps[0]["text"] == "get_claim()"
    assert steps[1]["text"].startswith('{"claim_id":"CLM-1001"')
    assert steps[2]["text"] == 'get_policy(policy_id="POL-2001")'
    assert steps[-1]["text"] == "Approved: $420.00."


def test_payment_over_the_limit_is_blocked(api):
    llm = stub(
        calls(("get_claim", {})),
        calls(decision("approve", 3750, "Section 7. Emergency Medical")),
        calls(("pay_claim", {"amount": 3750})),
        AIMessage(content="Approved: $3,750.00, waiting for sign-off."),
    )

    main.run("CLM-1003", "thread-1", llm)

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
        calls(decision("decline", 0, "Section 5. Baggage and Personal Effects")),
        AIMessage(content="Declined."),
    )

    main.run("CLM-1007", "thread-1", llm)

    claim = api.get("/api/claims/CLM-1007").json()
    assert claim["status"] == "decided"
    assert claim["decision"] == "decline"
    assert claim["paid_amount"] is None


def test_tools_act_only_on_the_claim_being_worked():
    by_name = {tool.name: tool for tool in tools.make_tools("CLM-1001", "attempt-1")}
    assert set(by_name) == {
        "get_claim",
        "get_policy",
        "get_claim_history",
        "record_decision",
        "pay_claim",
    }
    for name in ["get_claim", "record_decision", "pay_claim"]:
        assert "claim_id" not in by_name[name].args


def test_the_agent_cannot_sign_off():
    assert all(
        "sign" not in tool.name for tool in tools.make_tools("CLM-1001", "attempt-1")
    )


def test_instructions_come_from_the_backend(api):
    instructions = api.get("/api/instructions").json()["instructions"]
    assert instructions.startswith("# The UnderCover Agent")
    assert "Version 2026.1" in instructions


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == "openai/gpt-6-luna"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
