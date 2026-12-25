import json

import httpx
import pytest
from dotenv import load_dotenv
from langchain_core.tools import tool

from agent import __main__ as cli
from agent.providers import ConfigurationError, preflight, resolve_settings
from agent.tests.test_agent import calls, decision, evidence, stub

KEY = {"OPENROUTER_API_KEY": "stub-secret"}
ANTHROPIC_KEY = {"ANTHROPIC_API_KEY": "stub-anthropic-secret"}
MODEL = "example/model:free"
LOCAL_MODEL = "qwen3:8b"
LOCAL_INFO = {
    "model_info": {"general.architecture": "qwen3"},
    "capabilities": ["tools"],
}


def test_provider_defaults_and_paid_opt_in():
    direct = resolve_settings({**ANTHROPIC_KEY, "MODEL_NAME": "legacy/model"})
    assert (direct.provider, direct.name, direct.max_calls) == (
        "anthropic",
        "claude-sonnet-5-5",
        25,
    )
    assert "stub-anthropic-secret" not in repr(direct)
    free = resolve_settings(KEY, provider="openrouter-free")
    assert (free.provider, free.name, free.max_calls) == (
        "openrouter-free",
        "openrouter/free",
        25,
    )
    paid = resolve_settings(KEY, provider="openrouter")
    assert paid.name == "deepseek/deepseek-v4.1-flash"
    assert paid.reasoning_effort == "low"
    assert paid.max_calls is None
    assert "stub-secret" not in repr(paid)
    assert (
        resolve_settings(
            KEY, provider="openrouter", model="other/model"
        ).reasoning_effort
        is None
    )


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "ANTHROPIC_API_KEY"),
        ({**KEY}, "ANTHROPIC_API_KEY"),
        ({"ANTHROPIC_MODEL": "anthropic/claude-sonnet-5.5"}, "native Claude model ID"),
        ({"AGENT_PROVIDER": "openrouter-free"}, "OPENROUTER_API_KEY"),
        (
            {
                "AGENT_PROVIDER": "openrouter-free",
                "MODEL_NAME": "deepseek/deepseek-v4.1-flash",
            },
            "Free mode requires",
        ),
        (
            {"AGENT_PROVIDER": "openrouter-free", "MODEL_NAME": "model:free"},
            "Free mode requires",
        ),
        ({"AGENT_PROVIDER": "unknown"}, "AGENT_PROVIDER"),
        ({"AGENT_PROVIDER": "ollama"}, "installed Ollama tag"),
        ({"AGENT_PROVIDER": "ollama", "MODEL_NAME": "example:cloud"}, "Cloud"),
        (
            {
                "AGENT_PROVIDER": "ollama",
                "MODEL_NAME": "example-cloud:latest",
                "OLLAMA_BASE_URL": "http://example.org",
            },
            "loopback",
        ),
        ({"AGENT_MAX_MODEL_CALLS": "0"}, "positive integer"),
        ({"AGENT_MAX_MODEL_CALLS": "lots"}, "positive integer"),
    ],
)
def test_unsafe_or_invalid_configuration_is_rejected(env, message):
    with pytest.raises(ConfigurationError, match=message):
        resolve_settings(env)


def test_cli_rejects_paid_model_in_free_mode_before_opening_run(
    api, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "load_dotenv", lambda **_: None)
    assert cli.main(["--provider", "openrouter-free", "--model", "example/paid"]) == 1
    assert "Free mode requires" in capsys.readouterr().err
    assert api.get("/api/runs/latest").json() is None


def test_cli_env_precedence_and_same_provider_for_planner_and_worker(
    api, tmp_path, monkeypatch, capsys
):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "AGENT_PROVIDER=openrouter\nMODEL_NAME=example/paid\nAGENT_MAX_MODEL_CALLS=5\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PROVIDER", "openrouter-free")
    monkeypatch.setenv("MODEL_NAME", MODEL)
    monkeypatch.setenv("AGENT_MAX_MODEL_CALLS", "10")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(
        cli, "load_dotenv", lambda **kwargs: load_dotenv(dotenv, **kwargs)
    )
    checked = []
    built = []

    def make_model(settings, client):
        built.append(settings)
        if len(built) == 1:
            return stub(
                calls(("publish_plan", {"claim_ids": ["CLM-1001"]})),
                calls(("work_claim", {"claim_id": "CLM-1001"})),
                "Done.",
            )
        return stub(
            *evidence(3), calls(decision("refer", 0, "Section 3. Trip Delay")), "Done."
        )

    monkeypatch.setattr(cli, "preflight", lambda settings, _: checked.append(settings))
    monkeypatch.setattr("agent.providers.ModelSettings.make_model", make_model)
    assert (
        cli.main(
            [
                "--provider",
                "ollama",
                "--model",
                LOCAL_MODEL,
                "--max-model-calls",
                "12",
                "--limit",
                "1",
            ]
        )
        == 0
    )
    assert len(built) == 2
    assert built[0] is checked[0]
    assert built[1] is checked[0]
    assert (built[0].provider, built[0].name, built[0].max_calls) == (
        "ollama",
        LOCAL_MODEL,
        12,
    )
    assert "Provider: ollama" in capsys.readouterr().out
    for key, value in KEY.items():
        monkeypatch.setenv(key, value)
    shell = resolve_settings(cli.os.environ)
    assert (shell.provider, shell.name, shell.max_calls) == (
        "openrouter-free",
        MODEL,
        10,
    )


