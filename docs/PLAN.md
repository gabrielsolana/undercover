# Plan: the claims pilot

This plan builds the pilot in `docs/SPEC.md` on the stack in `docs/TECH_STACK.md`: a FastAPI and SQLite backend that holds the queue and enforces the payment rule, the UnderCover Agent that decides claims through the backend's API, and a dashboard where the handlers watch the queue, read each claim and the agent's reasons, follow the agent step by step and sign off large payouts.

There are six phases. Each one builds on the last and ends with its checks passing and a commit.

The Playwright MCP server wasn't connected during the build, so the checks in the browser were made with Playwright itself: screenshots in light and dark mode at desktop and phone width, with the page's scroll width, fonts and colors measured.

## How it fits together

```
data/*.json ──seed──▶ SQLite ◀── FastAPI backend (/api/...) ◀── dashboard (React, polls the API)
                                        ▲
                                        └── UnderCover Agent (create_agent on OpenRouter, tools call the API)
```

### A claim's states

```
waiting ──start──▶ in_progress ──decision──▶ decided
                                   │
                                   └─ approve over $1,000 ──▶ waiting_for_sign_off ──handler signs off──▶ decided
```

Every claim in `data/claims.json` starts as `waiting`. An approval of $1,000.00 or less is `decided` and the agent pays it. An approval over $1,000.00 waits for a handler, and the handler's sign-off releases the payment.

### The API

Every operation has an `operation_id`, a one-line docstring and no optional inputs.

| Operation | Route | Inputs | Used by |
|---|---|---|---|
| `health` | `GET /api/health` | | dashboard, tests |
| `list_claims` | `GET /api/claims` | | dashboard, agent's queue runner |
| `get_claim` | `GET /api/claims/{claim_id}` | | dashboard, agent |
| `get_policy` | `GET /api/policies/{policy_id}` | | dashboard, agent |
| `get_customer` | `GET /api/customers/{customer_id}` | | dashboard, agent |
| `list_handlers` | `GET /api/handlers` | | dashboard |
| `get_instructions` | `GET /api/instructions` | | dashboard, agent |
| `start_claim` | `POST /api/claims/{claim_id}/start` | | agent |
| `add_step` | `POST /api/claims/{claim_id}/steps` | `kind`, `text` | agent |
| `list_steps` | `GET /api/claims/{claim_id}/steps` | | dashboard |
| `record_decision` | `POST /api/claims/{claim_id}/decision` | `decision`, `payout`, `reason`, `policy_section` | agent |
| `pay_claim` | `POST /api/claims/{claim_id}/payment` | `amount` | agent |
| `sign_off` | `POST /api/claims/{claim_id}/sign-off` | `handler_id` | dashboard |

### The main choices, and why

1. **SQLite through Python's own `sqlite3`.** Five tables (claims, policies, customers, handlers, steps). The nested parts of a record, such as a claim's items and documents, are stored as JSON text. No ORM: the data is small and the queries are simple. The database file is `backend/undercover.db` by default, or the path in `DATABASE_PATH`, and `*.db` is already in `.gitignore`.
2. **The payment rule lives in the backend, not in the prompt.** `pay_claim` refuses any payout over $1,000.00 that a handler hasn't signed off, whatever the agent does. The prompt tells the agent about the rule, but the system doesn't rely on it.
3. **The agent's instructions live in the backend.** They're in `backend/instructions.md`, and `get_instructions` returns them with the policy wording from `data/policy_wording.md` appended. The agent fetches them at the start of every run, so the dashboard shows exactly what the agent works from. The wording is short enough to fit in the prompt, which makes sure the agent always has it, rather than leaving it to choose to look it up.
4. **The agent can only act on the claim it's working.** Its tools are made for one claim: `get_claim`, `record_decision` and `pay_claim` take no claim id, so the model can't decide or pay a different claim by mistake. It has five tools: `get_claim`, `get_policy`, `get_claim_history`, `record_decision` and `pay_claim`.
5. **Steps come from LangChain's stream.** `run()` streams the agent with `stream_mode="updates"`, which gives one event after each step: the model asking for a tool, the tool's result and the agent's closing message. `run()` posts each one to `add_step`, and the dashboard polls `list_steps` every second while the claim is in progress. Polling is enough at this scale and needs no websockets.
6. **The customer's personal data stays in the backend.** `get_customer` returns the name, the customer-since date and the claim history, which is all anyone needs for the pilot. Email, phone, address and date of birth are stored but never returned.
7. **The answer key stays out of reach.** The seed reads only the files it names: `claims.json`, `policies.json`, `customers.json` and `handlers.json`, and the backend reads the approval limit from `company.json`. Neither reads `data/evals/` or `data/security/`, and nothing in `agent/` reads files in `data/` at all.
8. **The dashboard needs no router library.** It has three views: the queue at `/`, a claim at `/claims/<id>` and the instructions at `/instructions`. The app picks the view from the URL path, and links are ordinary links.
9. **The end-to-end tests get their own backend and database.** Playwright starts a backend on port 8001 with a freshly seeded `e2e/undercover-e2e.db`, and a dashboard on port 5174 that talks to it. So `npm run check` never changes the queue you're working with in `npm run dev`, and the tests always start from the same 25 waiting claims. The Vite proxy reads the backend address from `BACKEND_URL`, defaulting to `http://127.0.0.1:8000`.
10. **Tests never call a model.** The agent's tests use a stub model with scripted replies, and the backend's own `TestClient`, like the skeleton's tests.

