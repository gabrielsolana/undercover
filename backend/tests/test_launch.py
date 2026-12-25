from contextlib import closing
from unittest.mock import Mock

import pytest

from agent.model_calls import ProviderInterrupted
from backend import launch_routes
from backend.db import connect
from backend.run_models import NewRun

PATH = "/api/agent/launch"
NEXT = {"scope": "next", "provider": "openrouter-free", "confirm_paid": False}


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setattr(launch_routes, "launcher", launch_routes.Launcher())
    monkeypatch.setattr(launch_routes, "dotenv_values", lambda _: {})
    monkeypatch.setenv("OPENROUTER_API_KEY", "stub-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stub-anthropic-key")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.delenv("AGENT_MAX_MODEL_CALLS", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    launch = Mock(return_value="Run finished.")
    monkeypatch.setattr(launch_routes, "run_agent", launch)
    return launch


@pytest.mark.parametrize(
    ("scope", "claim_ids", "limit"),
    [("next", ["CLM-1002"], 0), ("five", [], 5), ("all", [], 0)],
)
def test_scope(client, runner, scope, claim_ids, limit):
    with closing(connect()) as db, db:
        db.execute("UPDATE claims SET status = 'decided' WHERE claim_id = 'CLM-1001'")
    response = client.post(
        PATH, json={**NEXT, "scope": scope}, headers={"Host": "ignored.example:5555"}
    )
    assert response.status_code == 202
    assert response.json()["busy"] is True
    settings, worked, port = runner.call_args.args
    assert worked == NewRun(claim_ids=claim_ids, limit=limit)
    assert (settings.provider, settings.name, settings.max_calls) == (
        "openrouter-free",
        "openrouter/free",
        25,
    )
    assert port == 80  # TestClient's socket, not the Host header.
    assert client.get(PATH).json() == {
        "state": "finished",
        "message": "Run finished.",
        "busy": False,
    }


def test_requires_explicit_paid_confirmation(client, runner, monkeypatch):
    payload = {**NEXT, "provider": "openrouter"}
    assert client.post(PATH, json=payload).status_code == 400
    assert (
        client.post(PATH, json={**payload, "confirm_paid": "true"}).status_code == 422
    )
    runner.assert_not_called()
    monkeypatch.setenv("OPENROUTER_PAID_MODEL", "example/paid")
    assert client.post(PATH, json={**payload, "confirm_paid": True}).status_code == 202
    assert runner.call_args.args[0].name == "example/paid"


def test_anthropic_requires_confirmation_and_uses_server_model(
    client, runner, monkeypatch
):
    payload = {**NEXT, "provider": "anthropic"}
    assert client.post(PATH, json=payload).status_code == 400
    runner.assert_not_called()
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("OPENROUTER_API_KEY")
    reply = client.post(PATH, json={**payload, "confirm_paid": True})
    assert reply.status_code == 202
    settings = runner.call_args.args[0]
    assert (settings.provider, settings.name, settings.max_calls) == (
        "anthropic",
        "claude-haiku-5-5",
        25,
    )
    assert "stub-anthropic-key" not in reply.text


def test_ollama_requires_local_model_not_openrouter_key(client, runner, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    payload = {**NEXT, "provider": "ollama"}
    missing = client.post(PATH, json=payload)
    assert missing.status_code == 422
    assert "OLLAMA_MODEL" in missing.json()["detail"]
    runner.assert_not_called()
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:8b")
    assert client.post(PATH, json=payload).status_code == 202
    settings = runner.call_args.args[0]
    assert (settings.provider, settings.name) == ("ollama", "qwen3:8b")


def test_rejects_cross_site_launches_and_empty_queues(client, runner):
    assert (
        client.post(
            PATH, json=NEXT, headers={"Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    with closing(connect()) as db, db:
        db.execute("UPDATE claims SET status = 'decided'")
    assert client.post(PATH, json=NEXT).status_code == 409
    runner.assert_not_called()


def test_rejects_an_active_cli_or_dashboard_run(client, runner):
    assert (
        client.post("/api/runs", json={"claim_ids": [], "limit": 1}).status_code == 200
    )
    assert client.get(PATH).json()["busy"] is True
    assert client.post(PATH, json=NEXT).status_code == 409
    with closing(connect()) as db, db:
        db.execute("UPDATE runs SET lease_until = 0")
    launch_routes.launcher.status = launch_routes.LaunchStatus(
        state="running",
        busy=True,
        message="Starting",
    )
    assert client.post(PATH, json=NEXT).status_code == 409
    runner.assert_not_called()


def test_reports_provider_interruption_to_the_dashboard(client, runner):
    runner.side_effect = ProviderInterrupted("Provider quota reached.")
    assert client.post(PATH, json=NEXT).status_code == 202
    assert client.get(PATH).json() == {
        "state": "stopped",
        "message": "Provider quota reached.",
        "busy": False,
    }
    assert client.get("/api/claims/CLM-1001").json()["status"] == "waiting"
