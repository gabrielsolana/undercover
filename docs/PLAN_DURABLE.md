# Plan: approvals that wait, and work that survives a restart

This plan builds what `docs/DURABLE.md` asks for on top of the finished harness, in six phases. Each phase leaves `npm run check` green and is committed before the next one starts.

SIDENOTE: For consistency with the course, please read `labs/week2day3.ipynb` and build the solution in the same style as the lab. Where the lab and this brief differ, follow the brief. Include this sidenote in your plan too.

When it's done, the claim agent is a LangGraph graph of our own that saves its progress in Supabase after every step. An approval over the limit pauses the graph until a handler signs off on the dashboard. The backend then tells the agent's new service, which picks the claim up where it stopped and pays it. A claim that was stopped partway carries on the next time the agent runs, as the same attempt. The agent works out payouts with a tool that applies UnderCover's payout rules, and every claim's work is traced in Langfuse, in one session per claim and thread.

## Design

### How a claim is worked

The claim graph follows the lab's shape: an agent node and a tools node that loop, then nodes of our own for what must always happen in a fixed order.

```
START -> agent -> tools -> agent ...   (while the model calls tools)
         agent -> check                (when the model stops calling tools)
         check -> END                  (declined, referred, no decision, or already paid)
         check -> pay                  (approved within the limit)
         check -> sign_off -> pay      (the backend holds the payout for a sign-off)
         pay   -> END
```

- **State:** `messages` (with `add_messages`) and `model_calls`. The claim id comes in the graph's context, `ClaimContext`, as the tools already use it. The decision and the payment live in the backend, never in the state, so the backend stays the one record of them.
- **agent:** calls the model with the claim tools, counts the call, and fails the claim after 30 model calls, as `ModelCallLimitMiddleware` does today. It records the reply's text and each tool call as steps on the claim, as `RecordSteps.after_model` does today.
- **tools:** LangGraph's `ToolNode` with the claim tools. Its `wrap_tool_call` records each tool result and any artifact, such as a section read, as steps. Its `handle_tool_errors` returns the backend's refusals to the model and lets any other error stop the claim. These take the place of the middleware.
- **check:** reads the claim from the backend and routes on what the backend says: `waiting_for_sign_off` goes to `sign_off`, an unpaid approval goes to `pay`, and anything else ends. The graph never compares a payout with the limit itself.
- **sign_off:** calls `interrupt()` with the claim id and payout. The graph stops, and the checkpointer keeps everything the agent worked out. On resume, LangGraph runs this node again from the top, as the lab shows, so the node does nothing before the `interrupt()`.
- **pay:** calls `pay_claim` with the approved payout and records a step. Paying has a node of its own, as in the lab, so a repeat after a restart is the backend's concern: it counts a repeated payment as done.

The claim agent loses its `pay_claim` tool and gains `calculate_payout`. Its tools become `get_claim`, `get_policy`, `get_claim_history`, `search_documents`, `read_section`, `calculate_payout` and `record_decision`.

### Progress that survives a stop

- The graph is compiled with a checkpointer and invoked with `durability="sync"`, so each step is saved before the next one starts. The claim's thread id is the graph's thread id, so a claim's thread can always be found again from the backend's record.
- **Checkpointer:** LangGraph's synchronous `PostgresSaver` on a `psycopg_pool.ConnectionPool` of at most 4 connections. It uses the settings LangGraph asks for (`autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row`) and `search_path=undercover`, so its tables sit in our schema. `setup()` runs when it is built. Without `DATABASE_URL`, as in the tests, the claim graph gets an `InMemorySaver`. A test shares one saver between two graphs to stand for a restart. The `PostgresSaver` path is checked live.
- **Carrying on:** `carry_on()` runs when the agent starts, in the command line and in the service. It picks up every claim that is `in_progress`, and every approval not yet paid, on the claim's own thread, without a new attempt. An approval within the limit is `decided` as soon as it is recorded, so a stop before the `pay` node would otherwise leave it unpaid:
  - paused at `sign_off` with a sign-off recorded: resume with `Command(resume=...)`, which goes on to pay
  - stopped partway, with a checkpoint: `invoke(None)` carries on from the last saved step
  - started with no checkpoint yet: run from the first message, on the same thread