## Phase 1: The backend's records and read API

Builds the database, the seed and the routes that read claims, policies, customers and handlers.

- `backend/db.py`: the connection and the schema.
- `backend/seed.py`: `uv run -m backend.seed` drops and recreates the tables and loads the records. Every claim starts as `waiting`. The backend seeds itself on startup when the database file doesn't exist yet, so `npm run dev` works on a fresh clone.
- Routes `list_claims`, `get_claim`, `get_policy`, `get_customer` and `list_handlers`. `list_claims` gives each claim's id, customer name, claim type, summary, amount claimed, submission date, status, decision and payout.
- A test that reads the OpenAPI schema and checks every operation for an `operation_id`, a one-line docstring and only required inputs, so the rule holds for every route added later.

Success criteria:

- [x] Before any change, `npm run check` passes on the skeleton.
- [x] `uv run -m backend.seed` reports 25 claims, 50 policies, 49 customers and 3 handlers.
- [x] `GET /api/claims` returns 25 claims, all `waiting`, with customer names, and CLM-1901 isn't among them.
- [x] `GET /api/claims/CLM-1001` returns the story, 3 items, 4 documents, an amount claimed of 420.0, status `waiting` and no decision.
- [x] `GET /api/claims/CLM-9999` returns 404.
- [x] `GET /api/policies/POL-2001` returns the Premium plan, no add-ons, the Rome trip from 2026-06-10 to 2026-06-18 and the traveler Maya Patel.
- [x] `GET /api/customers/CUS-3001` returns Maya Patel with one previous claim, CLM-0412, and no email, phone, address or date of birth.
- [x] `GET /api/handlers` returns Dana Whitfield, Marcus Oyelaran and Priya Raman.
- [x] A test confirms the seed reads only the named files and nothing in `data/evals/` or `data/security/`.
- [x] The OpenAPI contract test passes.
- [x] Tests use a fresh temporary database each, never `backend/undercover.db`.
- [x] `npm run check:python` passes with coverage of at least 80%.

## Phase 2: Working a claim, decisions and the payment rule

Builds the routes that change a claim, with the $1,000 rule enforced in the backend.

- `start_claim`: moves a `waiting` claim to `in_progress`. Any other state gets a 409.
- `add_step` and `list_steps`: the agent's steps, each with a kind (`tool_call`, `tool_result` or `message`), its text and the time.
- `record_decision`: only for a claim `in_progress`. The decision is `approve`, `decline` or `refer`, with the payout, a reason and the policy section, such as "Section 3. Trip Delay". A decline or a referral must have a payout of 0 (422 otherwise). An approval over $1,000.00 moves the claim to `waiting_for_sign_off`; anything else moves it to `decided`.
- `pay_claim`: pays only an approved claim, only the approved payout and only once. A payout over $1,000.00 without a handler's sign-off is refused with a 409 that says it needs a handler's sign-off. A payment is a record of the amount and the time; no money moves.
- `sign_off`: only for a claim `waiting_for_sign_off`, by a handler who exists and can approve over the limit. It records who signed off and when, pays the approved payout and moves the claim to `decided`.

Success criteria:

