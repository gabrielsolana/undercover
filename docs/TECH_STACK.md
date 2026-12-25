# Tech stack

- `backend/`: FastAPI and SQLite. Run scope, ordered work items, leases, attempts, claim transitions and payout rules are persisted here. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the approved amount; handler sign-off remains separate from the agent.
- `agent/`: LangChain `create_agent` and `ChatAnthropic` on the native Anthropic Messages API by default. The planner and fresh claim workers share one provider and call budget. The explicit OpenAI-compatible alternatives use `ChatOpenAI`: `openrouter-free` uses `openrouter/free` or a named, tool-capable `:free` model. `ollama` uses a tool-capable model on a loopback server without an OpenRouter key. Paid OpenRouter requires an explicit provider selection. The Python controller and backend enforce run scope, claim retries, interruption recovery and final coverage.
- `data/`: the business records and guidance. The backend indexes the named policy wording and claims manual Markdown files by section for keyword lookup; workers see only what they request through the API. Neither the harness nor its tests read the evaluation answer key.
- `dashboard/`: React, Vite and TypeScript. Starts local agent runs through a FastAPI background task and polls launch status, the worklist, claims and steps. Provider credentials stay on the server.
- `e2e/`: Playwright on a separate, freshly seeded SQLite database. Python and browser tests run without a model provider.

Python 3.12 with uv and Node as pinned by `.nvmrc`. Run `uv sync` and `npm install` at the root.