- **Errors:** `work_claim` still catches every `Exception`. A claim that fails with an error is recorded with `fail_claim` and goes back in the queue, and its next attempt starts afresh on a new thread. Ctrl-C and a killed process raise no `Exception`, so the claim stays `in_progress` with its checkpoints, and `carry_on()` picks it up next time. Today's `recover()`, which fails such claims, is removed.
- **A stopped run:** when the agent starts a queue run, a run still marked `running` is one that was stopped. The new run first carries on the claims it left, then finishes the stopped run with `finish_run` and the summary "The run stopped before it finished. The next run carried on with its claims.", then starts its own run as today. This is my reading of "a queue run that was stopped is finished by the next run". The other reading is that the queue agent also resumes from a checkpoint of its own, with the same run, cap and to-do list. That would need `work_claim` to rebuild which claims the run had started, which the backend doesn't record today.

### Signing off

1. A handler signs off on the dashboard. `sign_off_claim` records who signed off and when on the decision, moves the claim to `in_progress`, and commits.
2. Only after the commit, a FastAPI background task sends `POST {UNDERCOVER_AGENT}/claims/{claim_id}/resume` to the agent's service, with a short timeout. If the service can't be reached, the backend logs it and the sign-off stands. This is the one place the backend handles a connection error, because the brief asks for it.
3. The service answers 202 at once and resumes the claim in a background task: the graph goes on from `sign_off` to `pay`, and the claim is `decided` and paid, with the handler and the time on the payment.
4. If the service isn't running, the claim stays `in_progress`, signed off, and `carry_on()` pays it the next time the agent runs.

### Claim states

As in the harness, with one change: a signed-off claim is `in_progress` until the agent pays it, then `decided`.

| State | Meaning |
| --- | --- |
| `waiting` | In the queue: not started, or back after a failed attempt |
| `in_progress` | The agent is working on it, was stopped partway, or is about to pay a signed-off payout |
| `waiting_for_sign_off` | Approved with a payout over the limit, and the graph is paused for a handler |
| `decided` | Declined, referred, or approved and paid |
| `left_for_handler` | The agent failed on it twice |

An approval within the limit is `decided` once recorded, as today, and the graph's `pay` node pays it straight after.

### Database

- `backend/database.py` defines the tables once with SQLAlchemy Core, as `Table` objects, and `claim_view` becomes a Core `select` with joins in place of an SQL view. Every query in `backend/main.py` and `backend/documents.py` is a Core statement, written once for SQLite and Postgres.
- **Which database:** with `DATABASE_URL` in the environment, an engine on it with the `postgresql+psycopg` driver, `options=-c search_path=undercover`, `pool_size=2`, `max_overflow=2` and `pool_pre_ping`, so at most 4 connections. Without it, SQLite at `UNDERCOVER_DB` or `undercover.db`, as today. One engine per address, built when first needed, so each test's database gets its own.
- **Connections:** at most 4 each for the backend, the agent's service and a command-line run, so 12 at most against the free plan's 15.
- **Schema:** every table, the checkpointer's included, is in the `undercover` schema on Postgres. It is not one of the schemas the Data API exposes, so only our own connections reach it. We check this with the Supabase MCP server's advisors.
- **Column changes:**
  - Money is `Numeric(12, 2)`, read back as a float, following Supabase's Postgres guidance for money.
  - The JSON records use SQLAlchemy's `JSON` type.
  - `can_approve_over_limit` is a `Boolean`.
  - `decisions` gains `signed_off_by` and `signed_off_at`.
  - `payments` loses `signed_off_by`, and a payment shows the sign-off from its decision, so it's stored once.
  - `runs` gains an autoincrement `number` as its key, with `run_id` unique, because `get_latest_run` ordered by SQLite's `rowid`, which Postgres doesn't have.
- **Seeding:** `uv run -m backend.seed` rebuilds our tables from `data/`. On Postgres it creates the schema if needed and drops and creates only the backend's tables. The checkpointer's tables stay: reseeding puts every claim back to waiting with no thread, so old checkpoints are never read again. On startup the backend seeds when the `claims` table is missing.
- **Tests:** `conftest.py` removes `DATABASE_URL` from the environment and seeds a SQLite file per test, as today. No test needs a network.

