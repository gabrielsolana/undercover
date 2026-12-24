# Tech stack

- `backend/`: FastAPI and SQLite. Run scope, ordered work items, leases, attempts, claim transitions and payout rules are persisted here. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the approved amount; handler sign-off remains separate from the agent.
- `agent/`: LangChain `create_agent` on OpenRouter, with a queue planner and fresh claim workers. The Python controller and backend enforce the run cap, retries and final coverage check. The default model is `deepseek/deepseek-v4.1-flash` at low reasoning effort. `MODEL_NAME` overrides it, for example `openrouter/free`. The CLI needs `OPENROUTER_API_KEY` in `.env`.
- `data/`: the business records and guidance. The backend indexes the named policy wording and claims manual Markdown files by section for keyword lookup; workers see only what they request through the API. Neither the harness nor its tests read the evaluation answer key.
- `dashboard/`: React, Vite and TypeScript. Polls the worklist, claims and steps; no push channel is needed for the pilot.
- `e2e/`: Playwright on a separate, freshly seeded SQLite database. Python and browser tests run without a model provider.

Python 3.12 with uv and Node as pinned by `.nvmrc`. Run `uv sync` and `npm install` at the root.
