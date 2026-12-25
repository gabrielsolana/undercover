"""Resolve the agent's model provider without implicit paid fallbacks."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from typing import Literal, cast
from urllib.parse import urlsplit

import httpx
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, SecretStr, ValidationError

Provider = Literal["anthropic", "openrouter-free", "ollama", "openrouter"]
PROVIDERS: tuple[Provider, ...] = (
    "anthropic",
    "openrouter-free",
    "ollama",
    "openrouter",
)
ANTHROPIC_DEFAULT = "claude-sonnet-5-5"
ANTHROPIC_URL = "https://api.anthropic.com"
ANTHROPIC_MODEL = re.compile(r"claude-[a-z0-9-]+")
ANTHROPIC_OUTPUT_TOKENS = 4096
FREE_ROUTER = "openrouter/free"
PAID_DEFAULT = "deepseek/deepseek-v4.1-flash"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MAX_CALLS = 25
FREE_MODEL = re.compile(r"[\w.-]+/[\w.-]+:free", re.ASCII)


class ConfigurationError(ValueError):
    """The selected provider cannot safely start a run."""


@dataclass(frozen=True)
class ModelSettings:
    provider: Provider
    name: str
    base_url: str
    api_key: SecretStr = field(repr=False)
    max_calls: int | None = None
    reasoning_effort: str | None = None

    @property
    def local(self) -> bool:
        return self.provider == "ollama"

    def make_model(self, client: httpx.Client) -> ChatOpenAI | ChatAnthropic:
        """Create one model on the validated endpoint, without SDK retries."""
        if self.provider == "anthropic":
            return ChatAnthropic(
                model_name=self.name,
                base_url=self.base_url,
                api_key=self.api_key,
                max_tokens_to_sample=ANTHROPIC_OUTPUT_TOKENS,
                timeout=45,
                max_retries=0,
                stop=None,
            )
        return self.make_openai_model(client)

    def make_openai_model(self, client: httpx.Client) -> ChatOpenAI:
        extra = None
        if self.provider == "openrouter-free":
            extra = {
                "provider": {
                    "require_parameters": True,
                    "max_price": {"prompt": 0, "completion": 0, "request": 0},
                }
            }
        return ChatOpenAI(
            model=self.name,
            base_url=self.base_url,
            api_key=self.api_key,
            reasoning_effort=self.reasoning_effort,
            extra_body=extra,
            timeout=120 if self.local else 45,
            max_retries=0,
            http_client=client,
            use_responses_api=False,
        )


def call_limit(value: str | int | None, *, capped: bool) -> int | None:
    """Choose a positive, per-run call cap independently of the claim cap."""
    if value is None:
        return DEFAULT_MAX_CALLS if capped else None
    try:
        limit = int(value)
    except ValueError as error:
        raise ConfigurationError(
            "The model call budget must be a positive integer."
        ) from error
    if limit < 1:
        raise ConfigurationError("The model call budget must be a positive integer.")
    return limit


def local_base_url(raw: str) -> str:
    """Accept only a loopback Ollama server with the standard API path."""
    try:
        url = urlsplit(raw)
        valid = (
            url.scheme == "http"
            and url.hostname in {"127.0.0.1", "localhost", "::1"}
            and url.path.rstrip("/") in {"", "/v1"}
            and not (url.username or url.password or url.query or url.fragment)
        )
        if valid and url.port != 0:
            return f"http://{url.netloc}/v1"
    except ValueError:
        pass
    raise ConfigurationError(
        "OLLAMA_BASE_URL must be a loopback HTTP URL, e.g. "
        "http://127.0.0.1:11434. Run Ollama in the same environment as the agent."
    )


def ollama_name(name: str | None) -> str:
    """Require an explicit local model tag rather than downloading a model."""
    if not name:
        raise ConfigurationError(
            "Set MODEL_NAME or --model to an installed Ollama tag."
        )
    tag = name.rsplit("/", 1)[-1]
    if tag.casefold().endswith((":cloud", "-cloud")):
        raise ConfigurationError("Ollama Cloud models are not allowed in local mode.")
    return name if ":" in tag else f"{name}:latest"


def resolve_settings(
    env: Mapping[str, str],
    *,
    provider: str | None = None,
    model: str | None = None,
    max_calls: int | None = None,
) -> ModelSettings:
    """Resolve CLI overrides, then environment, with direct Anthropic by default."""
    selected = provider or env.get("AGENT_PROVIDER") or "anthropic"
    if selected not in PROVIDERS:
        raise ConfigurationError(
            f"AGENT_PROVIDER must be one of: {', '.join(PROVIDERS)}."
        )
    mode = cast("Provider", selected)
    model_var = "ANTHROPIC_MODEL" if mode == "anthropic" else "MODEL_NAME"
    name = model if model is not None else env.get(model_var)
    name = (name or "").strip() or None
    budget = call_limit(
        max_calls if max_calls is not None else env.get("AGENT_MAX_MODEL_CALLS"),
        capped=mode in {"anthropic", "openrouter-free"},
    )
    if mode == "anthropic":
        if name and not ANTHROPIC_MODEL.fullmatch(name):
            raise ConfigurationError(
                "Use a native Claude model ID with Anthropic, e.g. claude-sonnet-5-5."
            )
        key = env.get("ANTHROPIC_API_KEY", "").strip()
        if not key:
            raise ConfigurationError(
                "Set ANTHROPIC_API_KEY in .env for direct Anthropic."
            )
        return ModelSettings(
            mode, name or ANTHROPIC_DEFAULT, ANTHROPIC_URL, SecretStr(key), budget
        )
    if mode == "ollama":
        return ModelSettings(
            mode,
            ollama_name(name),
            local_base_url(env.get("OLLAMA_BASE_URL") or OLLAMA_URL),
            SecretStr("ollama"),
            budget,
        )
    if (
        mode == "openrouter-free"
        and name
        and name != FREE_ROUTER
        and not FREE_MODEL.fullmatch(name)
    ):
        raise ConfigurationError(
            "Free mode requires openrouter/free or a model ID ending in :free. "
            "Select --provider openrouter explicitly to use a paid model."
        )
    key = env.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise ConfigurationError("Set OPENROUTER_API_KEY in .env for OpenRouter.")
    if mode == "openrouter-free":
        return ModelSettings(
            mode, name or FREE_ROUTER, OPENROUTER_URL, SecretStr(key), budget
        )
    return ModelSettings(
        mode,
        name or PAID_DEFAULT,
        OPENROUTER_URL,
        SecretStr(key),
        budget,
        None if name else "low",
    )


class OllamaModelInfo(BaseModel):
    capabilities: list[str] = Field(default_factory=list)
    model_info: dict[str, object] = Field(default_factory=dict)
    remote_model: str | None = None
    remote_host: str | None = None


class OpenRouterModelInfo(BaseModel):
    id: str
    context_length: int | None = None
    pricing: dict[str, object] = Field(default_factory=dict)
    supported_parameters: list[str] = Field(default_factory=list)


class OpenRouterCatalog(BaseModel):
    data: list[OpenRouterModelInfo]


def check_ollama(settings: ModelSettings, client: httpx.Client) -> None:
    """Inspect the installed model before any claim is opened."""
    url = settings.base_url.removesuffix("/v1") + "/api/show"
    try:
        response = client.post(url, json={"model": settings.name}, timeout=10)
        if response.status_code == HTTPStatus.NOT_FOUND:
            raise ConfigurationError(
                "The selected Ollama model is not installed. Check ollama list."
            )
        response.raise_for_status()
        info = OllamaModelInfo.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as error:
        raise ConfigurationError(
            "Ollama is unavailable. Check the local server and OLLAMA_BASE_URL."
        ) from error
    if info.remote_model or info.remote_host or not info.model_info:
        raise ConfigurationError(
            "Ollama must report an installed local model, not a cloud model."
        )
    if "tools" not in info.capabilities:
        raise ConfigurationError(
            "The selected Ollama model does not advertise tool calling."
        )


def zero_cost(pricing: dict[str, object]) -> bool:
    """Fail closed on unknown or nonzero text pricing and price overrides."""
    prices = (
        pricing.get("prompt"),
        pricing.get("completion"),
        pricing.get("request", "0"),
    )
    try:
        return not pricing.get("overrides") and all(
            isinstance(price, str) and Decimal(price) == 0 for price in prices
        )
    except InvalidOperation:
        return False


def free_tool_models(client: httpx.Client) -> list[OpenRouterModelInfo]:
    """Read currently listed :free models with zero text costs and tools."""
    try:
        response = client.get(f"{OPENROUTER_URL}/models", timeout=10).raise_for_status()
        catalog = OpenRouterCatalog.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as error:
        raise ConfigurationError(
            "Unable to verify the free OpenRouter model catalog."
        ) from error
    return [
        entry
        for entry in catalog.data
        if FREE_MODEL.fullmatch(entry.id)
        and "tools" in entry.supported_parameters
        and zero_cost(entry.pricing)
    ]


def free_router_alternate(settings: ModelSettings, client: httpx.Client) -> ChatOpenAI:
    """Pick one named alternative for the free router, preferring more context."""
    candidates = free_tool_models(client)
    if not candidates:
        raise ConfigurationError("No alternative free model with tools is listed.")
    alternate = max(candidates, key=lambda entry: entry.context_length or 0)
    return replace(settings, name=alternate.id).make_openai_model(client)


def preflight(settings: ModelSettings, client: httpx.Client) -> None:
    """Check provider metadata only; never send claim data during validation."""
    if settings.local:
        check_ollama(settings, client)
    elif (
        settings.provider == "openrouter-free"
        and settings.name != FREE_ROUTER
        and not any(entry.id == settings.name for entry in free_tool_models(client))
    ):
        raise ConfigurationError(
            "The selected model is not currently listed as free with tool calling."
        )