### API

New and changed operations. Every operation keeps an `operation_id`, a one-line docstring and no optional inputs.

| Operation | Route | What it does |
| --- | --- | --- |
| `calculate_payout` | `POST /api/claims/{claim_id}/payout` | Body `{benefit, lines, paid_by_others}`. Works out the payout on the claim's policy with UnderCover's payout rules, and returns `{calculation, payout, needs_sign_off}`, with the limit from the settings seeded from `data/company.json`. It changes nothing |
| `record_decision` | `POST /api/claims/{claim_id}/decision` | The same decision and payout again returns the claim with 200. A different decision or payout on a decided claim is refused with 409 |
| `pay_claim` | `POST /api/claims/{claim_id}/payment` | Pays an approved claim and moves it to `decided`. It refuses a payout over the limit with no sign-off (403), whatever the claim's state. The same amount again returns the payment with 200, and a different amount 422 |
| `sign_off_claim` | `POST /api/claims/{claim_id}/sign-off` | Records the handler and the time, moves the claim to `in_progress` and tells the agent's service. It no longer pays |
| `get_claim` | `GET /api/claims/{claim_id}` | The decision now has `signed_off_by` and `signed_off_at`, and so does the payment |

- The payout rules move from `labs/week2day1_payout.py` to `backend/payouts.py`, with the plans read from `data/plans.json` and the limit passed in from the settings. The body's fields are all required: a line gives its `quantity`, `nights` and `hours`, and `paid_by_others` is sent even when it is 0.
- `backend/agent_service.py` holds the agent service's address, `UNDERCOVER_AGENT` or `http://127.0.0.1:8002`, and the one function that tells it about a sign-off. Tests replace that function to see the calls.

### Agent

The agent has four parts, with the graph's nodes in place of the middleware:

- **`api.py`**: gains `calculate_payout`. `pay_claim` stays, for the `pay` node.
- **`tools.py`**: gains the `calculate_payout` tool, which acts on the claim in the `ClaimContext`, and loses the `pay_claim` tool.
- **`harness.py`**: builds and runs the agents.
  - The claim graph: the state, the nodes and edges above, and `claim_agent(llm, checkpointer)`.
  - `checkpointer()` returns a `PostgresSaver` with `DATABASE_URL` and an `InMemorySaver` without it.
  - `work_claim(claim_id, agent)` starts a new attempt on a new thread and invokes the graph. `carry_on(agent)` picks up claims that are in progress, and `resume_claim(claim_id, agent)` picks up one claim.
  - The queue agent stays on `create_agent` with its middleware and its `InMemorySaver`.
  - `run_queue` calls `carry_on` and finishes a stopped run before it starts its own.
  - Every claim-graph invoke gets Langfuse's `CallbackHandler` and runs inside Langfuse's `propagate_attributes(session_id="{claim_id}/{thread_id}")`, so the work before and after a pause lands in one session. The metadata key `langfuse_session_id` isn't enough: Langfuse reads it only on a root run, and a claim worked inside a queue run isn't one. With no Langfuse keys in the environment, as in the tests, no handler is added.
- **`service.py`**: a small FastAPI app, the agent's entry point in the cloud.
  - `POST /claims/{claim_id}/resume` (`operation_id="resume_claim"`) answers 202 and resumes the claim in a background task.
  - `GET /health` (`operation_id="health"`).
  - On startup it builds the model and the checkpointer once, and runs `carry_on` in the background.

`uv run -m agent` runs `carry_on` first, then the claim or the queue as today. `uv run -m agent --cap 5` and `uv run -m agent CLM-1001` keep their meaning.

`npm run dev` starts three processes, each with `.env`:
- `dev:backend`: `uv run --env-file .env -m uvicorn backend.main:app --reload --reload-dir backend`
- `dev:agent`: `uv run --env-file .env -m uvicorn agent.service:app --port 8002`
- `dev:dashboard`: as today

### Instructions

`backend/instructions/claim.md` changes to match, written as goals:

- The payout on an approval comes from `calculate_payout`, and the decision records the payout it returns.
- The agent's work on a claim ends when its decision is recorded. Paying, and waiting for a handler's sign-off on a payout over the limit, are done for it.