@pytest.mark.parametrize("provider", ["openrouter-free", "ollama", "openrouter"])
def test_adapter_sends_tools_and_parses_a_tool_call(provider):
    settings = resolve_settings(
        {} if provider == "ollama" else KEY,
        provider=provider,
        model=LOCAL_MODEL if provider == "ollama" else None,
    )
    requests = []

    def chat(request):
        requests.append(request)
        body = json.loads(request.content)
        assert body["model"] == settings.name
        assert body["tools"][0]["function"]["name"] == "check"
        if provider == "openrouter-free":
            assert body["provider"] == {
                "require_parameters": True,
                "max_price": {"prompt": 0, "completion": 0, "request": 0},
            }
        else:
            assert "provider" not in body
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_test",
                                    "type": "function",
                                    "function": {
                                        "name": "check",
                                        "arguments": '{"value":42}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        )

    @tool
    def check(value: int) -> str:
        """Check an integer."""
        return str(value)

    with httpx.Client(transport=httpx.MockTransport(chat)) as client:
        result = settings.make_model(client).bind_tools([check]).invoke("Use the tool.")
    assert result.tool_calls[0]["args"] == {"value": 42}
    assert len(requests) == 1
    req = requests[0]
    if provider == "ollama":
        assert str(req.url) == "http://127.0.0.1:11434/v1/chat/completions"
        assert req.headers["Authorization"] == "Bearer ollama"
    else:
        assert str(req.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert req.headers["Authorization"] == "Bearer stub-secret"


@pytest.mark.parametrize(
    ("status", "payload", "message"),
    [
        (200, LOCAL_INFO, None),
        (404, {}, "not installed"),
        (200, {**LOCAL_INFO, "remote_model": "remote"}, "not a cloud model"),
        (200, {**LOCAL_INFO, "capabilities": ["completion"]}, "tool calling"),
        (503, {}, "unavailable"),
    ],
)
def test_ollama_preflight_checks_installed_local_model(status, payload, message):
    settings = resolve_settings({}, provider="ollama", model="qwen3")

    def show(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/show"
        assert json.loads(request.content) == {"model": "qwen3:latest"}
        assert "Authorization" not in request.headers
        return httpx.Response(status, json=payload)

    with httpx.Client(transport=httpx.MockTransport(show)) as client:
        if message:
            with pytest.raises(ConfigurationError, match=message):
                preflight(settings, client)
        else:
            preflight(settings, client)


@pytest.mark.parametrize("parameters", [["tools"], []])
@pytest.mark.parametrize(
    "pricing",
    [{"prompt": "0", "completion": "0"}, {"prompt": "0", "completion": "0.01"}],
)
def test_named_openrouter_model_requires_free_pricing_and_tools(parameters, pricing):
    settings = resolve_settings(KEY, provider="openrouter-free", model=MODEL)

    def catalog(request):
        assert str(request.url) == "https://openrouter.ai/api/v1/models"
        assert "Authorization" not in request.headers
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": MODEL,
                        "pricing": pricing,
                        "supported_parameters": parameters,
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(catalog)) as client:
        if parameters and pricing["completion"] == "0":
            preflight(settings, client)
        else:
            with pytest.raises(ConfigurationError, match="free with tool calling"):
                preflight(settings, client)


def test_cli_does_not_open_a_run_when_local_server_is_unavailable(
    api, monkeypatch, capsys
):
    check = preflight

    def offline(request):
        raise httpx.ConnectError("Offline", request=request)

    def check_offline(settings, _):
        with httpx.Client(transport=httpx.MockTransport(offline)) as client:
            check(settings, client)

    monkeypatch.setattr(cli, "load_dotenv", lambda **_: None)
    monkeypatch.setattr(cli, "preflight", check_offline)
    assert cli.main(["--provider", "ollama", "--model", LOCAL_MODEL]) == 1
    assert "Ollama is unavailable" in capsys.readouterr().err
    assert api.get("/api/runs/latest").json() is None


def test_cli_reports_interruption_and_budget(api, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_dotenv", lambda **_: None)
    monkeypatch.setattr(cli, "preflight", lambda *_: None)
    monkeypatch.setattr(
        "agent.providers.ModelSettings.make_model",
        lambda *_: stub(calls(("get_claim", {}))),
    )
    assert (
        cli.main(
            [
                "--provider",
                "ollama",
                "--model",
                LOCAL_MODEL,
                "--max-model-calls",
                "1",
                "CLM-1001",
            ]
        )
        == 1
    )
    output = capsys.readouterr()
    assert "Run interrupted. Model call budget exhausted" in output.err
    assert "Model calls attempted: 1 / 1" in output.out
    assert api.get("/api/runs/latest").json()["state"] == "interrupted"