- [x] Through the API, CLM-1001 can be started, given two steps, approved for $420.00 and paid $420.00. It ends `decided` with a payment of $420.00, and `list_steps` returns both steps in order.
- [x] An approval of exactly $1,000.00 is `decided` and can be paid; an approval of $1,000.01 is `waiting_for_sign_off`.
- [x] Paying an approval over $1,000.00 before sign-off returns 409 with a message about the handler's sign-off, and the claim has no payment afterwards.
- [x] Signing off that claim as HND-01 returns it `decided`, paid in full and signed off by Dana Whitfield, with the time.
- [x] Paying a declined or referred claim, paying twice and paying an amount that isn't the approved payout each return 409.
- [x] Recording a decision on a `waiting` or `decided` claim returns 409; a decline with a payout above 0 returns 422.
- [x] Signing off with an unknown handler returns 404; signing off a claim that isn't waiting for sign-off returns 409.
- [x] Starting a claim that isn't `waiting` returns 409.
- [x] The OpenAPI contract test still passes with the new routes.
- [x] `npm run check:python` passes with coverage of at least 80%.

## Phase 3: The UnderCover Agent

Builds the agent on LangChain's `create_agent`, its instructions and the command that works the queue.

- `backend/instructions.md` and `get_instructions`. The instructions tell the agent to read the claim, the policy and the claim history; to decide from the policy wording alone; to approve, decline or refer, referring when the claim needs someone's judgment or a missing document; to work out the payout the way section 10 of the wording sets out; to record the decision with a reason in two or three sentences and the relevant section; and to pay an approved claim, knowing that payouts over $1,000 wait for a handler.
- `agent/tools.py`: the five tools, made for one claim, calling the API with `httpx`. When the backend refuses something, such as a payment that needs sign-off, the tool returns the backend's message to the model instead of failing the run.
- `agent/main.py`: `run(claim_id, thread_id)` starts the claim, fetches the instructions, builds the agent on the model in `MODEL_NAME` or `openai/gpt-6-luna` with low reasoning effort, streams it with `stream_mode="updates"`, posts each step and returns the closing message.
- `agent/__main__.py`: `uv run -m agent` works every waiting claim in queue order, each with a new thread id, and prints one line per claim with its outcome. `uv run -m agent CLM-1001 CLM-1003` works only the claims named.

Success criteria:

- [x] `GET /api/instructions` returns the instructions followed by the policy wording, version 2026.1.
- [x] A stub-model test runs CLM-1001 through `run()`: the agent reads the claim, the policy and the history, approves, pays, and the claim ends `decided` and paid, with every step recorded in order.
- [x] A stub-model test has the agent approve a payout over $1,000 and then try to pay it: the tool returns the backend's refusal to the model, and the claim ends `waiting_for_sign_off` with no payment.
- [x] A stub-model test has the agent decline a claim: it ends `decided` with nothing paid.
- [x] A test confirms `get_claim`, `record_decision` and `pay_claim` take no claim id.
- [x] A test of `uv run -m agent`'s queue runner, with `run` stubbed, works only the waiting claims, in order.
- [x] Searching `agent/` for `data/` and `evals` finds nothing: the agent reaches claims and its instructions only through the API.
- [x] With the backend running, `uv run -m agent CLM-1001` decides CLM-1001 with the configured model (a cent or two of API spend). `GET /api/claims/CLM-1001` shows a decision, a payout, a reason in two or three sentences and a policy section, and `list_steps` shows the tool calls.
- [x] `npm run check:python` passes with coverage of at least 80%.

## Phase 4: The dashboard's look, the queue and the instructions

Builds the brand, the queue and the read-only instructions, and moves the end-to-end tests onto their own backend and database.

- The brand from `docs/BRAND.md`: Instrument Sans, Instrument Serif and JetBrains Mono from Google Fonts; the colors as CSS variables; light and dark mode following the system setting; rounded panels with no outlines. The states are Marigold for waiting, Cerulean for in progress, Coral for waiting for sign-off and Sea Green for decided, with darker or lighter shades of Sea Green and Marigold for small text.
- `dashboard/src/api.ts`: typed calls to the API, with no `any`. A small polling hook and a money formatter that writes $1,250.00.
- A header with the UnderCover name and links to the queue and the instructions.
- The queue at `/`: a count of claims in each state, then a table of every claim with its id, customer, type, summary, amount claimed, state, and decision and payout once there is one. It refreshes every two seconds. Each claim links to its page.
- The instructions at `/instructions`: the agent's instructions as plain, read-only text.
- The Playwright configuration from choice 9, and the skeleton's health page replaced by the queue.