`queue.md` is unchanged.

### Dashboard

- A claim's decision panel shows "Payment signed off by Dana Whitfield at ... The agent is paying it." once signed off and before it is paid. Once paid, it shows "Paid $1,350.00, signed off by Dana Whitfield" with the time.
- The sign-off form is unchanged, apart from its result: the claim goes to In progress, not Decided.
- `api.ts` gains the new fields on `Decision` and `Payment`.

### End-to-end tests

- Playwright's backend gets `UNDERCOVER_AGENT=http://127.0.0.1:8003` and no `.env`.
- A stand-in for the agent's service, `e2e/agent-stand-in.ts`, run by Node, which strips its types,, runs on port 8003. It keeps the resume requests it gets and lists them at `GET /requests`. So the tests never reach the service `npm run dev` starts.
- The sign-off test signs off `CLM-1020` on the dashboard. It checks that the claim shows In progress with the handler, and that the stand-in got `POST /claims/CLM-1020/resume`. Then it stands in for the agent by paying through the API, and sees Paid with the handler.

### How the criteria are checked

As in `docs/PLAN_HARNESS.md`: pages are checked in the browser with the Playwright MCP server at `http://localhost:5173`, and tests never call a model. Only the criteria marked "Live" use the real model, on the default model through OpenRouter, and every live run comes straight after a reseed of Supabase and works at most five claims.

Before the live checks, two things are needed that only you can do:
- Sign in to the Supabase MCP server, which is set up but needs authentication: `/mcp`, then Authenticate.
- Add the Playwright MCP server for Claude Code.

## Phase 1: The payout rules in the backend

Move the payout rules into `backend/payouts.py`, add `calculate_payout` to the API and to the claim agent's tools, and update the claim instructions to use it. The agent is still `create_agent` in this phase.

- [x] pytest covers `backend/payouts.py` on the lab's cases: each line kind, a pair or set as one item, the per-item limit, Electronics Plus, cash up to $100, a hotel per room and night, meals without receipts, what others paid, the deductible, the benefit maximum, the trip cost cap, and a payout that can't go below 0
- [x] `calculate_payout` on `CLM-1011` with the six baggage lines from the handler's working (the suit and the camera with its lens as one item each, the four shirts as four items at $85) and $350 paid by others returns a payout of $1,150.00 and `needs_sign_off: true`. The same call with the limit in the settings raised to $2,000 returns `needs_sign_off: false`
- [x] `calculate_payout` returns 404 for an unknown claim, and 422 for an unknown benefit, an unknown line kind, a quantity of 0 or a line with a field left out
- [x] The OpenAPI test passes with the new operation
- [x] A pytest test checks that the claim agent's tools are exactly `get_claim`, `get_policy`, `get_claim_history`, `search_documents`, `read_section`, `calculate_payout`, `record_decision` and `pay_claim`, each named after a backend operation
- [x] Stub model test: the stub calls `calculate_payout`, and the steps show its tool call and its result with the calculation
- [x] `curl -s localhost:8000/api/instructions` shows the claim instructions asking for the payout from `calculate_payout`, as a goal, not a step to follow
- [x] `grep -rn week2day1 backend agent` finds nothing
- [x] `npm run check` passes

## Phase 2: Tracing in Langfuse

Trace every claim the claim agent works, in one Langfuse session named after the claim and its thread.

- [x] Pytest tests check that the claim agent's work runs in the Langfuse session `CLM-1003/<its thread id>`, both on its own and inside a queue run, and that Langfuse's `CallbackHandler` is added when the keys are set. Nothing is sent
- [x] With no Langfuse keys in the environment, no handler is added, and the existing claim tests pass unchanged
- [x] A probe with the real handler, fake keys and spans kept in memory shows every span of a claim worked inside a queue run carrying the claim's session
- [x] Live: after reseeding, with `npm run dev` running, `uv run -m agent CLM-1001` decides the claim. Langfuse's API then lists a session `CLM-1001/<thread id>` whose traces hold the model calls and the `calculate_payout` tool call. Checked on January 2, 2027 with new keys on the session of CLM-1011, worked the same way: its traces hold the 8 model calls, `calculate_payout` and the other tool calls. Langfuse Cloud removed its list-traces API on November 16, 2026, so the check reads `GET /api/public/v2/observations` by session
- [x] `npm run check` passes with `.env` moved out of the way

