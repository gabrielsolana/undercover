"""Work all waiting claims, a capped trial, or explicit claim IDs."""

import argparse
import os
import sys
from functools import partial

import httpx
from dotenv import load_dotenv

from agent import tools
from agent.model_calls import ModelCalls, ProviderInterrupted
from agent.providers import (
    FREE_ROUTER,
    PROVIDERS,
    ConfigurationError,
    free_router_alternate,
    preflight,
    resolve_settings,
)
from agent.queue import run_queue, summarize
from backend.run_models import NewRun


def parse(argv: list[str]) -> argparse.Namespace:
    """Require a positive limit or distinct explicit claim IDs."""
    parser = argparse.ArgumentParser(description="Run the UnderCover claims agent")
    parser.add_argument("--limit", type=int, help="maximum distinct claims to work")
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,
        help="model provider (default: openrouter-free)",
    )
    parser.add_argument("--model", help="override MODEL_NAME for this run")
    parser.add_argument(
        "--max-model-calls", type=int, help="cap on model calls including retries"
    )
    parser.add_argument("claim_ids", nargs="*", help="work only these waiting claims")
    args = parser.parse_args(argv)
    if args.limit is not None and (args.limit <= 0 or args.claim_ids):
        parser.error("--limit must be positive and cannot be combined with claim IDs")
    if len(set(args.claim_ids)) != len(args.claim_ids):
        parser.error("claim IDs must be distinct")
    return args


def main(argv: list[str]) -> int:
    """Run the harness and return a failure exit code for an incomplete run."""
    args = parse(argv)
    load_dotenv(override=False)
    calls = None
    try:
        settings = resolve_settings(
            os.environ,
            provider=args.provider,
            model=args.model,
            max_calls=args.max_model_calls,
        )
        with httpx.Client(trust_env=not settings.local) as inference:
            preflight(settings, inference)
            print(f"Provider: {settings.provider}. Model: {settings.name}.", flush=True)
            fallback = (
                partial(free_router_alternate, settings, inference)
                if settings.provider == "openrouter-free"
                and settings.name == FREE_ROUTER
                else None
            )
            calls = ModelCalls(settings.max_calls, fallback=fallback)
            with tools.backend() as client:
                run = run_queue(
                    client,
                    NewRun(claim_ids=args.claim_ids, limit=args.limit or 0),
                    worker=lambda: settings.make_model(inference),
                    middleware=(calls,),
                )
                print(summarize(client, run))
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 1
    except ProviderInterrupted as error:
        print(f"Run interrupted. {error}", file=sys.stderr)
        return 1
    except httpx.HTTPStatusError as error:
        detail = ""
        if error.response.headers.get("content-type", "").startswith(
            "application/json"
        ):
            detail = error.response.json().get("detail", "")
        print(
            f"Run could not be completed (HTTP {error.response.status_code}). {detail}",
            file=sys.stderr,
        )
        return 1
    except httpx.TransportError:
        print(
            "Run could not be verified: the backend did not respond.", file=sys.stderr
        )
        return 1
    finally:
        if calls is not None:
            print(calls.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