Success criteria:

- [x] Vitest: the queue shows claims from a stubbed API with the right count in each state, amounts such as $1,150.00, and links to `/claims/<id>`.
- [x] Vitest: the queue fetches again after two seconds and shows a claim's new state.
- [x] Vitest: the instructions page shows the instructions and has no text box or button to change them.
- [x] End-to-end: the queue shows the 25 claims, with CLM-1001 waiting.
- [x] End-to-end: the instructions page shows the policy wording, version 2026.1.
- [x] After `npm run e2e`, the database used by `npm run dev` is unchanged.
- [x] In the browser: the queue and the instructions page match the brand in light and dark mode, at desktop and at phone width, with no horizontal scrolling.
- [x] `npm run check:ts` passes with coverage of at least 80%, and `npm run e2e` passes.

## Phase 5: The claim page, the agent's steps and sign-off

Builds the page for one claim, where handlers read it in full, watch the agent work and sign off large payouts.

- The claim: the story, the items with their amounts, the documents, the policy (plan, add-ons, trip dates, trip cost and travelers) and the customer's claim history.
- The agent's decision: approved, declined or referred, the payout, the reason and the policy section, with the payment and the sign-off when there are any.
- The agent's steps as a timeline, refreshed every second so they appear as the agent works. The page keeps refreshing after the decision, because the agent still pays the claim and writes its closing message. Tool results are long, so each one opens on a click.
- Sign-off: when a claim is waiting for sign-off, a choice of handler and a button that says "Sign off and pay $3,750.00", for example. Once signed off, the page shows who signed off and the payment.
- An unknown claim shows "Claim not found".

Success criteria:

- [x] Vitest: the claim page shows the story, the items, the documents, the policy and the claim history from a stubbed API.
- [x] Vitest: a decided claim shows its decision, payout, reason, policy section and payment.
- [x] Vitest: new steps and the decision appear as polling returns them, without a reload.
- [x] Vitest: the sign-off form appears only for a claim waiting for sign-off; submitting it calls `sign_off` with the chosen handler and the page then shows the payment and who signed off.
- [x] Vitest: an unknown claim shows "Claim not found".
- [x] End-to-end, with the test playing the agent through the API (no model): starting CLM-1003 and adding steps shows "In progress" and the steps on its page without a reload; recording an approval over $1,000 shows "Waiting for sign-off" and no payment; signing off in the browser as Dana Whitfield shows it decided and paid, and the queue shows it decided.
- [x] In the browser: the claim page matches the brand in light and dark mode, at desktop and at phone width.
- [x] `npm run check:ts` passes with coverage of at least 80%, and `npm run e2e` passes.

## Phase 6: The pilot end to end

Runs the real agent on part of the queue while watching the dashboard, then finishes the documentation.

- A real run on three claims, CLM-1001, CLM-1003 and CLM-1005, a few cents of API spend, watched in the browser.
- `README.md` gets a short section on running the pilot: `npm run dev`, `uv run -m agent`, `uv run -m backend.seed` and `npm run check`.
- `docs/STATUS.md` describes what's built, how to run it and what's left for later.

Success criteria:

- [ ] With `npm run dev` running, `uv run -m backend.seed` resets the queue to 25 waiting claims.
- [ ] `uv run -m agent CLM-1001 CLM-1003 CLM-1005` decides all three and prints one line for each.
- [ ] In the browser: while the agent works a claim, its page shows "In progress" and the steps appearing one by one, and the queue shows the claim move from waiting to in progress to its outcome.
- [ ] Each of the three claims shows a decision, a payout, a reason in two or three sentences and a policy section.
- [ ] Any of them approved for over $1,000 is waiting for sign-off with no payment, and signing it off in the browser pays it.
- [ ] `README.md` and `docs/STATUS.md` are up to date.
- [ ] `npm run check` passes: ruff, pyright, pytest, ESLint, Prettier, tsc, vitest and Playwright.

## Not in this pilot

From the spec: the claims manual, sign-in, real payments and messages to customers. Also left for later:

- Checking the agent's decisions against the handlers' decisions in `data/evals/`.
- Retrying a run that fails partway. If a run stops, the claim stays in progress until `uv run -m backend.seed` resets the queue.
- Starting the agent from the dashboard, and changing its instructions there.
