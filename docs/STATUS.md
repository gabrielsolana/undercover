# Status

The Week 1 Day 3 claims pilot and the Week 1 Day 5 harness are built. The harness plan and verification checklist are in `docs/PLAN_HARNESS.md`.

## Built

- The CLI opens one run over a snapshot of the waiting queue. The queue planner publishes and orders the to-do list, then delegates each claim attempt to a fresh worker. The controller checks for missed work and fills any unused slots in queue order. A cap counts distinct claims, not retries. A run on one named claim skips the planner and uses the same worker and safeguards.
- The FastAPI backend owns the run, work items, attempts and claim state in SQLite. After one failure before decision, the claim goes back to waiting; after two it needs a handler. If a decision was already saved, the controller reconciles only the payment and flags unresolved work. Payouts above $1,000 need eligible handler sign-off. Payments are records only.
- Workers find and open sections of the policy wording and claims manual through the backend. Their tools are scoped to one claim and its related records. The claim timeline shows what each attempt read. A recorded decision cites an opened wording section and captures the manual version; approvals record the calculation.
- The queue page can launch the next waiting claim, up to five, or all waiting claims. The model selector starts on the direct Anthropic API and requires confirmation for each Anthropic or paid OpenRouter launch. Ollama and OpenRouter Free remain opt-in. The same queue controller runs in the background and the page shows the active or latest finished/interrupted worklist. The claim page shows steps, evidence, decisions, payment and sign-off. The instructions page shows both prompts read only. The dashboard's Theme selector offers System, Light and Dark, and remembers the choice in the browser.

## Run locally

After `uv sync` and `npm install`:

- `npm run dev` starts the API on port 8000 and dashboard on http://localhost:5173.
- `uv run -m agent --limit 5` works up to five waiting claims. Use `uv run -m agent` for the whole waiting snapshot, or `uv run -m agent CLM-1001` for one waiting claim. Multiple explicit IDs can be given without a cap.
- The CLI defaults to direct Anthropic with `ANTHROPIC_API_KEY`, Claude Sonnet 5.5, and a 25-call budget (including retries). OpenRouter and Ollama are explicit alternatives, never fallbacks from Anthropic. If the provider interrupts a run, the backend releases an undecided claim to waiting without counting a claim failure. See [model setup](MODELS.md).
- SQLite defaults to `backend/undercover.db`; set `DATABASE_PATH` on the backend for an isolated database. `uv run -m backend.seed` **replaces that database's queue and clears its recorded work**, including run history. Existing pilot databases are migrated on startup without reseeding.
- `npm run check` runs the checks. Playwright uses its own backend and reseeded test database.

## Verification and limits

- All suites in `npm run check` passed (Playwright run separately): 100 Python tests, 32 Vitest tests, and 8 Playwright tests. Coverage was 94.78% in Python and 100% of dashboard statements. The development database checksum was unchanged. Native Anthropic tool calls, billing and rate-limit interruptions were tested with simulated API responses; no live claims runs were launched.
- Stub tests cover provider selection and tool calls, a shared call budget, quota interruption, the five-claim cap, planner fallback, retries, handoffs, sign-off and payment reconciliation. Playwright exercises the live worklist, a requeued claim, guidance reads, both prompts and sign-off, with layout checks at phone and desktop widths.
- An earlier paid run used a five-claim cap on the development database. The first isolated OpenRouter Free trial completed one of ten planned claims before an HTTP 404; billing could not be attributed from the key's aggregate usage. The router now tries one verified `:free` alternative in the same run. This recovery is covered by stub tests, not yet by a live repeat. Ollama's live smoke test and held-out evaluation remain pending.
- Runs are sequential. If the CLI or backend stops mid-run, a later run start reconciles the old attempt after its lease expires (up to three minutes after its last renewal). The model conversation does not resume. Stop and investigate persistent backend failures instead of reseeding over them.
- No sign-in, real payments or customer messages. Do not expose the local pilot API publicly; a local API client can submit sign-off as an eligible handler or launch the agent. The dashboard launcher's status is in memory; the underlying run, claims and attempts remain in SQLite.