## Phase 3: Our records on Supabase

Move the backend to SQLAlchemy Core, with Supabase when `DATABASE_URL` is set and SQLite otherwise.

- [x] `uv add sqlalchemy` puts it in the project's dependencies, and `backend/database.py` defines every table with SQLAlchemy Core. `grep -rn "sqlite3" backend` finds nothing outside the tests
- [x] Every existing backend and agent test passes on SQLite, with `DATABASE_URL` removed from the tests' environment
- [x] A pytest test checks that `get_latest_run` returns the second of two runs started in the same second
- [x] A pytest test checks that a change is committed before the response is sent, read from a second connection as the response starts. The review found the commit came after it
- [x] A pytest test checks the engine settings for a Postgres address: the `postgresql+psycopg` driver, `search_path=undercover`, and a pool of at most 4 connections. It connects to nothing
- [x] `uv run --env-file .env -m backend.seed` on Supabase prints "Seeded 25 claims, 50 policies, 49 customers and 3 handlers", and running it a second time prints the same
- [x] Through the Supabase MCP server, the `undercover` schema holds `settings`, `documents`, `handlers`, `customers`, `policies`, `claims`, `decisions`, `payments`, `steps`, `runs` and `todos`, with 25 rows in `claims`, and `public` holds none of them. Checked through the MCP server on January 2, 2027, after reseeding. The schema also holds tables from earlier work, `attempts`, `work_items` and LangGraph's checkpoint tables, which reseeding leaves alone
- [x] With `npm run dev` on Supabase, the API calls of the harness's Phase 2 walk-through give the same results: start and fail `CLM-1004` twice, start, write the to-do list for and finish a run. The queue, a claim and the instructions pages load in the browser
- [x] The Supabase MCP server's security advisors report nothing new about the `undercover` schema: they report nothing at all. Listing the tables raises a warning that Row Level Security is off on all of them, but `anon` and `authenticated` have no use of the `undercover` schema and no grant on any of its tables, so the Data API can't reach them
- [x] `npm run check` passes with `.env` moved out of the way

## Phase 4: Sign-offs and repeats in the backend

Sign-off records who and when and no longer pays. A repeated decision or payment counts as done, and the backend tells the agent's service after a sign-off. The dashboard shows the sign-off.

- [x] pytest: an approval over the limit is `waiting_for_sign_off`. `pay_claim` on it returns 403, and so it does on any approval over the limit without a sign-off, whatever its state
- [x] pytest: `sign_off_claim` records the handler and the time on the decision, moves the claim to `in_progress`, and pays nothing. A handler who can't approve over the limit gets 403, and a claim not waiting for sign-off gets 409
- [x] pytest: after a sign-off, `pay_claim` with the payout pays it, moves the claim to `decided`, and the payment shows the handler and the sign-off time
- [x] pytest: the same decision and payout recorded again returns 200 and leaves one decision. A different decision or payout returns 409 and changes nothing
- [x] pytest: the same payment again returns 200 with the first payment, leaving one payment. A different amount returns 422
- [x] pytest: a sign-off calls the agent-service function once with the claim id, after the sign-off is saved: the claim read inside the call is already signed off. When the function can't reach the service, the sign-off still returns 200 and stands
- [x] vitest: the decision panel shows "Payment signed off by Dana Whitfield" and the agent paying it while in progress, and "Paid $1,350.00, signed off by Dana Whitfield" with the time once paid
- [x] e2e: the sign-off test passes with the stand-in on port 8003, which got `POST /claims/CLM-1020/resume`
- [x] The OpenAPI test passes
- [x] `npm run check` passes with `.env` moved out of the way

## Phase 5: The claim agent as a graph

Replace `create_agent` and the middleware for the claim agent with the claim graph, the checkpointer and `carry_on`.

