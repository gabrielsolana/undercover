"""Work all waiting claims, a capped trial, or explicit claim IDs."""

import argparse
import os
import sys

import httpx

from agent import tools
from agent.queue import run_queue, summarize


def parse(argv: list[str]) -> argparse.Namespace:
    """Require a positive limit or distinct explicit claim IDs."""
    parser = argparse.ArgumentParser(description="Run the UnderCover claims agent")
    parser.add_argument("--limit", type=int, help="maximum distinct claims to work")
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
    if not os.getenv("OPENROUTER_API_KEY", "").strip():
        print(
            "Set OPENROUTER_API_KEY in .env before running the agent.", file=sys.stderr
        )
        return 1
    try:
        with tools.backend() as client:
            run = run_queue(client, args.claim_ids, args.limit or 0)
            print(summarize(client, run))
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
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
