"""Count and limit provider calls across the planner and all claim workers."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from http import HTTPStatus
from threading import Lock
from time import sleep

import httpx
from anthropic import APIConnectionError as AnthropicConnectionError
from anthropic import APIStatusError as AnthropicStatusError
from anthropic import RateLimitError as AnthropicRateLimitError
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIStatusError, NotFoundError, RateLimitError

from agent.providers import (
    FREE_ROUTER,
    ConfigurationError,
    ModelSettings,
    free_router_alternate,
)

MAX_RETRY_WAIT = 5
REQUEST_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")


class ProviderInterrupted(RuntimeError):
    """Inference cannot continue; do not count it as a claim failure."""


def retry_delay(header: str | None) -> float:
    """Honor a Retry-After in seconds or as an HTTP date."""
    if not header:
        return 1
    try:
        return float(header)
    except ValueError:
        try:
            when = parsedate_to_datetime(header)
            return max(0, (when - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 1


def provider_error(error: APIStatusError | AnthropicStatusError) -> str | None:
    """Distinguish provider-wide failures from request-specific errors."""
    match error.status_code:
        case HTTPStatus.UNAUTHORIZED | HTTPStatus.FORBIDDEN:
            return "Provider access rejected. Check credentials and permissions."
        case HTTPStatus.PAYMENT_REQUIRED:
            return "Provider quota or billing rejected the call. Check account limits."
        case HTTPStatus.NOT_FOUND:
            return "The configured model or provider endpoint is unavailable."
        case HTTPStatus.REQUEST_TIMEOUT | HTTPStatus.TOO_MANY_REQUESTS:
            return "Provider rate limit or timeout. Wait before starting a new run."
        case status if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            return "The model provider is unavailable. Try again when it recovers."
        case _:
            if (
                isinstance(error, AnthropicStatusError)
                and "credit balance" in error.message.lower()
            ):
                return (
                    "Anthropic API credits are insufficient. Check workspace billing."
                )


class ModelCalls(AgentMiddleware):
    """Apply one shared budget and at most one bounded rate-limit retry per call."""

    def __init__(
        self, limit: int | None, *, fallback: Callable[[], ChatOpenAI] | None = None
    ):
        self.limit = limit
        self.used = 0
        self.lock = Lock()
        self.fallback = fallback
        self.alternate: ChatOpenAI | None = None

    @classmethod
    def for_settings(
        cls, settings: ModelSettings, client: httpx.Client
    ) -> "ModelCalls":
        """Share the selected provider's budget and free-router recovery."""
        fallback = (
            partial(free_router_alternate, settings, client)
            if settings.provider == "openrouter-free" and settings.name == FREE_ROUTER
            else None
        )
        return cls(settings.max_calls, fallback=fallback)

    def reserve(self) -> None:
        with self.lock:
            if self.limit is not None and self.used >= self.limit:
                raise ProviderInterrupted(
                    "Model call budget exhausted. Start a new run later or adjust "
                    "--max-model-calls within your provider quota."
                )
            self.used += 1

    def call_with_rate_retry(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        self.reserve()
        try:
            return handler(request)
        except (RateLimitError, AnthropicRateLimitError) as error:
            delay = retry_delay(error.response.headers.get("Retry-After"))
            if not 0 <= delay <= MAX_RETRY_WAIT:
                raise
            self.reserve()
            sleep(delay)
            return handler(request)

    def call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        if self.alternate is not None:
            return self.call_with_rate_retry(
                request.override(model=self.alternate), handler
            )
        try:
            return self.call_with_rate_retry(request, handler)
        except NotFoundError as error:
            if self.fallback is None:
                raise
            try:
                self.alternate = self.fallback()
            except ConfigurationError as unavailable:
                raise ProviderInterrupted(
                    f"Free router unavailable (HTTP 404). {unavailable}"
                ) from error
            print(
                f"Free router returned HTTP 404. Using {self.alternate.model_name}.",
                flush=True,
            )
            return self.call_with_rate_retry(
                request.override(model=self.alternate), handler
            )

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        try:
            return self.call(request, handler)
        except (APIConnectionError, AnthropicConnectionError) as error:
            raise ProviderInterrupted(
                "The model provider did not respond. Check it before starting again."
            ) from error
        except (APIStatusError, AnthropicStatusError) as error:
            message = provider_error(error)
            if message is None:
                raise
            request_id = error.response.headers.get(
                "request-id"
            ) or error.response.headers.get("x-request-id", "")
            trace = (
                f", request {request_id}" if REQUEST_ID.fullmatch(request_id) else ""
            )
            raise ProviderInterrupted(
                f"{message} (HTTP {error.status_code}{trace})"
            ) from error

    def summary(self) -> str:
        limit = f" / {self.limit}" if self.limit is not None else ""
        return f"Model calls attempted: {self.used}{limit}."