- [x] A pytest test checks that the claim agent's tools are exactly `get_claim`, `get_policy`, `get_claim_history`, `search_documents`, `read_section`, `calculate_payout` and `record_decision`
- [x] The harness's claim tests pass on the graph: steps recorded for every reply, tool call, tool result and reading; a refusal returned to the model; the 30-call limit; a provider error putting the claim back in the queue; a second failure leaving it for a handler; a clean start for each claim
- [x] Stub model, within the limit: `work_claim("CLM-1001")` returns `CLM-1001  approve  $420.00`, and the claim is decided and paid once by the `pay` node, with a step for the payment
- [x] Stub model, the pause before a payout over the limit: `CLM-1002  approve  $1,350.00, waiting for sign-off`. The graph's state has `next == ("sign_off",)` and an interrupt with the claim id and payout, and no payment is made
- [x] Stub model, a sign-off resuming the claim: after `sign_off_claim`, `resume_claim("CLM-1002")` pays $1,350.00 once, with the handler and the time, and the claim is `decided`. A second `resume_claim` pays nothing more
- [x] Stub model, a claim stopped partway: a stub that raises `KeyboardInterrupt` after `get_claim` leaves the claim `in_progress` with attempts 1. `carry_on` with a new graph on the same saver finishes it on the same thread, with attempts still 1, one decision, and the model's first prompt holding the earlier messages
- [x] Stub model, a claim that fails with an error starts afresh: the claim goes back in the queue, and its next `work_claim` runs on a new thread with attempts 2 and a first prompt of just the claim message
- [x] Stub model, a repeat counting as done: a stopped run whose last step was `record_decision` carries on without a second decision, and the claim is paid once
- [x] `grep -rn "ModelCallLimitMiddleware\|RecordSteps" agent` finds them only in the queue agent's middleware, or not at all
- [x] `npm run check` passes with `.env` moved out of the way

## Phase 6: The agent's service, and carrying on

Add the agent's service, start it with `npm run dev`, carry on stopped claims and finish stopped runs, then check everything live and update the docs.

- [x] pytest: `POST /claims/CLM-1002/resume` on the service returns 202, and the background task pays the signed-off claim. `GET /health` returns ok, and every service operation has an `operation_id`, a one-line docstring and no optional inputs
- [x] pytest: `run_queue` carries on a claim left in progress and finishes a run left `running` with the stopped-run summary, then starts its own run. `uv run -m agent CLM-1001` also carries on first (tested with stubs)
- [x] `npm run dev` starts the backend on 8000, the agent's service on 8002 and the dashboard on 5173, on Windows, and `curl -s localhost:8002/health` returns ok
- [x] Live: after reseeding Supabase, `uv run -m agent --cap 5` works five claims, and a claim over the limit is `waiting_for_sign_off`
- [x] Live: signed off on the dashboard through the Playwright MCP server, that claim shows as paid within five seconds, with the handler and the time: on January 2, 2027, CLM-1011 was signed off at 10:48:31, paid at 10:48:33 and shown as "Paid $1,150.00, signed off by Dana Whitfield at 11:48:31 AM" about three seconds after the click. Two earlier sign-offs in a headless Playwright script took 5.1 and 3.0 seconds, as the dashboard refreshes every two seconds; the student decided to leave the target as it is
- [x] Live: during the run, the Supabase MCP server shows no more than 12 connections in `pg_stat_activity` whose user is postgres: 4 to 7, read seven times during a cap-5 run on January 2, 2027, with `npm run dev` running
- [x] Live: through Langfuse's API, the held claim's session has traces from before and after the sign-off: CLM-1011's session holds one trace from 10:47:32, the command line's work up to the pause, and one from 10:48:32, the service's `sign_off` and `pay` after the sign-off
- [x] Live: after reseeding, `uv run -m agent CLM-1001` killed after the claim's first steps leaves it `in_progress`. The next `uv run -m agent CLM-1003` first carries on `CLM-1001` on the same thread, with attempts still 1 and one decision
- [x] `docs/SPEC.md`'s section on working the queue describes sign-offs that the agent picks up and work that carries on after a stop, and its Rules are unchanged. `docs/TECH_STACK.md`, `docs/PROCESS.md` and `docs/STATUS.md` describe the product as it now is
- [x] The review of the whole branch against `main` finds nothing that would block it (reviewed from `week2day3-start`, where this build began; its one blocking bug, an approval near the 30-call limit never paid, is fixed)
- [x] `npm run check` passes with `.env` moved out of the way
