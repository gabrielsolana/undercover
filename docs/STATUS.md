# Status

The claims pilot from `docs/PLAN.md` is built: all six phases are done.

The harness build is in progress. The queue planner, scoped workers, final reconciliation and dashboard worklist are in place. Final verification is next.
## Built

- `backend/`: FastAPI on SQLite. The database is `backend/undercover.db`, or the file in `DATABASE_PATH`, and the backend seeds it on its first start from the queue, policies, customers and handlers in `data/`. It never reads `data/evals/` or `data/security/`.
  - Read routes: `health`, `list_claims`, `get_claim`, `get_policy`, `get_customer` (name and claim history only), `list_handlers` and `get_instructions`.
  - Working a claim: `start_claim`, `add_step`, `list_steps`, `record_decision`, `pay_claim` and `sign_off`. A claim goes from waiting to in progress to decided, or to waiting for sign-off when the approved payout is over the $1,000 limit in `data/company.json`. `pay_claim` refuses such a payout until a handler signs off, and the sign-off pays it. Payments are records only.
  - The agent's instructions are in `backend/instructions.md`. `get_instructions` returns them with the policy wording from `data/policy_wording.md` appended.
  - A test holds every operation to the API rules: an `operation_id`, a one-line docstring and no optional inputs.
- `agent/`: the UnderCover Agent on LangChain's `create_agent`, with the model in `MODEL_NAME` or `openai/gpt-6-luna` at low reasoning effort. `run(claim_id, thread_id)` starts the claim, fetches the instructions from the backend and posts each step to the backend as it works. Its five tools (`get_claim`, `get_policy`, `get_claim_history`, `record_decision` and `pay_claim`) call the API and act only on the claim being worked. It has no way to sign off.
- `dashboard/`: React in UnderCover's brand, in light and dark mode following the system setting. The page is picked from the URL path, with no router library.
  - `/`: the queue, with the count of claims in each state and every claim with its state, decision and payout. It refreshes every two seconds. On a phone each claim is a card.
  - `/claims/<id>`: a claim in full, with its policy and claim history; the agent's decision, reason, policy section and payment; and the agent's steps, which appear as it works. The page refreshes every second. A claim waiting for sign-off has a form to pick a handler and sign off, which pays it.
  - `/instructions`: the agent's instructions, read only.
- `e2e/`: Playwright tests of the queue, a claim worked through to sign-off (the test plays the agent through the API) and the instructions. They run on a backend (port 8001) and a dashboard (port 5174) of their own, on a freshly seeded `e2e/undercover-e2e.db`, so they never touch the database `npm run dev` uses.

## How to run it

- `npm run dev` starts the backend on port 8000 and the dashboard at http://localhost:5173.
- `uv run -m agent` works every waiting claim, and `uv run -m agent CLM-1001 CLM-1003` works the claims named. The backend must be running.
- `uv run -m backend.seed` resets the database to the 25 waiting claims.
- `npm run check` runs every check.

## Results so far

A run of the real agent on CLM-1001, CLM-1003 and CLM-1005 approved all three: $420.00 and $243.00, paid, and $3,750.00, which waited for a handler's sign-off until one signed it off in the dashboard. Each decision came with a reason of two sentences and its section of the policy wording. The agent hasn't yet been checked against the handlers' decisions in `data/evals/`.

## Known gaps

- No sign-in, as the spec says for the pilot: anyone who can reach the API can sign off a payout as any handler.
- A run that stops partway leaves its claim in progress until `uv run -m backend.seed` resets the queue.
- On Windows, `npm run dev` didn't reload the backend after a change to `backend/` during the build; restart it after changing the backend.
- The end-to-end test "an unknown claim says so" failed once, timing out with no heading, and then passed in eight runs in a row. The cause isn't known. Playwright now keeps a trace and a screenshot of any failure in `e2e/test-results/`, so the next one can be diagnosed.
