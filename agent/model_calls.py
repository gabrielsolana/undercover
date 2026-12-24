"""Count and limit provider calls across the planner and all claim workers."""

from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from threading import Lock
from time import sleep

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from openai import APIConnectionError, APIStatusError, RateLimitError

MAX_RETRY_WAIT = 5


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


def provider_error(error: APIStatusError) -> str | None:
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
            return None


class ModelCalls(AgentMiddleware):
    """Apply one shared budget and at most one bounded rate-limit retry per call."""

    def __init__(self, limit: int | None):
        self.limit = limit
        self.used = 0
        self.lock = Lock()

    def reserve(self) -> None:
        with self.lock:
            if self.limit is not None and self.used >= self.limit:
                raise ProviderInterrupted(
                    "Model call budget exhausted. Start a new run later or adjust "
                    "--max-model-calls within your provider quota."
                )
            self.used += 1

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        try:
            self.reserve()
            try:
                return handler(request)
            except RateLimitError as error:
                delay = retry_delay(error.response.headers.get("Retry-After"))
                if not 0 <= delay <= MAX_RETRY_WAIT:
                    raise
                self.reserve()
                sleep(delay)
                return handler(request)
        except APIConnectionError as error:
            raise ProviderInterrupted(
                "The model provider did not respond. Check it before starting again."
            ) from error
        except APIStatusError as error:
            message = provider_error(error)
            if message is None:
                raise
            raise ProviderInterrupted(message) from error

    def summary(self) -> str:
        limit = f" / {self.limit}" if self.limit is not None else ""
        return f"Model calls attempted: {self.used}{limit}."
