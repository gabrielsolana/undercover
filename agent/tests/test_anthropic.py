import json

import httpx2 as httpx
import pytest
from langchain_core.tools import tool

from agent.model_calls import ModelCalls, ProviderInterrupted
from agent.providers import resolve_settings
from agent.queue import run_queue
from backend.run_models import NewRun

SETTINGS = resolve_settings({"ANTHROPIC_API_KEY": "stub-anthropic-key"})


@pytest.fixture
def messages(monkeypatch):
    def mock(respond):
        def route(request):
            assert str(request.url) == "https://api.anthropic.com/v1/messages"
            assert request.headers["x-api-key"] == "stub-anthropic-key"
            payload = json.loads(request.content)
            assert payload["model"] == "claude-sonnet-5-5"
            assert payload["max_tokens"] == 4096
            assert "provider" not in payload
            return respond(payload)

        client = httpx.Client(transport=httpx.MockTransport(route))
        monkeypatch.setattr(
            "langchain_anthropic.chat_models._get_default_httpx_client",
            lambda **_: client,
        )
        return client

    return mock


def test_native_messages_sends_tools_and_parses_a_tool_call(messages):
    @tool
    def check(value: int) -> int:
        """Return a value."""
        return value

    def respond(payload):
        assert payload["tools"][0]["name"] == "check"
        assert payload["tools"][0]["input_schema"]["required"] == ["value"]
        return httpx.Response(
            200,
            json={
                "type": "message",
                "id": "msg_stub",
                "role": "assistant",
                "model": SETTINGS.name,
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_stub",
                        "name": "check",
                        "input": {"value": 3},
                    }
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 30, "output_tokens": 12},
            },
        )

    with messages(respond) as client:
        reply = SETTINGS.make_model(client).bind_tools([check]).invoke("Check 3")
    assert reply.tool_calls[0]["args"] == {"value": 3}
    assert reply.tool_calls[0]["id"] == "toolu_stub"


@pytest.mark.parametrize(
    ("status", "text", "result"),
    [
        (400, "Your credit balance is too low", ("API credits", 1)),
        (404, "unknown model", ("endpoint is unavailable", 1)),
        (429, "rate exceeded", ("rate limit", 2)),
    ],
)
def test_native_provider_interrupts_a_claim_without_a_failure(
    api, messages, status, text, result
):
    expected, attempts = result
    claim_id = "CLM-1001"
    seen = []

    def respond(payload):
        seen.append(payload)
        return httpx.Response(
            status,
            headers={"retry-after": "0", "request-id": "req_stub"},
            json={"type": "error", "error": {"message": text}},
        )

    with messages(respond) as client:
        calls = ModelCalls.for_settings(SETTINGS, client)
        with pytest.raises(ProviderInterrupted, match=rf"{expected}.*request req_stub"):
            run_queue(
                api,
                NewRun(claim_ids=[claim_id], limit=0),
                worker=lambda: SETTINGS.make_model(client),
                middleware=(calls,),
            )
    assert len(seen) == calls.used == attempts
    run = api.get("/api/runs/latest").json()
    assert run["state"] == "interrupted"
    assert run["items"][0]["state"] == "to_do"
    assert run["items"][0]["attempts"] == 1
    claim = api.get(f"/api/claims/{claim_id}").json()
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
